import hashlib,json,subprocess,sys
from pathlib import Path
ROOT=Path(r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless")
BASE=ROOT/"ocos-headless-004"
RUNROOT=ROOT/"runs-v0.2.4"/"OCOS-HEADLESS-004"
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def readj(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def writej(p,x): p.write_text(json.dumps(x,indent=2,ensure_ascii=False,default=str)+"\n",encoding="utf-8")
v=readj(BASE/"tracking"/"verification.json")
# Refresh canonical ledger summary from the finalizer's verified state.
sys.path.insert(0,str(ROOT/"aether-foundation"))
from aether_runtime.continuity_core import ContinuityStore
store=ContinuityStore(str(ROOT/".aether"/"state"/"aether.db"))
chain=store.verify_chain()
if not chain.get("valid"): raise SystemExit("AETHER_CHAIN_INVALID")
v["continuity"]=chain
v["corrected_agent_policy"]["second_live_model_request_sent"]=True
v["corrected_agent_policy"]["second_live_model_request_result"]="INCONCLUSIVE_TOOL_UNAVAILABLE"
v["corrected_agent_policy"]["inventory_result"]="NOT_OBSERVED"
v["recovery"]["issue_count"]=1
v["recovery"]["disposition"]="OPERATOR_DECISION_REQUIRED"
v["recovery"]["read_only"]=True
v["recovery"]["decision_recorded"]=False
# Hash all durable project and run artifacts, excluding self-referential files.
durable=[]
for p in BASE.rglob("*"):
    if p.is_file() and "__pycache__" not in p.parts and p.suffix.lower() not in {".pyc",".pyo"} and p.name not in {"MANIFEST.sha256","verification.json"}:
        durable.append(p)
for p in RUNROOT.rglob("*"):
    if p.is_file(): durable.append(p)
v["artifact_hashes"]={
 str(p.relative_to(ROOT)).replace("\\","/"):{"bytes":p.stat().st_size,"sha256":sha(p)}
 for p in sorted(set(durable))
}
# Parse all JSON and compile all source scripts before recording the validation result.
json_files=list(BASE.rglob("*.json"))
for p in json_files: readj(p)
compile_result=subprocess.run([sys.executable,"-m","compileall","-q",str(BASE/"scripts")],capture_output=True,text=True)
if compile_result.returncode: raise SystemExit("PYTHON_COMPILE_FAILED:"+compile_result.stderr)
v["static_validation"]={"python_compileall":"PASS","json_files_parsed":len(json_files),"json_syntax":"PASS"}
writej(BASE/"tracking"/"verification.json",v)
writer=BASE/"scripts"/"Write-OCOS004-Manifest.py"
def make_manifest():
    r=subprocess.run([sys.executable,str(writer)],capture_output=True,text=True)
    if r.returncode: raise SystemExit("MANIFEST_GENERATION_FAILED:"+r.stderr)
    lines=(BASE/"MANIFEST.sha256").read_text(encoding="utf-8").splitlines()
    failures=[]
    for line in lines:
        expected,rel=line.split("  ",1)
        p=(BASE/rel).resolve(strict=True)
        try: p.relative_to(BASE.resolve())
        except ValueError: failures.append(rel+":path_escape"); continue
        if sha(p)!=expected: failures.append(rel+":hash_mismatch")
    if failures: raise SystemExit("MANIFEST_CHECK_FAILED:"+repr(failures))
    return lines
lines=make_manifest()
v=readj(BASE/"tracking"/"verification.json")
v["artifact_manifest"]={"path":"MANIFEST.sha256","entries":len(lines),"verified":len(lines),"failures":0,"self_hash_excluded":True}
writej(BASE/"tracking"/"verification.json",v)
lines=make_manifest()
v=readj(BASE/"tracking"/"verification.json")
v["artifact_manifest"]={"path":"MANIFEST.sha256","entries":len(lines),"verified":len(lines),"failures":0,"self_hash_excluded":True}
writej(BASE/"tracking"/"verification.json",v)
lines=make_manifest()
print(json.dumps({
 "continuity":chain,
 "static_validation":v["static_validation"],
 "manifest_entries":len(lines),
 "manifest_failures":0,
 "artifact_hashes":len(v["artifact_hashes"]),
 "second_live_request_recorded":v["corrected_agent_policy"]["second_live_model_request_sent"],
 "retry_result":v["retry_attempt"]["verification"],
 "recovery":v["recovery"]["disposition"]
},indent=2))
