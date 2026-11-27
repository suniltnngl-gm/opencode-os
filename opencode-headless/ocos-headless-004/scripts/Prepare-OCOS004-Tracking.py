import json, sys
sys.path.insert(0, r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\aether-foundation")
from aether_runtime.continuity_core import ContinuityStore, ContinuityError
from aether_runtime.todo_helper import TodoHelper
from aether_runtime.task_tracking import TaskTracker
from aether_runtime.session_manager import SessionManager

ROOT = r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless"
DB = ROOT + r"\.aether\state\aether.db"
TITLE = "OCOS-HEADLESS-004 — live end-to-end task handoff and recovery"
SCOPE = "execute:ocos-headless-004-live-e2e-handoff"
store = ContinuityStore(DB)
before = store.verify_chain()
if not before.get("valid"):
    raise SystemExit("AETHER_CONTINUITY_INVALID")

todos = TodoHelper(store)
tasks = TaskTracker(store, todos)
sessions = SessionManager(store, tasks)

matches = [x for x in todos.list_todos() if x["title"] == TITLE]
if len(matches) > 1:
    raise SystemExit("DUPLICATE_OCOS004_TODOS")
if matches:
    todo = matches[0]
    if todo["authorization"]["scope"] != SCOPE:
        raise SystemExit("EXISTING_TODO_SCOPE_MISMATCH")
else:
    todo = todos.create(
        TITLE,
        operator_id="operator",
        description=(
            "Run one bounded, read-only OpenCode v0.2.4 task using the isolated "
            "OpenRouter Free profile; capture the new native session identity; "
            "validate run metadata/session link/JSONL/output hashes and isolated "
            "database persistence; ingest the completed run into this AETHER Task; "
            "independently verify the attempt; and perform read-only continuity and "
            "recovery assessment. Do not resume or replay the native session."
        ),
        priority="high",
        authorization_required=True,
        authorization_scope=SCOPE,
        tags=["ocos", "headless", "live-e2e", "session-handoff", "recovery", "read-only"]
    )

if todo["authorization"]["status"] == "required":
    todo = todos.grant_authorization(
        todo["todo_id"], operator_id="operator", scope=SCOPE
    )
elif todo["authorization"]["status"] != "granted":
    raise SystemExit("TODO_NOT_AUTHORIZABLE:" + todo["authorization"]["status"])
if todo["status"] != "ready":
    raise SystemExit("TODO_NOT_READY:" + todo["status"])

task = tasks.create_task(todo["todo_id"], actor_id="operator")
session = sessions.create_session(
    task["task_id"], operator_id="operator",
    title="OCOS-004 live handoff and read-only recovery validation"
)
existing_snapshot = next(
    (s for s in session["snapshots"]
     if s.get("context", {}).get("work_id") == "OCOS-HEADLESS-004"),
    None
)
if existing_snapshot is None:
    session = sessions.create_snapshot(
        session["session_id"],
        actor_kind="operator",
        actor_id="operator",
        context={
            "work_id": "OCOS-HEADLESS-004",
            "objective": "Prove one live OpenCode v0.2.4 task can be correlated to an AETHER Task and logical Session, then recovered read-only.",
            "provider": "console-openrouter",
            "cli": "opencode-cli",
            "model": "console-openrouter/openrouter/free",
            "agent": "ocos-readonly-audit",
            "working_directory": r"C:\Users\Public\projects\opencode-os",
            "runner_config": "ocos-headless-004/config.v0.2.4.json",
            "output_root": "runs-v0.2.4/OCOS-HEADLESS-004",
            "isolated_profile": "runs-v0.2.4-profile",
            "prestate_backup": "backups/pre-OCOS-HEADLESS-004-20261103",
            "scope": SCOPE,
            "execution_policy": "read-only",
            "max_live_requests": 1,
            "native_session_continuation": False,
            "automatic_retry": False,
            "automatic_fallback": False,
            "automatic_model_switch": False,
            "ollama_cloud": "EXCLUDED_BY_OPERATOR",
            "global_opencode_database_access": False,
            "global_opencode_config_mutation": False
        },
        source_refs=[
            "ocos-headless-004/config.v0.2.4.json",
            "backups/pre-OCOS-HEADLESS-004-20261103/backup-manifest.json",
            "runs-v0.2.4/OCOS-HEADLESS-002-verification.json",
            "ocos-headless-003/tracking/verification.json"
        ]
    )
    session = sessions.checkpoint(
        session["session_id"], operator_id="operator",
        note="OCOS-004 exact scope, isolated runner config, and pre-state backup captured"
    )

print(json.dumps({
    "todo": {
        "id": todo["todo_id"], "status": todo["status"],
        "authorization": todo["authorization"]
    },
    "task": {"id": task["task_id"], "status": task["status"]},
    "logical_session": {
        "id": session["session_id"], "status": session["status"],
        "snapshot_id": session["latest_snapshot_id"],
        "checkpoint_id": session["latest_checkpoint_id"],
        "native_sessions": len(session["native_sessions"])
    },
    "continuity_before": before,
    "continuity_after": store.verify_chain()
}, indent=2))
