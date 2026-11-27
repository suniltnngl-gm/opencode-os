import json, sys
sys.path.insert(0, r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\aether-foundation")
from aether_runtime.continuity_core import ContinuityStore
from aether_runtime.task_tracking import TaskTracker
from aether_runtime.todo_helper import TodoHelper
from aether_runtime.session_manager import SessionManager
root=r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless"
store=ContinuityStore(root+r"\.aether\state\aether.db")
todos=TodoHelper(store); tasks=TaskTracker(store,todos); sessions=SessionManager(store,tasks)
task_id="a0c75052-4387-53d4-b2dc-04f1a770308d"
session_id="63ecc3e8-5ca6-5c44-826b-e86590aeb707"
task=tasks.get_task(task_id)
if task["status"] != "running":
    raise SystemExit("EXPECTED_ACTIVE_BUILD_ATTEMPT:"+task["status"])
if sessions.get_session(session_id)["status"] != "active":
    raise SystemExit("LOGICAL_SESSION_NOT_ACTIVE")
refs=[
 "ocos-headless-003/README.md",
 "ocos-headless-003/docs/WORKFLOW.md",
 "ocos-headless-003/ocos_coordinator/session_coordinator.py",
 "ocos-headless-003/ocosctl.py",
 "ocos-headless-003/tests/test_session_coordinator.py",
 "ocos-headless-003/tracking/synthetic-tests.txt",
 "ocos-headless-003/tracking/live-v024-validation.json",
 "ocos-headless-003/tracking/static-validation.txt",
 "runs-v0.2.4/OCOS-HEADLESS-002-verification.json"
]
sessions.create_snapshot(
 session_id, actor_kind="operator", actor_id="operator",
 context={
  "work_id":"OCOS-HEADLESS-003",
  "implementation_state":"IMPLEMENTED_PENDING_INDEPENDENT_VERIFICATION_EVENT",
  "test_result":"8/8 synthetic tests PASS",
  "compileall":"PASS",
  "cli_help":"PASS",
  "json_syntax":"PASS",
  "live_evidence_validator":"PASS_READ_ONLY",
  "live_probe_run_ingested_into_implementation_task":False,
  "native_session_continuation_executed":False,
  "aether_source_modified":False,
  "workspace_write_enabled":False,
  "authorization_scope":"implement:ocos-headless-003-session-aware-coordinator",
  "evidence_refs":refs
 },
 source_refs=refs
)
session=sessions.checkpoint(
 session_id, operator_id="operator",
 note="OCOS-003 implementation and verification evidence captured before Task completion"
)
print(json.dumps({
 "task_status":tasks.get_task(task_id)["status"],
 "session_id":session_id,
 "snapshot_id":session["latest_snapshot_id"],
 "checkpoint_id":session["latest_checkpoint_id"],
 "chain":store.verify_chain()
},indent=2))
