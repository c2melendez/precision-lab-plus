"""Read-only reproduction on actual Git objects; never an acceptance or dispatch."""
from datetime import datetime,timezone
import copy,json
from pathlib import Path
from continuity import git,tree,plan

ROOT=Path(__file__).resolve().parents[2]
def main():
    state=json.loads((ROOT/"qa/certification/continuity.json").read_text())
    head=git(ROOT,"rev-parse","HEAD")
    now=datetime.now(timezone.utc)
    live={"repository":state["repository"],"branch":state["canonical_branch"],"head_sha":head,"fetched_at":now.isoformat(),"runs":[]}
    lookup=lambda sha:tree(ROOT,sha)
    before=plan(state,live,lookup,now)
    assert before["state_status"]=="RECONCILE" and before["next_action"] is None,before
    reviewed=copy.deepcopy(state)
    reviewed["reconciled_head_sha"]=head
    after=plan(reviewed,live,lookup,now)
    assert after["state_status"]=="CURRENT" and after["next_action"]==state["next_action"],after
    assert before["accepted_baseline_sha"]==after["accepted_baseline_sha"]==state["technical_baseline_sha"]
    assert all(g["decision"]=="RUN" for g in after["gates"])
    assert next(g for g in after["gates"] if g["gate"]=="h1d")["shadow_scope_active"] is False
    print("SCI_CONTROL_PLANE_ACTUAL_TREES "+json.dumps({"head":head,"baseline":after["accepted_baseline_sha"],"before":before["state_status"],"after_simulated_review":after["state_status"],"actual_git_objects":True,"simulated_cursor_not_persisted":True,"new_pass":0},sort_keys=True))
if __name__=="__main__":
    main()
