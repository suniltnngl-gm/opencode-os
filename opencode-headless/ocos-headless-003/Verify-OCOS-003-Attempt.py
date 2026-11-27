import json, sys
sys.path.insert(0, r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\aether-foundation")
from aether_runtime.continuity_core import ContinuityStore
from aether_runtime.task_tracking import TaskTracker
from aether_runtime.todo_helper import TodoHelper
root=r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless"
store=ContinuityStore(root+r"\.aether\state\aether.db")
tasks=TaskTracker(store,TodoHelper(store))
task_id="a0c75052-4387-53d4-b2dc-04f1a770308d"
attempt_id="fc82c12d-a80b-4eff-ad19-37e2a8227940"
task=tasks.get_task(task_id)
attempt=next((a for a in task["attempts"] if a["attempt_id"]==attempt_id),None)
if attempt is None or attempt["status"]!="succeeded":
    raise SystemExit("ATTEMPT_NOT_SUCCESSFULLY_FINISHED")
if task["status"]!="awaiting_verification":
    raise SystemExit("TASK_NOT_AWAITING_VERIFICATION:"+task["status"])
refs=[
 "ocos-headless-003/tracking/implementation.json",
 "ocos-headless-003/tracking/synthetic-tests.txt",
 "ocos-headless-003/tracking/live-v024-validation.json",
 "ocos-headless-003/tracking/static-validation.txt",
 "ocos-headless-003/tracking/cli-help.txt",
 "ocos-headless-003/tracking/json-parse.txt",
 "ocos-headless-003/docs/WORKFLOW.md",
 "ocos-headless-003/ocos_coordinator/session_coordinator.py",
 "ocos-headless-003/tests/test_session_coordinator.py",
 "aether-foundation/backups/pre-OCOS-HEADLESS-003-20261103/backup-manifest.json"
]
task=tasks.record_verification(
 task_id,attempt_id,
 verifier_id="ocos-headless-003-local-verifier",
 verifier_kind="system",
 verdict="passed",
 evidence_refs=refs,
 note="System verification observed 8/8 OCOS synthetic tests PASS, Python compileall PASS, CLI help/command registration PASS, config/schema JSON syntax PASS, and read-only v0.2.4 live run evidence validation PASS. No live probe run was misattributed to this implementation Task; no native session continuation or provider execution was performed."
)
print(json.dumps({
 "task_status":task["status"],
 "todo_status":task["todo_status"],
 "latest_verification":task["latest_verification"],
 "chain":store.verify_chain()
},indent=2))
