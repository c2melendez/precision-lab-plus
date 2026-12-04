import json
import io
from contextlib import redirect_stdout
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from shard_mutmut import PROFILES, DEFAULT_PROFILE, SHARDS, aggregate, owners, parse_results, export_results, plan_partitions, partition_members, inventory_hash, load_preflight, run_shard

NAMES = {
    "ast-responses": "app.services.ast_validator.x_validate__mutmut_1",
    "evaluate": "app.routers.evaluate.x__evaluate_impl__mutmut_1",
    "solve-a-g": "app.services.solve_service.x__absolute_value_steps__mutmut_1",
    "solve-h": "app.services.solve_service.x__hyperbolic_sine_one_real_result__mutmut_2",
    "solve-other-private": "app.services.solve_service.x__rational_domain_result__mutmut_1",
    "solve-public": "app.services.solve_service.x_solve_equation__mutmut_1",
}
SHA="a"*40
IDENTITY={"checkout":SHA,"mutmut":"3.8.0","config_sha256":"b"*64}
def fixture(directory, count=1547):
    parsing=[f"app.services.parsing.x_parse__mutmut_{i}" for i in range(1,count+1)]
    names=parsing+list(NAMES.values())
    witness=NAMES["ast-responses"]
    inventory={k:"killed" if k==witness else "not checked" for k in names}
    plan=plan_partitions(inventory)
    report={"identity":IDENTITY,"witness":witness,"status":"killed","total":len(names),
            "inventory_sha256":inventory_hash(names),"acceptance":"PREFLIGHT_ONLY","partition_profile":DEFAULT_PROFILE,"partition_limits":PROFILES[DEFAULT_PROFILE],"partitions":plan}
    (directory/"preflight.json").write_text(json.dumps(report))
    (directory/"mutmut-results-all.txt").write_text("\n".join(f"{k}: {v}" for k,v in inventory.items()))
    members=partition_members(plan,inventory)
    records=[{"schema":2,"shard":s,"identity":dict(IDENTITY),"exit_code":0,
              "preflight_inventory_sha256":report["inventory_sha256"],"patterns":plan[s],
              "inventory":{k:("survived" if s.startswith("parsing-") else "killed") if k in members[s] else "not checked" for k in names}}
             for s in plan]
    return report,inventory,records

class ShardTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory=Path(self.temp.name)

    def test_partition_and_complete_union(self):
        report,inventory,rows=fixture(self.directory)
        self.assertEqual([len(v) for k,v in report["partitions"].items() if k.startswith("parsing-")],[221]*7)
        self.assertEqual(owners("app.services.solve_service.x_Class__method__mutmut_1"),["solve-public"])
        self.assertEqual(owners("app.schemas.responses.x_Result__method__mutmut_1"),["ast-responses"])
        result=aggregate(rows,SHA,self.directory)
        self.assertEqual(result["total"],1553)
        self.assertEqual(result["counts"]["killed"],6)
        self.assertEqual(result["counts"]["survived"],1547)
        self.assertEqual(result["acceptance"],"REVIEW_REQUIRED")

    def test_every_large_group_is_bounded_and_exact(self):
        names = list(NAMES.values())
        names.extend(f"app.services.parsing.x_parse__mutmut_{i}" for i in range(1,1548))
        names.extend(f"app.services.solve_service.x__hyperbolic_case__mutmut_{i}" for i in range(1,1025))
        names.extend(f"app.services.solve_service.x_solve__mutmut_{i}" for i in range(1,801))
        inventory = dict.fromkeys(names,"not checked")
        plan = plan_partitions(inventory)
        groups = partition_members(plan,inventory)
        self.assertEqual(set().union(*groups.values()),set(inventory))
        self.assertEqual(sum(map(len,groups.values())),len(inventory))
        self.assertTrue(all(len(v)<=PROFILES[DEFAULT_PROFILE][k.rsplit("-",1)[0]] for k,v in groups.items()))
        self.assertEqual(next(iter(plan)).rsplit("-",1)[0],"solve-other-private")
        # Round-robin spreads adjacent mutant names and balances each family.
        parsing=[v for k,v in plan.items() if k.startswith("parsing-")]
        self.assertLessEqual(max(map(len,parsing))-min(map(len,parsing)),1)
        self.assertTrue(all(len(v)<=100 for k,v in groups.items() if k.startswith("solve-h-")))
        self.assertEqual(plan,plan_partitions(dict(reversed(list(inventory.items())))))
        bad = dict(plan)
        bad["solve-h-01"] = ["app.services.solve_service.x__h*"]
        with self.assertRaises(ValueError):partition_members(bad,inventory)
        bad = {k:list(v) for k,v in plan.items()}
        bad["solve-h-02"][0] = bad["solve-h-01"][0]
        with self.assertRaises(ValueError):partition_members(bad,inventory)

    def test_bad_input_rejected(self):
        for mutate in [
            lambda rows: rows.pop(),
            lambda rows: rows[0].update(exit_code=124),
            lambda rows: rows[0]["identity"].update(checkout="c"*40),
            lambda rows: rows[0]["inventory"].pop(NAMES["ast-responses"]),
            lambda rows: rows[0]["inventory"].update({rows[0]["patterns"][0]:"not checked"}),
            lambda rows: rows[0]["inventory"].update({NAMES["ast-responses"]:"killed"}),
            lambda rows: rows[0]["inventory"].update({rows[0]["patterns"][0]:"suspicious"}),
            lambda rows: rows[0].update(patterns=["*"]),
            lambda rows: rows[0].update(shard="ast-responses-01"),
            lambda rows: rows[0].update(preflight_inventory_sha256="c"*64),
            lambda rows: rows[1].update(patterns=rows[0]["patterns"]),
        ]:
            _,_,rows=fixture(self.directory,401)
            mutate(rows)
            with self.assertRaises(ValueError):aggregate(rows,SHA,self.directory)

    def test_preflight_plan_cannot_be_truncated_or_forged(self):
        report,_,rows=fixture(self.directory,401)
        report["partitions"]["parsing-01"].pop()
        (self.directory/"preflight.json").write_text(json.dumps(report))
        with self.assertRaises(ValueError):aggregate(rows,SHA,self.directory)
        fixture(self.directory,401)
        with self.assertRaises(ValueError):load_preflight(self.directory,{"checkout":"c"*40})

    def test_exact_native_arguments_and_full_export(self):
        report,inventory,rows=fixture(self.directory,401)
        selected=report["partitions"]["parsing-01"]
        native={k:"killed" if k in selected else "not checked" for k in inventory}
        raw="\n".join(f"{k}: {v}" for k,v in native.items())
        output=self.directory/"out"
        # A synthetic receipt must never be emitted into the real campaign log.
        # Capture its marker and check it locally instead.
        synthetic_log=io.StringIO()
        with redirect_stdout(synthetic_log),mock.patch("shard_mutmut.identity",return_value=IDENTITY),mock.patch("shard_mutmut.subprocess.call",return_value=0) as call,mock.patch("shard_mutmut.export_results",return_value=raw):
            run_shard("parsing-01",output,self.directory)
        marker=synthetic_log.getvalue().strip()
        self.assertTrue(marker.startswith("S19_SHARD "))
        summary=json.loads(marker.removeprefix("S19_SHARD "))
        self.assertEqual(summary["selected"],len(selected))
        self.assertEqual(summary["counts"]["killed"],len(selected))
        self.assertEqual(call.call_args.args[0][-len(selected):],selected)
        r=json.loads((output/"shard.json").read_text())
        self.assertEqual(r["inventory"],native)
        self.assertEqual(r["preflight_inventory_sha256"],report["inventory_sha256"])

    def test_pinned_cli_boolean_value_is_explicit(self):
        with mock.patch("shard_mutmut.command",return_value="inventory") as run:
            self.assertEqual(export_results(),"inventory")
            run.assert_called_once_with("mutmut","results","--all","true")

    def test_complete_results_including_killed_and_unchecked(self):
        name="app.services.parsing.x_parse__mutmut_1"
        raw=f"    {name}: killed\n    {NAMES['ast-responses']}: not checked\n"
        self.assertEqual(parse_results(raw),{name:"killed",NAMES["ast-responses"]:"not checked"})
        for bad in [raw+raw,"bad","",raw+"app.other.x_a__mutmut_1: killed\n"]:
            with self.assertRaises(ValueError):parse_results(bad)

    def test_adaptive_wide_and_conservative_cover_same_exact_universe(self):
        _,inventory,_=fixture(self.directory)
        for profile in PROFILES:
            plan=plan_partitions(inventory,profile)
            members=partition_members(plan,inventory,profile)
            self.assertEqual(set().union(*members.values()),set(inventory))
            self.assertEqual(sum(map(len,members.values())),len(inventory))
            self.assertEqual(plan,plan_partitions(dict(reversed(list(inventory.items()))),profile))
        self.assertLess(len(plan_partitions(inventory,"wide")),len(plan_partitions(inventory,"conservative")))
        with self.assertRaises(ValueError):
            plan_partitions(inventory,"unbounded")
    def test_profile_and_limits_cannot_drift_after_preflight(self):
        report,inventory,_=fixture(self.directory)
        report["partition_profile"]="wide"
        (self.directory/"preflight.json").write_text(json.dumps(report))
        with self.assertRaises(ValueError):
            load_preflight(self.directory)
