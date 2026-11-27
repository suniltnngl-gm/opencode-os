import hashlib, json, sqlite3, sys
from pathlib import Path
sys.path.insert(0,r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\aether-foundation")
sys.path.insert(0,r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\ocos-headless-003")
from aether_runtime.continuity_core import ContinuityStore
from aether_runtime.todo_helper import TodoHelper
from aether_runtime.task_tracking import TaskTracker
from aether_runtime.session_manager import SessionManager
from aether_runtime.recovery_coordinator import RecoveryCoordinator
from ocos_coordinator.session_coordinator import OpenCodeSessionCoordinator

ROOT=Path(r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless")
RUN=ROOT/"runs-v0.2.4"/"OCOS-HEADLESS-004"/"20261103-135340-281"
EVIDENCE_ROOT=ROOT/"runs-v0.2.4"/"OCOS-HEADLESS-004"
BASE=ROOT/"ocos-headless-004"
TODO_ID="986dbd96-691c-479c-adf9-65f5a2870216"
TASK_ID="1318fdb2-52ae-56ef-9453-195cf873ac6c"
ATTEMPT_ID="73eec9a1-4718-438d-811b-6007a8883f4f"
LOGICAL_ID="3eaee5fa-69f0-50b9-91bb-90425d816ede"
NATIVE_ID="ses_e5f7de219ffeJfHizoMWWJmjpF"
RUN_ID="20261103-135340-281"

def jread(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def jwrite(p,v): p.write_text(json.dumps(v,indent=2,ensure_ascii=False,default=str)+"\n",encoding="utf-8")
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()

store=ContinuityStore(str(ROOT/".aether"/"state"/"aether.db"))
todos=TodoHelper(store); tasks=TaskTracker(store,todos); sessions=SessionManager(store,tasks)
coord=OpenCodeSessionCoordinator(store,todos=todos,tasks=tasks,sessions=sessions)
if not store.verify_chain().get("valid"): raise SystemExit("AETHER_CHAIN_INVALID")
todo=todos.get(TODO_ID); task=tasks.get_task(TASK_ID); logical=sessions.get_session(LOGICAL_ID)
if todo["status"]!="ready" or todo["authorization"]["status"]!="granted": raise SystemExit("TODO_NOT_AUTHORIZED")
if task["status"]!="running" or task["attempts"][-1]["attempt_id"]!=ATTEMPT_ID or task["attempts"][-1]["status"]!="running":
    raise SystemExit("RETRY_ATTEMPT_NOT_ACTIVE")
if logical["task_id"]!=TASK_ID or logical["status"]!="active": raise SystemExit("LOGICAL_SESSION_MISMATCH")
if any(n["native_session_id"]==NATIVE_ID for n in logical["native_sessions"]): raise SystemExit("NATIVE_ALREADY_ATTACHED")

evidence=coord.validate_run_evidence(RUN,evidence_root=EVIDENCE_ROOT)
if evidence["run_id"]!=RUN_ID or evidence["native_session_id"]!=NATIVE_ID: raise SystemExit("RUN_IDENTITY_MISMATCH")
if evidence["model"]!="console-openrouter/openrouter/free" or evidence["agent"]!="ocos-readonly-audit":
    raise SystemExit("PROVIDER_OR_AGENT_MISMATCH")
if evidence["session_mode"]!="NewSession": raise SystemExit("EXPECTED_NEW_SESSION")

events=[json.loads(x) for x in (RUN/"stdout.jsonl").read_text(encoding="utf-8-sig").splitlines() if x.strip()]
tools=[]
for e in events:
    if e.get("type")=="tool_use":
        part=e.get("part") or {}; state=part.get("state") or {}
        tools.append({"tool":part.get("tool"),"input":state.get("input"),"status":state.get("status"),
                      "error":state.get("error")})
if len(tools)!=1 or tools[0]["tool"]!="skill" or tools[0]["status"]!="error":
    raise SystemExit("EXPECTED_SINGLE_UNAVAILABLE_SKILL_CALL_NOT_FOUND")
if "Unable to load skill list" not in (tools[0]["error"] or ""):
    raise SystemExit("SKILL_ERROR_NOT_CONFIRMED")
if any(t["tool"] in {"glob","grep","read","bash","list","webfetch","websearch"} for t in tools):
    raise SystemExit("UNEXPECTED_FILESYSTEM_OR_NETWORK_TOOL_CALL")

# Verify isolated native-session persistence and identity.
meta=jread(RUN/"run-metadata.json")
db=sqlite3.connect("file:"+Path(meta["DatabasePath"]).as_posix()+"?mode=ro",uri=True)
db.execute("PRAGMA query_only=ON")
try:
    rows=db.execute("SELECT id,directory,agent,model,idle_outcome FROM session_v2 WHERE id=?",(NATIVE_ID,)).fetchall()
    integrity=db.execute("PRAGMA integrity_check").fetchone()[0]
    message_count=db.execute("SELECT COUNT(*) FROM session_message WHERE session_id=?",(NATIVE_ID,)).fetchone()[0]
finally: db.close()
if len(rows)!=1 or integrity!="ok": raise SystemExit("NATIVE_SESSION_PERSISTENCE_FAILED")
row=rows[0]
model_record=json.loads(row[3]) if isinstance(row[3],str) else row[3]
if Path(row[1]).resolve()!=Path(evidence["working_directory"]).resolve() or row[2]!=evidence["agent"]:
    raise SystemExit("NATIVE_SESSION_DIRECTORY_OR_AGENT_MISMATCH")
if model_record.get("providerID")!="console-openrouter" or model_record.get("id")!="openrouter/free":
    raise SystemExit("NATIVE_SESSION_MODEL_MISMATCH")

# Preserve the native ID in AETHER history, then detach because no continuation is planned.
sessions.attach_native_session(LOGICAL_ID,provider=evidence["provider"],cli=evidence["cli"],
    native_session_id=NATIVE_ID,owner="opencode",operator_id="operator")
refs=[
    "ocos-run:"+RUN_ID,"native-session:"+NATIVE_ID,
    str(RUN/"run-metadata.json"),str(RUN/"session-link.json"),
    str(RUN/"stdout.jsonl"),str(RUN/"stderr.log")
]
task=tasks.finish_attempt(TASK_ID,ATTEMPT_ID,actor_id="ocos-headless-v024-adapter",
    status="succeeded",exit_code=0,
    outcome=("Fresh OpenRouter request completed with a captured, persisted native session. "
             "The requested inventory was not performed: the agent attempted the skill tool with id=list, "
             "which returned 'Unable to load skill list'. The agent then returned NOT_OBSERVED without "
             "using filesystem/search/shell/network tools. Execution succeeded; task result is inconclusive."),
    output_refs=refs)
task=tasks.record_verification(TASK_ID,ATTEMPT_ID,
    verifier_id="ocos-headless-004-retry-verifier",verifier_kind="system",
    verdict="inconclusive",evidence_refs=refs,
    note=("No scope violation was observed. The only tool call was skill(id=list), which errored "
          "'Unable to load skill list'. No list/glob/grep/read/bash/network tool call followed. "
          "The required directory inventory therefore remains NOT_OBSERVED; do not mark the task passed."))

sessions.create_snapshot(LOGICAL_ID,actor_kind="system",actor_id="ocos-headless-004-retry-reconciler",
    context={
      "work_id":"OCOS-HEADLESS-004","retry_attempt":2,"run_id":RUN_ID,
      "attempt_id":ATTEMPT_ID,"native_session_id":NATIVE_ID,
      "process_exit_code":0,"provider_request_completed":True,
      "inventory_result":"NOT_OBSERVED",
      "tool_trace":tools,
      "scope_violation_observed":False,
      "task_verification":"inconclusive",
      "native_session_persisted":True,
      "native_session_resumed":False,
      "automatic_retry":False,
      "provider_fallback":False,
      "model_switch":False
    },source_refs=refs)
sessions.checkpoint(LOGICAL_ID,operator_id="operator",
    note="Retry completed; required listing tool unavailable; task verification inconclusive; no continuation")

sessions.detach_native_session(LOGICAL_ID,NATIVE_ID,operator_id="operator",
    reason="Retry native session retained in AETHER history and run artifacts; no continuation is planned. The requested listing did not occur because skill(id=list) was unavailable.")
logical=sessions.get_session(LOGICAL_ID)
assessment=RecoveryCoordinator(store,tasks,sessions).collect().to_dict()
canonical=json.dumps(assessment,ensure_ascii=False,sort_keys=True,separators=(",",":"))
recovery={"schema":"ocos-headless-004-retry-recovery-1","work_id":"OCOS-HEADLESS-004",
          "assessment":assessment,"assessment_sha256":hashlib.sha256(canonical.encode()).hexdigest(),
          "assessment_mode":"read_only","decision_recorded":False,"execution_authorized":False}
jwrite(BASE/"tracking"/"recovery-assessment-retry.json",recovery)

todo=todos.get(TODO_ID); task=tasks.get_task(TASK_ID); chain=store.verify_chain()
if not chain.get("valid"): raise SystemExit("FINAL_AETHER_CHAIN_INVALID")
verification=jread(BASE/"tracking"/"verification.json")
verification["retry_attempt"]={
 "attempt_id":ATTEMPT_ID,"run_id":RUN_ID,"native_session_id":NATIVE_ID,
 "attempt_status":task["attempts"][-1]["status"],"task_status":task["status"],
 "verification":task["latest_verification"]["verdict"],
 "process_exit_code":meta["ExitCode"],"duration_seconds":meta["DurationSeconds"],
 "stdout_sha256":meta["StdOutSha256"],"stderr_sha256":meta["StdErrSha256"],
 "session_identity_status":meta["SessionIdentityStatus"],
 "storage_isolation_verified":meta["IsolationAssessment"]["Verified"],
 "tool_calls":tools,"inventory_result":"NOT_OBSERVED",
 "scope_violation_observed":False,"native_session_persisted":True,
 "native_session_detached_after_completion":True,"native_session_resumed":False,
 "corrected_config_path":meta["ConfigPath"],
 "pre_retry_backup":"backups/pre-OCOS-HEADLESS-004-retry-20261103/backup-manifest.json"
}
verification["status"]="RETRY_INCONCLUSIVE"
verification["aether"]["task_status"]=task["status"]
verification["aether"]["attempt_id"]=ATTEMPT_ID
verification["aether"]["attempt_status"]=task["attempts"][-1]["status"]
verification["aether"]["verification"]=task["latest_verification"]["verdict"]
verification["aether"]["native_session_id"]=NATIVE_ID
verification["aether"]["native_session_attached"]=False
verification["recovery"]["disposition"]=assessment["disposition"]
verification["recovery"]["issue_count"]=len(assessment["issues"])
verification["recovery"]["issues"]=[{"code":x["code"],"subject_id":x["subject_id"],"disposition":x["disposition"]} for x in assessment["issues"]]
verification["recovery"]["assessment_sha256"]=recovery["assessment_sha256"]
verification["limitations"].append("Retry 2 completed at process level, but OpenCode exposed no list tool; skill(id=list) failed, so the inventory remains NOT_OBSERVED. No recursive or content-reading tools were invoked.")
verification["limitations"].append("A further live request requires a separately scoped operator authorization after an isolated directory-listing capability is provided.")
jwrite(BASE/"tracking"/"verification.json",verification)

implementation=jread(BASE/"tracking"/"implementation.json")
implementation.update({
 "status":"IMPLEMENTED_PARTIAL",
 "retry_attempt_id":ATTEMPT_ID,"retry_run_id":RUN_ID,"retry_native_session_id":NATIVE_ID,
 "retry_execution_result":"SUCCEEDED",
 "retry_task_verification":"INCONCLUSIVE_TOOL_UNAVAILABLE",
 "recovery_disposition":assessment["disposition"],
 "next_action":"Provide a dedicated non-recursive directory-listing tool in the isolated OpenCode profile; a further live request requires separate operator authorization."
})
jwrite(BASE/"tracking"/"implementation.json",implementation)

print(json.dumps({
 "run_id":RUN_ID,"native_session_id":NATIVE_ID,
 "tool_calls":tools,"task_status":task["status"],
 "attempt_status":task["attempts"][-1]["status"],
 "verification":task["latest_verification"]["verdict"],
 "todo_status":todo["status"],"logical_session_status":logical["status"],
 "native_session_detached":logical["native_sessions"][-1]["detached_at"] is not None,
 "recovery_disposition":assessment["disposition"],
 "recovery_issues":[x["code"] for x in assessment["issues"]],
 "continuity":chain
},indent=2))
