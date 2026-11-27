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
if attempt is None or attempt["status"]!="running":
    raise SystemExit("EXPECTED_RUNNING_ATTEMPT_NOT_FOUND")
refs=[
 "ocos-headless-003/tracking/implementation.json",
 "ocos-headless-003/tracking/synthetic-tests.txt",
 "ocos-headless-003/tracking/live-v024-validation.json",
 "ocos-headless-003/tracking/static-validation.txt",
 "ocos-headless-003/tracking/cli-help.txt",
 "ocos-headless-003/tracking/json-parse.txt",
 "ocos-headless-003/README.md",
 "ocos-headless-003/docs/WORKFLOW.md",
 "ocos-headless-003/ocos_coordinator/session_coordinator.py",
 "ocos-headless-003/ocosctl.py",
 "ocos-headless-003/tests/test_session_coordinator.py"
]
task=tasks.finish_attempt(
 task_id,attempt_id,actor_id="chatgpt",
 status="succeeded",exit_code=0,
 outcome="OCOS-003 coordinator implemented; 8/8 synthetic tests, compileall, CLI contract, JSON syntax and live v0.2.4 evidence validation passed. No live run ingested and no native session resumed.",
 output_refs=refs
)
print(json.dumps({"task_status":task["status"],"attempt":next(a for a in task["attempts"] if a["attempt_id"]==attempt_id),"chain":store.verify_chain()},indent=2))
