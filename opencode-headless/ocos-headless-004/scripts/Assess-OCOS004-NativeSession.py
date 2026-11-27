import json, sys
from pathlib import Path
sys.path.insert(0, r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\aether-foundation")
sys.path.insert(0, r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\ocos-headless-003")
from aether_runtime.continuity_core import ContinuityStore
from aether_runtime.todo_helper import TodoHelper
from aether_runtime.task_tracking import TaskTracker
from aether_runtime.session_manager import SessionManager
from ocos_coordinator import OpenCodeSessionCoordinator

root = Path(r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless")
preflight = root / "runs-v0.2.4" / "OCOS-HEADLESS-004" / "20261103-133044-497" / "run-metadata.json"
run_metadata = root / "runs-v0.2.4" / "OCOS-HEADLESS-004" / "20261103-132521-387" / "run-metadata.json"
probe_meta = json.loads(preflight.read_text(encoding="utf-8-sig"))
source_meta = json.loads(run_metadata.read_text(encoding="utf-8-sig"))
session_id = "ses_e5f97ea6affeoZX4MQFwAEKUQV"
if probe_meta.get("SessionIdentityStatus") != "EXISTING_SESSION_CONFIRMED":
    raise SystemExit("NATIVE_SESSION_PROBE_NOT_CONFIRMED")
if probe_meta.get("NativeSessionId") != session_id:
    raise SystemExit("NATIVE_SESSION_ID_MISMATCH")
if probe_meta.get("SessionMode") != "ExistingSession" or probe_meta.get("PromptLength") != 0:
    raise SystemExit("PROBE_WAS_NOT_READ_ONLY_PREFLIGHT")
if probe_meta.get("IsolationAssessment", {}).get("Verified") is not True:
    raise SystemExit("PROBE_STORAGE_ISOLATION_NOT_VERIFIED")
record = probe_meta.get("ExistingSessionRecord") or {}
if record.get("Id") != session_id:
    raise SystemExit("PROBE_SESSION_RECORD_MISSING")
if Path(record.get("Directory", "")).resolve() != Path(source_meta["WorkingDirectory"]).resolve():
    raise SystemExit("PROBE_DIRECTORY_MISMATCH")

native_probe = {
    "native_session_id": session_id,
    "provider": "console-openrouter",
    "cli": "opencode-cli",
    "model": "console-openrouter/openrouter/free",
    "working_directory": source_meta["WorkingDirectory"],
    "database_path": probe_meta["DatabasePath"],
    "available": True,
    "checked_at": probe_meta["FinishedAtUtc"],
    "probe_run_id": probe_meta["RunId"],
    "probe_mode": "session-list-preflight-only",
    "prompt_sent": False
}

store = ContinuityStore(str(root / ".aether" / "state" / "aether.db"))
todos = TodoHelper(store)
tasks = TaskTracker(store, todos)
sessions = SessionManager(store, tasks)
coordinator = OpenCodeSessionCoordinator(store, todos=todos, tasks=tasks, sessions=sessions)
assessment = coordinator.assess_continuation(
    "3eaee5fa-69f0-50b9-91bb-90425d816ede",
    native_session_id=session_id,
    provider="console-openrouter",
    cli="opencode-cli",
    model="console-openrouter/openrouter/free",
    working_directory=source_meta["WorkingDirectory"],
    native_probe=native_probe
)
if assessment.get("execution_authorized") is not False or assessment.get("execution_performed") is not False:
    raise SystemExit("CONTINUATION_POLICY_INVARIANT_FAILED")
record_out = {
    "schema": "ocos-headless-004-native-session-probe-1",
    "work_id": "OCOS-HEADLESS-004",
    "native_probe": native_probe,
    "continuation_assessment": assessment,
    "continuation_executed": False,
    "operator_approval_present": False
}
tracking = root / "ocos-headless-004" / "tracking"
(tracking / "native-session-probe.json").write_text(
    json.dumps(record_out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
)
print(json.dumps(record_out, indent=2, ensure_ascii=False))
