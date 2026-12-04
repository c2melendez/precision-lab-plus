"""S19 split execution; same five module filters and pinned mutmut, no new score floor."""
import argparse
import fnmatch
import hashlib
import importlib.metadata
import json
import platform
import re
import subprocess
from pathlib import Path

MODULES = ("app.services.parsing", "app.services.ast_validator", "app.services.solve_service",
           "app.routers.evaluate", "app.schemas.responses")
SOLVE = MODULES[2] + "."
SHARDS = {
    "parsing": (MODULES[0] + "*",),
    "ast-responses": (MODULES[1] + "*", MODULES[4] + "*"),
    "evaluate": (MODULES[3] + "*",),
    "solve-a-g": (SOLVE + "x__[a-g]*",),
    "solve-h": (SOLVE + "x__h*",),
    "solve-other-private": (SOLVE + "x__[!a-h]*",),
    "solve-public": (SOLVE + "x_[!_]*", SOLVE + "[!x]*", SOLVE + "x[!_]*"),
}
STATUSES = {"killed", "survived", "no tests", "timeout", "not checked",
            "skipped", "suspicious", "check was interrupted by user", "segfault", "caught by type check"}
TERMINAL = {"killed", "survived", "no tests", "timeout", "caught by type check"}

def require(condition, message):
    if not condition:
        raise ValueError(message)

def command(*args):
    return subprocess.check_output(args, text=True).strip()

def selected(shard, name):
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in SHARDS[shard])

def owners(name):
    return [s for s in SHARDS if selected(s, name)]

def parse_results(text):
    out = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        m = re.fullmatch(r"\s*(\S+): ([a-z ]+)\s*", line)
        require(m is not None, "Unexpected results line: " + line)
        name, status = m.groups()
        require(name not in out and status in STATUSES, "Invalid or repeated mutant: " + name)
        require(any(fnmatch.fnmatchcase(name, p + "*") for p in MODULES), "Outside original full scope: " + name)
        require(len(owners(name)) == 1, "Partition gap or overlap: " + name)
        out[name] = status
    require(bool(out), "No mutant inventory")
    return out


# Preserve the original five-module partition; subdivide every large group
# by exact mutant names from preflight. The failed solve-h group selected
# 1024 mutants and retained 291 unchecked after the internal deadline.
# Scheduling only: no change to mutation scope, tool, terminal statuses or score.
# Smaller chunks reduce loss on interruption. Distribute lexicographically
# clustered expensive functions across chunks rather than contiguous blocks.
CHUNK_LIMIT = 150
SLOW_LIMIT = 100
SLOW_GROUPS = {"parsing", "solve-a-g", "solve-h", "solve-other-private", "solve-public"}
# Observed long-tail groups from run 47152877197 are queued first.
GROUP_PRIORITY = ("solve-other-private", "solve-a-g", "solve-h", "solve-public",
                  "parsing", "ast-responses", "evaluate")

def inventory_hash(names):
    return hashlib.sha256("\n".join(sorted(names)).encode()).hexdigest()

# The default uses observed family cost from campaign 47152877197:
# evaluate was fast; solve-a-g and solve-other-private had long tails.
# These are scheduling budgets, not scientific thresholds.
PROFILES = {
    "conservative": {g: SLOW_LIMIT if g in SLOW_GROUPS else CHUNK_LIMIT for g in SHARDS},
    "adaptive": {"parsing": 250, "ast-responses": 250, "evaluate": 400,
                 "solve-a-g": 100, "solve-h": 100, "solve-other-private": 100, "solve-public": 150},
    "wide": {"parsing": 400, "ast-responses": 400, "evaluate": 400,
             "solve-a-g": 200, "solve-h": 200, "solve-other-private": 200, "solve-public": 200},
}
DEFAULT_PROFILE = "adaptive"

def chunk_limit(group, profile=DEFAULT_PROFILE):
    require(isinstance(profile, str) and profile in PROFILES, "Unknown partition profile")
    return PROFILES[profile][group]

def plan_partitions(inventory, profile=DEFAULT_PROFILE):
    require(isinstance(profile, str) and profile in PROFILES, "Unknown partition profile")
    require(bool(inventory), "Empty mutation universe")
    require(all(len(owners(k)) == 1 and any(fnmatch.fnmatchcase(k,p+"*") for p in MODULES) for k in inventory), "Partition not exact")
    result = {}
    require(set(GROUP_PRIORITY)==set(SHARDS), "Invalid scheduling groups")
    for group in GROUP_PRIORITY:
        names = sorted(k for k in inventory if selected(group,k))
        require(bool(names), "Empty original shard: "+group)
        require(all(not any(c in k for c in "*?[]") for k in names), "Invalid exact mutant names")
        limit = chunk_limit(group, profile)
        count = (len(names) + limit - 1) // limit
        for i in range(count):
            result[f"{group}-{i+1:02d}"] = names[i::count]
    require(len(result)<=256,"Matrix exceeds provider limit")
    partition_members(result,inventory,profile)
    return result

def partition_members(plan,inventory,profile=DEFAULT_PROFILE):
    require(isinstance(profile, str) and profile in PROFILES, "Unknown partition profile")
    combined=set(); memberships={}
    for name,patterns in plan.items():
        group,sep,index = name.rpartition("-")
        require(sep and group in SHARDS and re.fullmatch(r"[0-9]{2,}",index) and int(index)>0,"Unknown shard")
        require(0<len(patterns)<=chunk_limit(group, profile) and len(set(patterns))==len(patterns),"Invalid exact chunk")
        require(all(k in inventory and selected(group,k) and not any(c in k for c in "*?[]") for k in patterns),"Wrong exact IDs")
        mine=set(patterns)
        require(mine and not combined&mine,"Empty or overlapping partition")
        combined.update(mine);memberships[name]=mine
    require(combined==set(inventory),"Partition coverage gap")
    return memberships

def load_preflight(directory,expected_identity=None):
    report=json.loads((directory/"preflight.json").read_text())
    inventory=parse_results((directory/"mutmut-results-all.txt").read_text())
    require(report.get("acceptance")=="PREFLIGHT_ONLY" and report["identity"]["mutmut"]=="3.8.0","Wrong preflight authority/tool")
    if expected_identity is not None:
        require(report["identity"]==expected_identity,"Preflight identity drift")
    require(report["total"]==len(inventory) and report["inventory_sha256"]==inventory_hash(inventory),"Preflight inventory drift")
    witness=report["witness"]
    require(inventory.get(witness)==report["status"] and report["status"] in TERMINAL,"Wrong witness")
    require(all(v=="not checked" for k,v in inventory.items() if k!=witness),"Unexpected preflight execution")
    profile=report.get("partition_profile")
    require(isinstance(profile,str) and profile in PROFILES,"Missing or unknown preflight partition profile")
    require(report.get("partition_limits")==PROFILES[profile],"Preflight scheduling limits drift")
    plan=plan_partitions(inventory,profile)
    require(report["partitions"]==plan,"Preflight partition drift")
    return report,inventory,plan

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def identity():
    return {"checkout": command("git", "rev-parse", "HEAD"),
            "python": platform.python_version(), "mutmut": importlib.metadata.version("mutmut"),
            "config_sha256": sha("pyproject.toml"),
            "requirements_sha256": sha("requirements.txt"),
            "qa_requirements_sha256": sha("requirements-qa.txt"),
            "environment_sha256": hashlib.sha256("\n".join(sorted(command("python", "-m", "pip", "freeze").splitlines())).encode()).hexdigest()}

def export_results():
    # Mutmut 3.8.0 exposes a Click bool option, not an is_flag option.
    return command("mutmut", "results", "--all", "true")

def preflight(output, profile=DEFAULT_PROFILE):
    require(profile in PROFILES, "Unknown partition profile")
    output.mkdir(parents=True, exist_ok=True)
    require(not Path("mutants").exists(), "Fresh checkout required")
    provenance = identity()
    require(provenance["mutmut"] == "3.8.0", "Tool version drift")
    # Witness observed in the previous AST shard. Exact name, not a wildcard.
    witness = "app.services.ast_validator.x_validate_ast_safety__mutmut_6"
    rc = subprocess.call(["timeout", "--signal=INT", "--kill-after=30s", "15m",
                          "mutmut", "run", witness])
    (output / "mutmut-exit-code.txt").write_text(str(rc) + "\n")
    raw = export_results()
    (output / "mutmut-results-all.txt").write_text(raw + "\n")
    inventory = parse_results(raw)
    require(rc == 0 and inventory.get(witness) in TERMINAL, "Witness failed or missing")
    require(len(inventory) > 1 and any(v == "not checked" for v in inventory.values()), "Expected full inventory, including unchecked")
    require(all(v == "not checked" for k, v in inventory.items() if k != witness), "Unexpected execution outside witness")
    report = {"identity": provenance, "witness": witness, "status": inventory[witness],
              "total": len(inventory), "inventory_sha256": hashlib.sha256("\n".join(sorted(inventory)).encode()).hexdigest(),
              "acceptance": "PREFLIGHT_ONLY", "partition_profile":profile, "partition_limits":PROFILES[profile], "partitions": plan_partitions(inventory,profile)}
    (output / "preflight.json").write_text(json.dumps(report, indent=2) + "\n")
    (output / "matrix.json").write_text(json.dumps({"shard":list(report["partitions"])}) + "\n")
    print("S19_PREFLIGHT " + json.dumps({k:v for k,v in report.items() if k!="partitions"}))

def run_shard(shard, output, preflight_dir):
    output.mkdir(parents=True, exist_ok=True)
    require(not Path("mutants").exists(), "Fresh checkout required; no stale mutmut state")
    provenance = identity()
    require(provenance["mutmut"] == "3.8.0", "Tool version drift")
    preflight,expected,plan = load_preflight(preflight_dir,provenance)
    require(shard in plan,"Unknown preflight shard")
    patterns = plan[shard]
    members = partition_members(plan,expected,preflight["partition_profile"])[shard]
    # Inner deadline reserves time for results and artifact upload even when interrupted.
    rc = subprocess.call(["timeout", "--signal=INT", "--kill-after=30s", "150m",
                          "mutmut", "run", *patterns])
    (output / "mutmut-exit-code.txt").write_text(str(rc) + "\n")
    raw = export_results()
    (output / "mutmut-results-all.txt").write_text(raw + "\n")
    inventory = parse_results(raw)
    require(set(inventory)==set(expected),"Native inventory differs from preflight")
    mine = {k: inventory[k] for k in members}
    require(bool(mine), "Empty shard")
    status = {"schema": 2, "shard": shard, "identity": provenance, "exit_code": rc,
              "preflight_inventory_sha256": preflight["inventory_sha256"],
              "inventory": inventory, "patterns": list(patterns)}
    (output / "shard.json").write_text(json.dumps(status, indent=2, sort_keys=True) + "\n")
    print("S19_SHARD " + json.dumps({"shard": shard, "selected": len(mine), "exit_code": rc,
                                   "counts": {s: list(mine.values()).count(s) for s in sorted(STATUSES)}}))
    require(rc == 0 and set(mine.values()) <= TERMINAL, "Incomplete shard; retain evidence, do not pass")
    require(all(v == "not checked" for k, v in inventory.items() if k not in mine), "Unexpected out-of-shard execution")
    # Preserve the historical non-killed listing. Full per-mutant data is above.
    (output / "mutmut-results.txt").write_text("".join(f"{k}: {v}\n" for k, v in sorted(mine.items()) if v != "killed"))

def aggregate(records, checkout, preflight_dir):
    preflight,expected,plan=load_preflight(preflight_dir)
    identity=preflight["identity"]
    require(identity["checkout"]==checkout,"Wrong checkout")
    memberships=partition_members(plan,expected,preflight["partition_profile"])
    require(len(records)==len(plan),"Missing or extra shards")
    by_shard={r["shard"]:r for r in records}
    require(set(by_shard)==set(plan),"Duplicate or missing shard")
    combined={}
    for name,row in by_shard.items():
        require(row["schema"]==2 and row["identity"]==identity and row["exit_code"]==0,"Stale/incomplete shard: "+name)
        require(row["preflight_inventory_sha256"]==preflight["inventory_sha256"],"Wrong preflight digest")
        require(row["patterns"]==plan[name],"Wrong shard filters")
        inventory=row["inventory"]
        require(set(inventory)==set(expected),"Inventory drift between shards")
        require(all(v in STATUSES for v in inventory.values()),"Unknown status")
        own={k:inventory[k] for k in memberships[name]}
        require(own and set(own.values())<=TERMINAL,"Empty or incomplete selected shard")
        require(all(v=="not checked" for k,v in inventory.items() if k not in own),"Out-of-shard execution")
        require(not set(combined)&set(own),"Overlapping selected mutant")
        combined.update(own)
    require(set(combined)==set(expected),"Coverage gap")
    counts = {s: list(combined.values()).count(s) for s in sorted(STATUSES)}
    return {"schema": 2, "status": "EXECUTION_COMPLETE_NOT_ACCEPTANCE", "identity": identity,
            "preflight_inventory_sha256":preflight["inventory_sha256"],"partitions":list(plan),
            "total": len(combined), "counts": counts, "score_killed_percent": 100 * counts["killed"] / len(combined),
            "mutants": combined, "acceptance": "REVIEW_REQUIRED", "baseline_comparable": None}

def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="action", required=True)
    a = sub.add_parser("run")
    a.add_argument("shard")
    a.add_argument("output", type=Path)
    a.add_argument("preflight_dir", type=Path)
    c = sub.add_parser("preflight")
    c.add_argument("output", type=Path)
    c.add_argument("--profile",choices=sorted(PROFILES),default=DEFAULT_PROFILE)
    b = sub.add_parser("aggregate")
    b.add_argument("directory", type=Path)
    b.add_argument("output", type=Path)
    b.add_argument("preflight_dir", type=Path)
    args = p.parse_args()
    if args.action == "run":
        run_shard(args.shard, args.output, args.preflight_dir)
    elif args.action == "preflight":
        preflight(args.output,args.profile)
    else:
        rows = [json.loads(f.read_text()) for f in sorted(args.directory.rglob("shard.json"))]
        report = aggregate(rows, command("git", "rev-parse", "HEAD"), args.preflight_dir)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        print("S19_AGGREGATE " + json.dumps({k: v for k, v in report.items() if k != "mutants"}))

if __name__ == "__main__":
    main()
