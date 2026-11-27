import json, sys
sys.path.insert(0, r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\aether-foundation")
from aether_runtime.continuity_core import ContinuityStore
from aether_runtime.todo_helper import TodoHelper
from aether_runtime.task_tracking import TaskTracker
from aether_runtime.session_manager import SessionManager
root = r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless"
db = root + r"\.aether\state\aether.db"
store = ContinuityStore(db)
chain_before = store.verify_chain()
if not chain_before.get("valid"):
    raise SystemExit("CONTINUITY_CHAIN_INVALID")
todos = TodoHelper(store)
tasks = TaskTracker(store, todos)
sessions = SessionManager(store, tasks)
title = "OCOS-HEADLESS-003 — reusable session-aware execution coordinator"
scope = "implement:ocos-headless-003-session-aware-coordinator"
existing = [t for t in todos.list_todos() if t["title"] == title]
if existing:
    raise SystemExit("TRACKING_ITEM_ALREADY_EXISTS:" + existing[0]["todo_id"])
todo = todos.create(
    title, operator_id="operator",
    description=(
      "Build a reusable coordinator adapter that links OpenCode v0.2.4 run evidence "
      "to AETHER logical Task and Session identities. Preserve separate Todo intent, "
      "Task execution attempts, logical sessions, provider-native child sessions, "
      "and content-hashed evidence. Include explicit reconciliation, safe continuation "
      "gates, provider/model identity preservation, idempotency, and read-only recovery "
      "assessment. No automatic replay, fallback, model switching, permission bypass, "
      "workspace-write enablement, or migration of global sessions."
    ),
    priority="high", authorization_required=True,
    authorization_scope=scope,
    tags=["ocos", "headless", "session-aware", "reusable", "tracking", "workflow"]
)
todo = todos.grant_authorization(todo["todo_id"], operator_id="operator", scope=scope)
task = tasks.create_task(todo["todo_id"], actor_id="operator")
session = sessions.create_session(
    task["task_id"], operator_id="operator",
    title="OCOS-HEADLESS-003 implementation and verification"
)
snapshot = sessions.create_snapshot(
    session["session_id"], actor_kind="operator", actor_id="operator",
    context={
      "work_id":"OCOS-HEADLESS-003",
      "objective":"Reusable session-aware execution coordinator",
      "baseline":{
        "headless_runner":"v0.2.4",
        "live_route":"console-openrouter/openrouter/free",
        "native_session_id":"ses_e5fcc6c34ffefGLvk7Quw3TaW9",
        "aether_foundation":"existing services reused; no duplication"
      },
      "scope":[
        "coordinator adapter contract",
        "logical task/run/native-session correlation",
        "evidence integrity validation",
        "session continuation preconditions",
        "failure classification and recovery decision integration",
        "synthetic tests and read-only live reconciliation"
      ],
      "constraints":[
        "preserve v0.2.1-v0.2.4 baselines",
        "do not modify AETHER foundation source during first integration slice",
        "do not write to global OpenCode database or global config",
        "ollama-cloud excluded",
        "no automatic retry, prompt replay, provider fallback, model switch, warming or approval bypass",
        "do not continue the captured probe session as implementation work",
        "all live execution must be separately authorized and verified"
      ],
      "authorization_scope":scope,
      "prestate_backup":"aether-foundation/backups/pre-OCOS-HEADLESS-003-20261103",
      "evidence_refs":[
        "runs-v0.2.4/OCOS-HEADLESS-002-verification.json",
        "runs-v0.2.4/20261103-122758-842/run-metadata.json",
        "runs-v0.2.4/20261103-122758-842/session-link.json"
      ]
    },
    source_refs=[
      "runs-v0.2.4/OCOS-HEADLESS-002-verification.json",
      "runs-v0.2.4/20261103-122758-842/run-metadata.json",
      "runs-v0.2.4/20261103-122758-842/session-link.json"
    ]
)
session = sessions.checkpoint(
    session["session_id"], operator_id="operator",
    note="OCOS-HEADLESS-003 authorized scope and verified v0.2.4 baseline captured"
)
print(json.dumps({
 "todo":{"id":todo["todo_id"],"status":todo["status"],"authorization":todo["authorization"]},
 "task":{"id":task["task_id"],"status":task["status"]},
 "logical_session":{"id":session["session_id"],"status":session["status"],"snapshot_id":session["latest_snapshot_id"],"checkpoint_id":session["latest_checkpoint_id"]},
 "chain_before":chain_before,
 "chain_after":store.verify_chain()
},indent=2))
