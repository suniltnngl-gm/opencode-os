import hashlib, json, sqlite3, sys
from pathlib import Path
sys.path.insert(0, r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\aether-foundation")
sys.path.insert(0, r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\ocos-headless-003")

from aether_runtime.continuity_core import ContinuityStore
from aether_runtime.todo_helper import TodoHelper
from aether_runtime.task_tracking import TaskTracker
from aether_runtime.session_manager import SessionManager
from aether_runtime.recovery_coordinator import RecoveryCoordinator
from ocos_coordinator import OpenCodeSessionCoordinator

ROOT = Path(r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless")
BASE = ROOT / "ocos-headless-004"
RUN = ROOT / "runs-v0.2.4" / "OCOS-HEADLESS-004" / "20261103-132521-387"
PREFLIGHT = ROOT / "runs-v0.2.4" / "OCOS-HEADLESS-004" / "20261103-132420-744"
SESSION_PROBE = ROOT / "runs-v0.2.4" / "OCOS-HEADLESS-004" / "20261103-133044-497"
TODO_ID = "986dbd96-691c-479c-adf9-65f5a2870216"
TASK_ID = "1318fdb2-52ae-56ef-9453-195cf873ac6c"
ATTEMPT_ID = "6958eb79-2f45-5b19-a519-a5a477bb5e4d"
LOGICAL_SESSION_ID = "3eaee5fa-69f0-50b9-91bb-90425d816ede"
NATIVE_ID = "ses_e5f97ea6affeoZX4MQFwAEKUQV"
RUN_ID = "20261103-132521-387"

def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")

meta = read_json(RUN / "run-metadata.json")
link = read_json(RUN / "session-link.json")
preflight_meta = read_json(PREFLIGHT / "run-metadata.json")
session_probe_meta = read_json(SESSION_PROBE / "run-metadata.json")
policy = read_json(BASE / "tracking" / "agent-policy-test.json")

store = ContinuityStore(str(ROOT / ".aether" / "state" / "aether.db"))
todos = TodoHelper(store)
tasks = TaskTracker(store, todos)
sessions = SessionManager(store, tasks)
coordinator = OpenCodeSessionCoordinator(store, todos=todos, tasks=tasks, sessions=sessions)

evidence = coordinator.validate_run_evidence(
    RUN, evidence_root=ROOT / "runs-v0.2.4" / "OCOS-HEADLESS-004"
)
if evidence["native_session_id"] != NATIVE_ID:
    raise SystemExit("LIVE_RUN_SESSION_ID_MISMATCH")

# Independently summarize the OpenCode JSONL trace without copying path listings.
events = [json.loads(line) for line in (RUN / "stdout.jsonl").read_text(encoding="utf-8-sig").splitlines() if line.strip()]
tool_calls = []
for event in events:
    if event.get("type") == "tool_use":
        part = event.get("part") or {}
        state = part.get("state") or {}
        inputs = state.get("input") or {}
        tool_calls.append({
            "tool": part.get("tool"),
            "pattern": inputs.get("pattern"),
            "hidden": inputs.get("hidden", False),
            "status": state.get("status"),
            "output_truncated": bool((state.get("output") or "").find("Results are truncated") >= 0)
        })
if len(tool_calls) != 2 or any(c["tool"] != "glob" or c["pattern"] != "*" for c in tool_calls):
    raise SystemExit("EXPECTED_SCOPE_DEVIATION_TRACE_NOT_FOUND")
if not policy.get("policy_pass"):
    raise SystemExit("CORRECTED_AGENT_POLICY_TEST_NOT_PASSING")
if policy.get("glob_allow") is not False or policy.get("glob_deny") is not True:
    raise SystemExit("CORRECTED_POLICY_NOT_FAIL_CLOSED")

# Independently verify persisted OpenCode native session metadata.
db_path = Path(meta["DatabasePath"])
db = sqlite3.connect("file:" + db_path.as_posix() + "?mode=ro", uri=True)
db.execute("PRAGMA query_only=ON")
try:
    rows = db.execute(
        "SELECT id,directory,agent,model,idle_outcome FROM session_v2 WHERE id=?",
        (NATIVE_ID,)
    ).fetchall()
    if len(rows) != 1:
        raise SystemExit("NATIVE_SESSION_ROW_NOT_UNIQUE")
    row = rows[0]
    message_count = db.execute(
        "SELECT COUNT(*) FROM session_message WHERE session_id=?", (NATIVE_ID,)
    ).fetchone()[0]
    part_count = db.execute(
        "SELECT COUNT(*) FROM session_part WHERE session_id=?", (NATIVE_ID,)
    ).fetchone()[0]
    db_integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
finally:
    db.close()
model_record = json.loads(row[3]) if isinstance(row[3], str) else row[3]
if db_integrity != "ok" or model_record.get("providerID") != "console-openrouter" or model_record.get("id") != "openrouter/free":
    raise SystemExit("NATIVE_SESSION_DATABASE_CHECK_FAILED")

if session_probe_meta.get("SessionIdentityStatus") != "EXISTING_SESSION_CONFIRMED":
    raise SystemExit("SESSION_LIST_PROBE_NOT_CONFIRMED")
if session_probe_meta.get("PromptLength") != 0 or session_probe_meta.get("SessionMode") != "ExistingSession":
    raise SystemExit("SESSION_LIST_PROBE_WAS_NOT_PREFLIGHT_ONLY")
if session_probe_meta.get("NativeSessionId") != NATIVE_ID:
    raise SystemExit("SESSION_LIST_PROBE_ID_MISMATCH")

# Record the post-probe state in the canonical AETHER logical session.
task = tasks.get_task(TASK_ID)
todo = todos.get(TODO_ID)
logical = sessions.get_session(LOGICAL_SESSION_ID)
if task["status"] != "failed" or task["latest_verification"]["verdict"] != "failed":
    raise SystemExit("TASK_FAILURE_DISPOSITION_CHANGED")
if logical["native_sessions"][0]["native_session_id"] != NATIVE_ID:
    raise SystemExit("AETHER_NATIVE_SESSION_LINK_MISSING")

existing = next(
    (s for s in logical["snapshots"] if s.get("context", {}).get("work_id") == "OCOS-HEADLESS-004"
     and s.get("context", {}).get("native_probe_disposition") == "CONFIRMED_PRESENT"),
    None
)
if existing is None:
    refs = [
        str(BASE / "README.md"),
        str(BASE / "docs" / "WORKFLOW.md"),
        str(BASE / "config.v0.2.4.json"),
        str(BASE / "opencode.readonly-list-only.json"),
        str(BASE / "tracking" / "agent-policy-test.json"),
        str(BASE / "tracking" / "native-session-probe.json"),
        str(BASE / "tracking" / "recovery-assessment.json"),
        str(RUN / "run-metadata.json"),
        str(RUN / "session-link.json"),
        str(SESSION_PROBE / "run-metadata.json")
    ]
    sessions.create_snapshot(
        LOGICAL_SESSION_ID,
        actor_kind="system",
        actor_id="ocos-headless-004-finalizer",
        context={
            "work_id": "OCOS-HEADLESS-004",
            "task_status": "failed",
            "attempt_process_status": "succeeded",
            "attempt_verification": "failed",
            "scope_deviation": "recursive_glob_pattern_star",
            "native_probe_disposition": "CONFIRMED_PRESENT",
            "native_session_id": NATIVE_ID,
            "continuation_disposition": "CONTINUATION_CANDIDATE_REQUIRES_OPERATOR_APPROVAL",
            "continuation_executed": False,
            "corrected_agent_policy": {
                "list_allow": True, "glob_deny": True, "glob_allow": False,
                "wildcard_deny": True, "policy_pass": True
            },
            "live_provider_requests": 1,
            "automatic_retry": False,
            "provider_fallback": False,
            "model_switch": False,
            "native_session_resumed": False
        },
        source_refs=refs
    )
    sessions.checkpoint(
        LOGICAL_SESSION_ID,
        operator_id="operator",
        note="OCOS-004 native session presence confirmed; continuation remains approval-gated; recursive-tool policy corrected"
    )

assessment = RecoveryCoordinator(store, tasks, sessions).collect().to_dict()
canonical = json.dumps(assessment, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
recovery_record = {
    "schema": "ocos-headless-004-recovery-record-1",
    "work_id": "OCOS-HEADLESS-004",
    "assessment": assessment,
    "assessment_sha256": fingerprint,
    "assessment_mode": "read_only",
    "decision_recorded": False,
    "execution_authorized": False,
    "provider_probe_evidence": str(BASE / "tracking" / "native-session-probe.json")
}
write_json(BASE / "tracking" / "recovery-assessment-post-probe.json", recovery_record)

task = tasks.get_task(TASK_ID)
todo = todos.get(TODO_ID)
logical = sessions.get_session(LOGICAL_SESSION_ID)
chain = store.verify_chain()
if not chain.get("valid"):
    raise SystemExit("FINAL_AETHER_CHAIN_INVALID")

backup = read_json(ROOT / "backups" / "pre-OCOS-HEADLESS-004-20261103" / "backup-manifest.json")
backup_records = {x["name"]: x for x in backup["records"]}

files = [
    BASE / "README.md",
    BASE / "docs" / "WORKFLOW.md",
    BASE / "config.v0.2.4.json",
    BASE / "opencode.readonly-list-only.json",
    BASE / "scripts" / "Test-ReadOnlyAgentPolicy.ps1",
    BASE / "scripts" / "Reconcile-OCOS004-Run.py",
    BASE / "scripts" / "Assess-OCOS004-NativeSession.py",
    BASE / "tracking" / "agent-policy-test.json",
    BASE / "tracking" / "native-session-probe.json",
    BASE / "tracking" / "recovery-assessment.json",
    BASE / "tracking" / "recovery-assessment-post-probe.json",
    RUN / "run-metadata.json",
    RUN / "session-link.json",
    RUN / "stdout.jsonl",
    RUN / "stderr.log",
    SESSION_PROBE / "run-metadata.json",
    SESSION_PROBE / "preflight" / "sessions.stdout.json"
]
artifact_hashes = {
    str(path.relative_to(ROOT)).replace("\\", "/"): {
        "bytes": path.stat().st_size, "sha256": sha(path)
    } for path in files
}

verification = {
    "schema": "ocos-headless-004-verification-1",
    "work_id": "OCOS-HEADLESS-004",
    "date": "2026-11-03",
    "status": "PARTIAL_FAILED_TASK_VERIFICATION",
    "aether": {
        "todo_id": TODO_ID,
        "todo_status": todo["status"],
        "authorization_scope": todo["authorization"]["scope"],
        "authorization_status": todo["authorization"]["status"],
        "task_id": TASK_ID,
        "task_status": task["status"],
        "attempt_id": ATTEMPT_ID,
        "attempt_status": task["attempts"][-1]["status"],
        "attempt_exit_code": task["attempts"][-1]["finish"]["exit_code"],
        "verification": task["latest_verification"]["verdict"],
        "verification_event_id": task["latest_verification"]["event_id"],
        "logical_session_id": LOGICAL_SESSION_ID,
        "logical_session_status": logical["status"],
        "native_session_id": NATIVE_ID,
        "native_session_attached": len(logical["native_sessions"]) == 1,
        "native_probe_snapshot_id": logical["latest_snapshot_id"],
        "native_probe_checkpoint_id": logical["latest_checkpoint_id"]
    },
    "execution": {
        "runner_version": meta["RunnerVersion"],
        "run_id": meta["RunId"],
        "state": meta["State"],
        "exit_code": meta["ExitCode"],
        "duration_seconds": meta["DurationSeconds"],
        "provider": evidence["provider"],
        "cli": evidence["cli"],
        "model": evidence["model"],
        "agent": evidence["agent"],
        "working_directory": evidence["working_directory"],
        "session_mode": meta["SessionMode"],
        "native_session_id": meta["NativeSessionId"],
        "session_identity_status": meta["SessionIdentityStatus"],
        "prompt_stored": meta["PromptStored"],
        "prompt_sha256": meta["PromptSha256"],
        "stdout_sha256": meta["StdOutSha256"],
        "stderr_sha256": meta["StdErrSha256"],
        "combined_output_sha256": meta["CombinedOutputSha256"],
        "storage_isolation_verified": meta["IsolationAssessment"]["Verified"],
        "database_path": meta["DatabasePath"],
        "evidence_validation": "PASS"
    },
    "scope_conformance": {
        "result": "FAIL",
        "tool_call_count": len(tool_calls),
        "tool_calls": tool_calls,
        "reason": "Two recursive glob pattern '*' calls violated immediate-children-only scope.",
        "nested_node_modules_paths_returned": True,
        "tool_output_truncated_at_100_results": True,
        "file_content_read_tool_calls": 0,
        "shell_tool_calls": 0,
        "edit_or_write_tool_calls": 0,
        "mcp_or_network_tool_calls": 0,
        "workspace_mutation_observed": False
    },
    "persistence": {
        "sqlite_integrity": db_integrity,
        "session_row_count": len(rows),
        "session_message_count": message_count,
        "session_part_count": part_count,
        "persisted_agent": row[2],
        "persisted_directory": row[1],
        "persisted_model": model_record,
        "idle_outcome": row[4]
    },
    "native_session_probe": {
        "run_id": session_probe_meta["RunId"],
        "result": session_probe_meta["SessionIdentityStatus"],
        "session_mode": session_probe_meta["SessionMode"],
        "prompt_length": session_probe_meta["PromptLength"],
        "directory": session_probe_meta["ExistingSessionRecord"]["Directory"],
        "isolation_verified": session_probe_meta["IsolationAssessment"]["Verified"],
        "continuation_disposition": "CONTINUATION_CANDIDATE_REQUIRES_OPERATOR_APPROVAL",
        "continuation_executed": False,
        "execution_authorized": False
    },
    "corrected_agent_policy": {
        "result": "PASS",
        "list_allow": policy["list_allow"],
        "glob_deny": policy["glob_deny"],
        "glob_allow": policy["glob_allow"],
        "wildcard_deny": policy["wildcard_deny"],
        "evidence": "tracking/agent-policy-test.json",
        "selected_for_future_runs": True,
        "second_live_model_request_sent": False
    },
    "recovery": {
        "disposition": assessment["disposition"],
        "issue_count": len(assessment["issues"]),
        "issues": [
            {
                "code": issue["code"],
                "subject_id": issue["subject_id"],
                "disposition": issue["disposition"]
            } for issue in assessment["issues"]
        ],
        "assessment_sha256": fingerprint,
        "read_only": True,
        "decision_recorded": False
    },
    "prestate_backup": {
        "path": "backups/pre-OCOS-HEADLESS-004-20261103",
        "aether_database": backup_records["aether.db"],
        "isolated_opencode_database": backup_records["opencode-isolated.db"],
        "source_mutation": False
    },
    "continuity": chain,
    "policy": {
        "automatic_retry": False,
        "automatic_prompt_replay": False,
        "automatic_provider_fallback": False,
        "automatic_model_switch": False,
        "native_session_continuation": False,
        "global_opencode_database_mutation": False,
        "global_opencode_config_mutation": False,
        "ollama_cloud_route": "EXCLUDED_BY_OPERATOR"
    },
    "artifact_hashes": artifact_hashes,
    "limitations": [
        "The live task failed scope verification and is not a successful immediate-child inventory.",
        "No second model request was sent after the corrected list-only policy was validated.",
        "A native session-list preflight confirms presence in the isolated database but does not prove safe resumability.",
        "AETHER RecoveryCoordinator remains generic and reports native-session reconciliation required; no recovery decision was recorded.",
        "No global git pre-state was captured for the target project, so workspace immutability is based on the recorded agent tool trace and absence of mutation tools, not a before/after git comparison."
    ]
}
write_json(BASE / "tracking" / "verification.json", verification)

implementation = {
    "schema": "ocos-headless-004-implementation-1",
    "work_id": "OCOS-HEADLESS-004",
    "status": "IMPLEMENTED_PARTIAL",
    "todo_id": TODO_ID,
    "task_id": TASK_ID,
    "attempt_id": ATTEMPT_ID,
    "logical_session_id": LOGICAL_SESSION_ID,
    "live_run_id": RUN_ID,
    "native_session_id": NATIVE_ID,
    "execution_result": "SUCCEEDED",
    "task_verification": "FAILED_SCOPE_CONFORMANCE",
    "corrective_policy": "LIST_ONLY_GLOB_DENIED",
    "recovery_disposition": assessment["disposition"],
    "next_action": "New operator authorization is required before another live provider request or native session continuation."
}
write_json(BASE / "tracking" / "implementation.json", implementation)

print(json.dumps({
    "status": verification["status"],
    "task_status": task["status"],
    "verification": task["latest_verification"]["verdict"],
    "recovery_disposition": assessment["disposition"],
    "continuity": chain,
    "artifact_count": len(artifact_hashes),
    "verification_file": str(BASE / "tracking" / "verification.json"),
    "implementation_file": str(BASE / "tracking" / "implementation.json")
}, indent=2))
