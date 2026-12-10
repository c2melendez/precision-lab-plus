"""Read Mutmut 3.8.0 native metadata; retain raw status codes."""
import json
import sys
from pathlib import Path

def export(root):
    rows = {}
    for path in sorted(Path(root).rglob("*.py.meta")):
        data = json.loads(path.read_text())
        for identity, code in data["exit_code_by_key"].items():
            if identity in rows:
                raise ValueError("duplicate native identity: " + identity)
            if not isinstance(identity, str) or "__mutmut_" not in identity:
                raise ValueError("unexpected native identity")
            rows[identity] = {"id": identity, "raw_exit_code": code,
                              "estimated_seconds": data.get("estimated_durations_by_key", {}).get(identity),
                              "duration_seconds": data.get("durations_by_key", {}).get(identity)}
    if not rows:
        raise ValueError("empty native inventory")
    return {"mutants": sorted(rows), "native_rows": [rows[k] for k in sorted(rows)],
            "scientific_acceptance": "NOT_ADJUDICATED"}

if __name__ == "__main__":
    print(json.dumps(export(sys.argv[1]), indent=2))
