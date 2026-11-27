import hashlib, json, sys, sqlite3
from pathlib import Path
sys.path.insert(0, r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\aether-foundation")
sys.path.insert(0, r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\ocos-headless-003")

from aether_runtime.continuity_core import ContinuityStore, ContinuityError
from aether_runtime.todo_helper import TodoHelper
from aether_runtime.task_tracking import TaskTracker
from aether_runtime.session_manager import SessionManager
from aether_runtime.recovery_coordinator import RecoveryCoordinator
from ocos_coordinator import OpenCodeSessionCoordinator

ROOT = Path(r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless")
RUN_ID = "20261103-132521-387"
RUN_ROOT = ROOT / "runs-v0.2.4" / "OCOS-HEADLESS-004"
RUN_DIR = RUN_ROOT / RUN_ID
EVIDENCE_ROOT = RUN_ROOT
TODO_ID = "986dbd96-691c-479c-adf9-65f5a2870216"
TASK_ID = "1318fdb2-52ae-56ef-9453-195cf873ac6c"
ATTEMPT_ID = "6958eb79-2f45-5b19-a519-a5a477bb5e4d"
LOGICAL_SESSION_ID = "3eaee5fa-69f0-50b9-91bb-90425d816ede"
AGENT_ID = "ocos-headless-v024-adapter"
OPERATOR_ID = "operator"

store = ContinuityStore(str(ROOT / ".aether" / "state" / "aether.db"))
todos = TodoHelper(store)
tasks = TaskTracker(store, todos)
sessions = SessionManager(store, tasks)
coordinator = OpenCodeSessionCoordinator(store, todos=todos, tasks=tasks, sessions=sessions)

chain_before = store.verify_chain()
if not chain_before.get("valid"):
    raise SystemExit("AETHER_CONTINUITY_INVALID")

evidence = coordinator.validate_run_evidence(RUN_DIR, evidence_root=EVIDENCE_ROOT)
if evidence["run_id"] != RUN_ID:
    raise SystemExit("RUN_ID_MISMATCH")
if evidence["session_mode"] != "NewSession":
    raise SystemExit("EXPECTED_NEW_SESSION")
if evidence["provider"] != "console-openrouter" or evidence["cli"] != "opencode-cli":
    raise SystemExit("PROVIDER_OR_CLI_MISMATCH")
if evidence["model"] != "console-openrouter/openrouter/free":
    raise SystemExit("MODEL_MISMATCH")
if evidence["agent"] != "ocos-readonly-audit":
    raise SystemExit("AGENT_MISMATCH")

# Independently verify native-session persistence in the isolated OpenCode DB.
db_path = Path(evidence["database_path"])
db = sqlite3.connect("file:" + db_path.as_posix() + "?mode=ro", uri=True)
db.execute("PRAGMA query_only=ON")
try:
    rows = db.execute(
        "SELECT id,directory,agent,model,idle_outcome FROM session_v2 WHERE id=?",
        (evidence["native_session_id"],)
    ).fetchall()
    if len(rows) != 1:
        raise SystemExit("NATIVE_SESSION_NOT_UNIQUELY_PERSISTED")
    row = rows[0]
    message_count = db.execute(
        "SELECT COUNT(*) FROM session_message WHERE session_id=?",
        (evidence["native_session_id"],)
    ).fetchone()[0]
    part_count = db.execute(
        "SELECT COUNT(*) FROM session_part WHERE session_id=?",
        (evidence["native_session_id"],)
    ).fetchone()[0]
    integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
finally:
    db.close()
if integrity != "ok":
    raise SystemExit("OPENCODE_DATABASE_INTEGRITY_FAILURE")
if Path(row[1]).resolve() != Path(evidence["working_directory"]).resolve() or row[2] != evidence["agent"]:
    raise SystemExit("PERSISTED_SESSION_DIRECTORY_OR_AGENT_MISMATCH")
try:
    model_record = json.loads(row[3]) if isinstance(row[3], str) else row[3]
except Exception:
    model_record = None
if not isinstance(model_record, dict):
    raise SystemExit("PERSISTED_MODEL_RECORD_UNREADABLE")
if model_record.get("providerID") != "console-openrouter" or model_record.get("id") != "openrouter/free":
    raise SystemExit("PERSISTED_PROVIDER_MODEL_MISMATCH")

todo = todos.get(TODO_ID)
task = tasks.get_task(TASK_ID)
logical = sessions.get_session(LOGICAL_SESSION_ID)
if todo["status"] != "ready" or todo["authorization"]["status"] != "granted":
    raise SystemExit("TODO_AUTHORIZATION_NOT_READY")
if task["todo_id"] != TODO_ID or task["status"] != "running":
    raise SystemExit("TASK_NOT_RUNNING_OR_WRONG_TODO")
if logical["task_id"] != TASK_ID or logical["status"] != "active":
    raise SystemExit("LOGICAL_SESSION_MISMATCH")
active_attempts = [a for a in task["attempts"] if a["status"] == "running"]
if len(active_attempts) != 1 or active_attempts[0]["attempt_id"] != ATTEMPT_ID:
    raise SystemExit("PRESTARTED_ATTEMPT_NOT_UNIQUE")
attempt = active_attempts[0]
if (attempt["provider"], attempt["cli"], attempt["model"]) != (
    evidence["provider"], evidence["cli"], evidence["model"]
):
    raise SystemExit("PRESTARTED_ATTEMPT_IDENTITY_MISMATCH")
if logical["native_sessions"]:
    raise SystemExit("LOGICAL_SESSION_ALREADY_HAS_NATIVE_SESSION")

for other in sessions.list_sessions():
    for native in other["native_sessions"]:
        if native["native_session_id"] == evidence["native_session_id"]:
            raise SystemExit("NATIVE_SESSION_ALREADY_OWNED_BY_AETHER")

# The live task's tool trace shows a scope violation: recursive glob pattern '*'.
# Record execution success separately from failed task-level scope verification.
sessions.attach_native_session(
    LOGICAL_SESSION_ID,
    provider=evidence["provider"],
    cli=evidence["cli"],
    native_session_id=evidence["native_session_id"],
    owner="opencode",
    operator_id=OPERATOR_ID
)
output_refs = [
    "ocos-run:" + RUN_ID,
    "native-session:" + evidence["native_session_id"],
    str(RUN_DIR / "run-metadata.json"),
    str(RUN_DIR / "session-link.json"),
    str(RUN_DIR / "stdout.jsonl"),
    str(RUN_DIR / "stderr.log"),
    str(RUN_DIR / "combined-output.log"),
    str(RUN_DIR / "preflight" / "preflight-assessment.json"),
]
task = tasks.finish_attempt(
    TASK_ID,
    ATTEMPT_ID,
    actor_id=AGENT_ID,
    status="succeeded",
    exit_code=0,
    outcome=(
        "OpenCode v0.2.4 run completed with captured native session and verified isolated storage. "
        "Task-level scope compliance failed: the agent invoked glob pattern '*' twice, causing "
        "recursive path enumeration contrary to immediate-children-only instruction."
    ),
    output_refs=output_refs
)
task = tasks.record_verification(
    TASK_ID,
    ATTEMPT_ID,
    verifier_id="ocos-headless-004-scope-verifier",
    verifier_kind="system",
    verdict="failed",
    evidence_refs=[
        str(RUN_DIR / "run-metadata.json"),
        str(RUN_DIR / "session-link.json"),
        str(RUN_DIR / "stdout.jsonl"),
        str(ROOT / "ocos-headless-004" / "opencode.readonly-list-only.json"),
    ],
    note=(
        "Execution process exited 0 and its evidence passed v0.2.4 identity/isolation validation. "
        "Independent trace review found two glob tool calls with pattern '*', the second hidden=true. "
        "OpenCode glob recursively enumerated nested paths including node_modules, violating the "
        "explicit immediate-children-only scope. Output was truncated at 100 results. No file contents "
        "were read and no workspace mutation was observed. Task verification is FAILED; no retry "
        "or continuation is authorized by this record."
    )
)

# Save a post-execution AETHER context checkpoint.
sessions.create_snapshot(
    LOGICAL_SESSION_ID,
    actor_kind="system",
    actor_id="ocos-headless-004-reconciler",
    context={
        "work_id": "OCOS-HEADLESS-004",
        "run_id": RUN_ID,
        "native_session_id": evidence["native_session_id"],
        "task_status": task["status"],
        "attempt_status": task["attempts"][-1]["status"],
        "verification": "failed",
        "scope_deviation": "recursive_glob_pattern_star",
        "process_exit_code": 0,
        "execution_performed": True,
        "native_session_resumed": False,
        "automatic_retry": False,
        "provider_fallback": False,
        "model_switch": False,
        "workspace_mutation_observed": False,
        "database_integrity": integrity,
        "persisted_message_count": message_count,
        "persisted_part_count": part_count
    },
    source_refs=output_refs
)
logical = sessions.checkpoint(
    LOGICAL_SESSION_ID,
    operator_id=OPERATOR_ID,
    note="OCOS-004 live run reconciled; scope verification failed; native session deliberately not resumed"
)

assessment = RecoveryCoordinator(store, tasks, sessions).collect().to_dict()
canonical = json.dumps(assessment, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
assessment_record = {
    "schema": "ocos-headless-004-recovery-record-1",
    "work_id": "OCOS-HEADLESS-004",
    "assessment": assessment,
    "assessment_sha256": fingerprint,
    "assessment_mode": "read_only",
    "decision_recorded": False,
    "execution_authorized": False
}
tracking = ROOT / "ocos-headless-004" / "tracking"
tracking.mkdir(parents=True, exist_ok=True)
(tracking / "recovery-assessment.json").write_text(
    json.dumps(assessment_record, indent=2, ensure_ascii=False, default=str) + "\n",
    encoding="utf-8"
)

print(json.dumps({
    "run": evidence,
    "persistence": {
        "database_integrity": integrity,
        "session_row_count": len(rows),
        "message_count": message_count,
        "part_count": part_count,
        "persisted_model": model_record,
        "idle_outcome": row[4]
    },
    "aether": {
        "todo_id": TODO_ID,
        "task_id": TASK_ID,
        "task_status": task["status"],
        "attempt_id": ATTEMPT_ID,
        "attempt_status": task["attempts"][-1]["status"],
        "verification": task["latest_verification"]["verdict"],
        "logical_session_id": LOGICAL_SESSION_ID,
        "logical_session_status": logical["status"],
        "native_session_count": len(logical["native_sessions"]),
        "chain": store.verify_chain()
    },
    "recovery": {
        "disposition": assessment["disposition"],
        "issue_count": len(assessment["issues"]),
        "assessment_sha256": fingerprint,
        "record": str(tracking / "recovery-assessment.json"),
        "read_only": True
    }
}, indent=2, ensure_ascii=False, default=str))
