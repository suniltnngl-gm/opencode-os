import json, sys
from pathlib import Path
sys.path.insert(0,r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\aether-foundation")
from aether_runtime.continuity_core import ContinuityStore
from aether_runtime.todo_helper import TodoHelper
from aether_runtime.task_tracking import TaskTracker
from aether_runtime.session_manager import SessionManager

ROOT=Path(r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless")
store=ContinuityStore(str(ROOT/".aether"/"state"/"aether.db"))
todos=TodoHelper(store); tasks=TaskTracker(store,todos); sessions=SessionManager(store,tasks)
todo_id="986dbd96-691c-479c-adf9-65f5a2870216"
task_id="1318fdb2-52ae-56ef-9453-195cf873ac6c"
logical_id="3eaee5fa-69f0-50b9-91bb-90425d816ede"
old_native="ses_e5f97ea6affeoZX4MQFwAEKUQV"
attempt_id="73eec9a1-4718-438d-811b-6007a8883f4f"

if not store.verify_chain().get("valid"):
    raise SystemExit("AETHER_CHAIN_INVALID")
todo=todos.get(todo_id)
task=tasks.get_task(task_id)
logical=sessions.get_session(logical_id)
if todo["status"]!="ready" or todo["authorization"]["status"]!="granted":
    raise SystemExit("TODO_NOT_READY_AND_AUTHORIZED")
if task["status"]!="failed" or task["latest_verification"]["verdict"]!="failed":
    raise SystemExit("TASK_NOT_FAILED_AS_EXPECTED")
if not TaskTracker.can_start_attempt(task):
    raise SystemExit("AETHER_TASK_RETRY_NOT_ELIGIBLE")
if logical["task_id"]!=task_id or logical["status"]!="active":
    raise SystemExit("LOGICAL_SESSION_NOT_ACTIVE")
attached=[n for n in logical["native_sessions"] if n["detached_at"] is None]
if len(attached)!=1 or attached[0]["native_session_id"]!=old_native:
    raise SystemExit("OLD_NATIVE_SESSION_ATTACHMENT_AMBIGUOUS")
probe=json.loads((ROOT/"ocos-headless-004"/"tracking"/"native-session-probe.json").read_text(encoding="utf-8-sig"))
if probe["native_probe"]["native_session_id"]!=old_native or probe["continuation_executed"]:
    raise SystemExit("OLD_NATIVE_SESSION_PROBE_MISMATCH")
policy=json.loads((ROOT/"ocos-headless-004"/"tracking"/"agent-policy-test.json").read_text(encoding="utf-8-sig"))
if not policy.get("policy_pass") or policy.get("glob_allow") or not policy.get("glob_deny"):
    raise SystemExit("CORRECTED_POLICY_NOT_VERIFIED")

# Reconcile the previous native-session attachment without resuming it.
sessions.detach_native_session(
    logical_id, old_native, operator_id="operator",
    reason="Prior attempt failed immediate-child-only scope verification. Native session presence was confirmed by preflight, but the operator elected a fresh NewSession retry; the prior native session is retained as evidence and will not be resumed."
)
sessions.create_snapshot(
    logical_id, actor_kind="operator", actor_id="operator",
    context={
        "work_id":"OCOS-HEADLESS-004",
        "retry":"attempt-2",
        "prior_attempt_id":"6958eb79-2f45-5b19-a519-a5a477bb5e4d",
        "prior_native_session_id":old_native,
        "prior_native_session_detached":True,
        "prior_native_session_resumed":False,
        "new_attempt_id":attempt_id,
        "corrected_policy":"list allow; glob deny; wildcard deny",
        "fresh_native_session_required":True,
        "scope":"immediate directory entries only",
        "no_recursive_traversal":True
    },
    source_refs=[
        "ocos-headless-004/tracking/verification.json",
        "ocos-headless-004/tracking/native-session-probe.json",
        "ocos-headless-004/tracking/agent-policy-test.json",
        "backups/pre-OCOS-HEADLESS-004-retry-20261103/backup-manifest.json"
    ]
)
sessions.checkpoint(logical_id,operator_id="operator",
    note="Prior native session detached after read-only presence check; fresh retry authorized; no resume")

task=tasks.get_task(task_id)
task=tasks.start_attempt(
    task_id,provider="console-openrouter",cli="opencode-cli",
    actor_id="ocos-headless-v024-adapter",
    model="console-openrouter/openrouter/free",
    headless=True,execution_policy="read-only",attempt_id=attempt_id
)
logical=sessions.get_session(logical_id)
print(json.dumps({
 "todo_id":todo_id,"todo_status":todo["status"],
 "task_id":task_id,"task_status":task["status"],
 "attempt_id":attempt_id,"attempt_status":task["attempts"][-1]["status"],
 "logical_session_id":logical_id,
 "prior_native_session":{"id":old_native,"detached_at":next(n["detached_at"] for n in logical["native_sessions"] if n["native_session_id"]==old_native)},
 "continuity":store.verify_chain()
},indent=2))
