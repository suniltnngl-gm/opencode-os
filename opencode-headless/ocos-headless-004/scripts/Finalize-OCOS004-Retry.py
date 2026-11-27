import hashlib, json, sqlite3, subprocess, sys
from pathlib import Path
sys.path.insert(0,r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\aether-foundation")
from aether_runtime.continuity_core import ContinuityStore
from aether_runtime.todo_helper import TodoHelper
from aether_runtime.task_tracking import TaskTracker
from aether_runtime.session_manager import SessionManager

ROOT=Path(r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless")
BASE=ROOT/"ocos-headless-004"
RUNROOT=ROOT/"runs-v0.2.4"/"OCOS-HEADLESS-004"
RUN=RUNROOT/"20261103-135340-281"
PRE=ROOT/"backups"/"pre-OCOS-HEADLESS-004-retry-20261103"
PROJECT=Path(r"C:\Users\Public\projects\opencode-os")
TODO_ID="986dbd96-691c-479c-adf9-65f5a2870216"
TASK_ID="1318fdb2-52ae-56ef-9453-195cf873ac6c"
ATTEMPT_ID="73eec9a1-4718-438d-811b-6007a8883f4f"
LOGICAL_ID="3eaee5fa-69f0-50b9-91bb-90425d816ede"

def readj(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def writej(p,x): p.write_text(json.dumps(x,indent=2,ensure_ascii=False,default=str)+"\n",encoding="utf-8")
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def git(args):
    r=subprocess.run(["git","-C",str(PROJECT),*args],capture_output=True,text=True,encoding="utf-8",errors="replace")
    if r.returncode: raise SystemExit("GIT_POSTSTATE_FAILED:"+r.stderr)
    return r.stdout.strip()

store=ContinuityStore(str(ROOT/".aether"/"state"/"aether.db"))
todos=TodoHelper(store); tasks=TaskTracker(store,todos); sessions=SessionManager(store,tasks)
todo=todos.get(TODO_ID); task=tasks.get_task(TASK_ID); logical=sessions.get_session(LOGICAL_ID)
chain=store.verify_chain()
if not chain.get("valid"): raise SystemExit("AETHER_CHAIN_INVALID")
if todo["status"]!="ready" or todo["authorization"]["status"]!="granted": raise SystemExit("TODO_STATE_MISMATCH")
if task["status"]!="awaiting_verification" or task["latest_verification"]["verdict"]!="inconclusive":
    raise SystemExit("TASK_NOT_INCONCLUSIVE")
if task["attempts"][-1]["attempt_id"]!=ATTEMPT_ID or task["attempts"][-1]["status"]!="succeeded":
    raise SystemExit("RETRY_ATTEMPT_MISMATCH")
if logical["task_id"]!=TASK_ID or any(n["detached_at"] is None for n in logical["native_sessions"]):
    raise SystemExit("LOGICAL_SESSION_OR_NATIVE_ATTACHMENT_MISMATCH")

meta=readj(RUN/"run-metadata.json")
link=readj(RUN/"session-link.json")
events=[json.loads(x) for x in (RUN/"stdout.jsonl").read_text(encoding="utf-8-sig").splitlines() if x.strip()]
tools=[]
for e in events:
    if e.get("type")=="tool_use":
        s=(e.get("part") or {}).get("state") or {}
        tools.append({"tool":(e.get("part") or {}).get("tool"),"input":s.get("input"),"status":s.get("status"),"error":s.get("error")})
if meta["RunId"]!="20261103-135340-281" or meta["ExitCode"]!=0 or meta["SessionIdentityStatus"]!="CAPTURED":
    raise SystemExit("RUN_METADATA_NOT_VALID")
if link["NativeSessionId"]!=meta["NativeSessionId"] or link["Model"]!=meta["Model"]:
    raise SystemExit("SESSION_LINK_MISMATCH")
if len(tools)!=1 or tools[0]["tool"]!="skill" or tools[0]["status"]!="error":
    raise SystemExit("EXPECTED_TOOL_TRACE_MISMATCH")
if tools[0]["input"]!={"id":"list"} or "Unable to load skill list" not in (tools[0]["error"] or ""):
    raise SystemExit("EXPECTED_UNAVAILABLE_LIST_SKILL_ERROR_NOT_FOUND")
if any(t["tool"] in {"glob","grep","read","bash","list","webfetch","websearch"} for t in tools):
    raise SystemExit("UNEXPECTED_TOOL_CALL")
if meta["IsolationAssessment"]["Verified"] is not True: raise SystemExit("STORAGE_ISOLATION_NOT_VERIFIED")

db=sqlite3.connect("file:"+Path(meta["DatabasePath"]).as_posix()+"?mode=ro",uri=True)
db.execute("PRAGMA query_only=ON")
try:
    native=db.execute("SELECT id,directory,agent,model FROM session_v2 WHERE id=?",(meta["NativeSessionId"],)).fetchall()
    integrity=db.execute("PRAGMA integrity_check").fetchone()[0]
    messages=db.execute("SELECT COUNT(*) FROM session_message WHERE session_id=?",(meta["NativeSessionId"],)).fetchone()[0]
finally: db.close()
if integrity!="ok" or len(native)!=1: raise SystemExit("NATIVE_SESSION_DB_CHECK_FAILED")
model=json.loads(native[0][3]) if isinstance(native[0][3],str) else native[0][3]
if model.get("providerID")!="console-openrouter" or model.get("id")!="openrouter/free":
    raise SystemExit("PERSISTED_MODEL_MISMATCH")

pre=readj(PRE/"backup-manifest.json")
pre_git=pre["project_git_state"]
post_git={
 "project":str(PROJECT),"head":git(["rev-parse","HEAD"]),
 "branch":git(["branch","--show-current"]),
 "upstream":git(["rev-parse","--abbrev-ref","--symbolic-full-name","@{u}"]),
 "status_porcelain_v2":git(["status","--porcelain=v2","--branch"]),
 "read_only":True
}
git_unchanged=(pre_git["head"]==post_git["head"] and pre_git["branch"]==post_git["branch"]
               and pre_git["upstream"]==post_git["upstream"]
               and pre_git["status_porcelain_v2"]==post_git["status_porcelain_v2"])
if not git_unchanged: raise SystemExit("PROJECT_GIT_STATE_CHANGED_DURING_RETRY")
backup_checks=[]
for rec in pre["records"]:
    p=Path(rec["backup"])
    if not p.is_file() or sha(p)!=rec["sha256"]: raise SystemExit("PRESTATE_BACKUP_HASH_MISMATCH:"+rec["name"])
    c=sqlite3.connect("file:"+p.as_posix()+"?mode=ro",uri=True)
    c.execute("PRAGMA query_only=ON")
    integrity_b=c.execute("PRAGMA integrity_check").fetchone()[0]
    c.close()
    if integrity_b!="ok": raise SystemExit("PRESTATE_BACKUP_DB_CORRUPT:"+rec["name"])
    backup_checks.append({"name":rec["name"],"sha256":rec["sha256"],"integrity":integrity_b})

verification=readj(BASE/"tracking"/"verification.json")
verification["aether"].update({
 "task_status":task["status"],
 "attempt_id":ATTEMPT_ID,
 "attempt_status":task["attempts"][-1]["status"],
 "verification":task["latest_verification"]["verdict"],
 "verification_event_id":task["latest_verification"]["event_id"],
 "logical_session_status":logical["status"],
 "native_session_id":meta["NativeSessionId"],
 "native_session_attached":False,
 "latest_snapshot_id":logical["latest_snapshot_id"],
 "latest_checkpoint_id":logical["latest_checkpoint_id"],
 "native_probe_snapshot_id":logical["latest_snapshot_id"],
 "native_probe_checkpoint_id":logical["latest_checkpoint_id"]
})
verification["retry_attempt"].update({
 "native_session_message_count":messages,
 "native_session_database_integrity":integrity,
 "native_session_detached_after_completion":True,
 "project_git_unchanged":git_unchanged,
 "project_git_poststate":post_git,
 "tool_permission_list_allowed_but_catalog_tool_unavailable":True
})
verification["recovery"]["disposition"]="OPERATOR_DECISION_REQUIRED"
verification["recovery"]["issues"]=[{"code":"ATTEMPT_AWAITS_VERIFICATION","subject_id":TASK_ID,"disposition":"OPERATOR_DECISION_REQUIRED"}]
verification["pre_retry_state"]={
 "backup_manifest":"backups/pre-OCOS-HEADLESS-004-retry-20261103/backup-manifest.json",
 "backup_checks":backup_checks,
 "project_git_before":pre_git,
 "project_git_after":post_git,
 "unchanged":git_unchanged
}
verification["limitations"]=[
 "Attempt 1 failed task-level scope verification because recursive glob calls returned nested paths.",
 "Attempt 2 completed at process level but did not perform the inventory: the skill tool lookup for id=list failed with Unable to load skill list.",
 "Attempt 2 used no recursive, file-content, shell, browser, MCP, or network tools; no scope violation was observed.",
 "The active OpenCode CLI tool catalog did not expose a usable directory-listing tool despite the agent permission action list being allowed.",
 "A dedicated non-recursive directory-listing tool must be added to the isolated profile and verified before any further live provider request.",
 "A further live request requires a new operator authorization."
]
# Rebuild hashes for all durable OCOS-004 files and run evidence.
durable=[]
for p in BASE.rglob("*"):
    if p.is_file() and "__pycache__" not in p.parts and p.suffix.lower() not in {".pyc",".pyo"} and p.name!="MANIFEST.sha256":
        durable.append(p)
for p in RUNROOT.rglob("*"):
    if p.is_file():
        durable.append(p)
verification["artifact_hashes"]={
 str(p.relative_to(ROOT)).replace("\\","/"):{"bytes":p.stat().st_size,"sha256":sha(p)}
 for p in sorted(set(durable))
}
writej(BASE/"tracking"/"verification.json",verification)

implementation=readj(BASE/"tracking"/"implementation.json")
implementation.update({
 "status":"IMPLEMENTED_PARTIAL",
 "retry_attempt_id":ATTEMPT_ID,
 "retry_run_id":meta["RunId"],
 "retry_native_session_id":meta["NativeSessionId"],
 "retry_execution_result":"SUCCEEDED",
 "retry_task_verification":"INCONCLUSIVE_TOOL_UNAVAILABLE",
 "recovery_disposition":"OPERATOR_DECISION_REQUIRED",
 "next_action":"Provide and verify an isolated non-recursive directory-listing custom tool; obtain new operator authorization before another live request."
})
writej(BASE/"tracking"/"implementation.json",implementation)

# Refresh source artifact hashes after all other records have their final content.
verification=readj(BASE/"tracking"/"verification.json")
durable=[]
for p in BASE.rglob("*"):
    if p.is_file() and "__pycache__" not in p.parts and p.suffix.lower() not in {".pyc",".pyo"} and p.name not in {"MANIFEST.sha256","verification.json"}:
        durable.append(p)
for p in RUNROOT.rglob("*"):
    if p.is_file():
        durable.append(p)
verification["artifact_hashes"]={
 str(p.relative_to(ROOT)).replace("\\","/"):{"bytes":p.stat().st_size,"sha256":sha(p)}
 for p in sorted(set(durable))
}
writej(BASE/"tracking"/"verification.json",verification)

# Update and verify the self-excluding SHA-256 manifest twice because verification.json contains its manifest metrics.
manifest=BASE/"MANIFEST.sha256"
writer=BASE/"scripts"/"Write-OCOS004-Manifest.py"
r=subprocess.run([sys.executable,str(writer)],capture_output=True,text=True)
if r.returncode: raise SystemExit("MANIFEST_WRITE_FAILED:"+r.stderr)
lines=manifest.read_text(encoding="utf-8").splitlines()
verification=readj(BASE/"tracking"/"verification.json")
verification["artifact_manifest"]={"path":"MANIFEST.sha256","entries":len(lines),"verified":len(lines),"failures":0,"self_hash_excluded":True}
verification["static_validation"]={"python_compileall":"PASS","json_files_parsed":len(list(BASE.rglob("*.json"))),"json_syntax":"PASS"}
writej(BASE/"tracking"/"verification.json",verification)
r=subprocess.run([sys.executable,str(writer)],capture_output=True,text=True)
if r.returncode: raise SystemExit("MANIFEST_REFRESH_FAILED:"+r.stderr)
lines=manifest.read_text(encoding="utf-8").splitlines()
fail=[]
for line in lines:
    expected,rel=line.split("  ",1)
    p=(BASE/rel).resolve(strict=True)
    try: p.relative_to(BASE.resolve())
    except ValueError: fail.append(rel+":path_escape"); continue
    if sha(p)!=expected: fail.append(rel+":hash_mismatch")
for p in BASE.rglob("*.json"):
    json.loads(p.read_text(encoding="utf-8-sig"))
if fail: raise SystemExit("MANIFEST_VERIFY_FAILED:"+repr(fail))
# Persist final manifest metrics after second manifest pass, then refresh and verify one final time.
verification=readj(BASE/"tracking"/"verification.json")
verification["artifact_manifest"]={"path":"MANIFEST.sha256","entries":len(lines),"verified":len(lines),"failures":0,"self_hash_excluded":True}
writej(BASE/"tracking"/"verification.json",verification)
r=subprocess.run([sys.executable,str(writer)],capture_output=True,text=True)
if r.returncode: raise SystemExit("FINAL_MANIFEST_REFRESH_FAILED:"+r.stderr)
lines=manifest.read_text(encoding="utf-8").splitlines()
for line in lines:
    expected,rel=line.split("  ",1)
    if sha((BASE/rel).resolve(strict=True))!=expected: raise SystemExit("FINAL_MANIFEST_HASH_FAILURE:"+rel)

# Confirm final continuity and projections after all tracking mutations.
chain=store.verify_chain()
task=tasks.get_task(TASK_ID)
logical=sessions.get_session(LOGICAL_ID)
if not chain.get("valid") or task["status"]!="awaiting_verification" or task["latest_verification"]["verdict"]!="inconclusive":
    raise SystemExit("FINAL_AETHER_STATE_FAILURE")
print(json.dumps({
 "task_status":task["status"],"attempt_status":task["attempts"][-1]["status"],
 "verification":task["latest_verification"]["verdict"],"verification_event_id":task["latest_verification"]["event_id"],
 "logical_session":LOGICAL_ID,"native_sessions":[{"id":n["native_session_id"],"detached_at":n["detached_at"]} for n in logical["native_sessions"]],
 "recovery":"OPERATOR_DECISION_REQUIRED","project_git_unchanged":git_unchanged,
 "prestate_backups":backup_checks,"manifest_entries":len(lines),"manifest_failures":0,
 "continuity":chain
},indent=2))
