#!/usr/bin/env python3
"""Adaptive, provider-aware context orchestration built on the AI Context Gateway."""
from __future__ import annotations
import argparse, hashlib, json, os, re, sqlite3, subprocess, sys, tempfile
from datetime import datetime, timezone
from pathlib import Path

VERSION="0.2.0"
PROMPT_VERSION="same-model-compaction-recovery-v1"
SECRET_RE=re.compile(r"(?i)(api[_-]?key|access[_-]?token|client[_-]?secret|password|passwd|secret)(\s*[:=]\s*)([^\s,;]+)")
BEARER_RE=re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
TOKEN_RE=re.compile(r"\b(?:AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_-]{20,})\b")

def now():
    return datetime.now(timezone.utc).isoformat()

def json_stable(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":"))

def digest_text(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def digest_file(path):
    digest=hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b""):
            digest.update(chunk)
    return digest.hexdigest()

def redact(value):
    value=SECRET_RE.sub(lambda m:m.group(1)+m.group(2)+"[REDACTED]",str(value))
    value=BEARER_RE.sub("[REDACTED]",value)
    value=TOKEN_RE.sub("[REDACTED]",value)
    value=re.sub(r"(?s)-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
                 "[REDACTED PRIVATE KEY]",value)
    return value

def token_count(text, tokenizer="heuristic"):
    if tokenizer=="heuristic":
        return (len(text)+2)//3, "ceil(serialized_characters/3); heuristic"
    if tokenizer.startswith("tiktoken:"):
        encoding_name=tokenizer.split(":",1)[1]
        try:
            import tiktoken
        except ImportError as exc:
            raise RuntimeError("tiktoken adapter requested but package is not installed") from exc
        enc=tiktoken.get_encoding(encoding_name)
        return len(enc.encode(text)), "tiktoken encoding:"+encoding_name
    raise ValueError("Unsupported tokenizer adapter")

def fit_budget(payload,budget,tokenizer):
    payload=json.loads(json.dumps(payload,ensure_ascii=False))
    def size():
        return token_count(json_stable(payload),tokenizer)[0]
    truncated=False
    for field in ("evidence_packs","sections","evidence","summaries","rows","results"):
        items=payload.get(field)
        while isinstance(items,list) and items and size()>budget:
            items.pop()
            truncated=True
    metadata=payload.get("metadata") or {}
    # Older compactions are superseded; retain the newest summary before tool details.
    compactions=metadata.get("compactions",[])
    while isinstance(compactions,list) and len(compactions)>1 and size()>budget:
        compactions.pop(0)
        truncated=True
    for field in ("tool_calls","shell_events"):
        items=metadata.get(field,[])
        while isinstance(items,list) and items and size()>budget:
            items.pop(0)
            truncated=True
    while isinstance(compactions,list) and compactions and size()>budget:
        latest=compactions[-1]
        text=str(latest.get("summary",""))
        if not text: break
        latest["summary"]=text[:max(0,len(text)-max(64,len(text)//4))]
        latest["summary_truncated"]=True
        truncated=True
    response=str(payload.get("response_text",""))
    while size()>budget and response:
        response=response[:max(0,len(response)-max(64,len(response)//4))]
        payload["response_text"]=response
        truncated=True
    summary=str(payload.get("summary",""))
    while size()>budget and summary:
        summary=summary[:max(0,len(summary)-max(32,len(summary)//4))]
        payload["summary"]=summary
        truncated=True
    payload["estimated_tokens"],payload["token_estimator"]=token_count(json_stable(payload),tokenizer)
    if truncated: payload["budget_truncated"]=True
    # If the metadata envelope itself exceeds the requested budget, expose that fact explicitly.
    payload["budget_satisfied"]=payload["estimated_tokens"]<=budget
    return payload

def emit(value,output=None):
    rendered=json.dumps(value,ensure_ascii=False,indent=2)
    if output:
        target=Path(output); target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(rendered+"\n",encoding="utf-8")
    print(rendered)

def cache_get(root,key):
    path=Path(root)/(key+".json")
    if not path.is_file(): return None
    try:
        envelope=json.loads(path.read_text(encoding="utf-8"))
        if envelope.get("key")==key and envelope.get("version")==VERSION:
            os.utime(path,None)
            return envelope.get("payload")
    except (OSError,ValueError):
        return None
    return None

def cache_put(root,key,payload,max_entries=128,max_bytes=128*1024*1024):
    folder=Path(root); folder.mkdir(parents=True,exist_ok=True)
    target=folder/(key+".json")
    temp=target.with_suffix(".tmp")
    temp.write_text(json.dumps({"version":VERSION,"key":key,"created_at":now(),"payload":payload},ensure_ascii=False,indent=2),encoding="utf-8")
    os.replace(temp,target)
    entries=sorted(folder.glob("*.json"),key=lambda p:p.stat().st_mtime_ns)
    total=sum(p.stat().st_size for p in entries)
    while entries and (len(entries)>max_entries or total>max_bytes):
        victim=entries.pop(0)
        try:
            n=victim.stat().st_size; victim.unlink(); total-=n
        except OSError:
            pass

def outline(text,max_lines=80):
    """Deterministic structural outline; not a semantic model summary."""
    result=[]
    for line_no,line in enumerate(text.splitlines(),1):
        stripped=line.strip()
        if not stripped: continue
        if (stripped.startswith("#") or
            re.match(r"(?i)^(objective|scope|decision|status|completed|active|blocked|next|risk|requirement|invariant)\b",stripped) or
            re.match(r"^[-*]\s+.*(?i:decision|blocked|complete|pending|must not|authorized|next|risk)",stripped)):
            result.append({"line":line_no,"text":redact(stripped[:500])})
            if len(result)>=max_lines: break
    return result

def inspect_source(path,gateway,cache_dir,head,tail,pattern,per_file_budget):
    with tempfile.NamedTemporaryFile(suffix=".json",delete=False) as tmp:
        output=tmp.name
    args=[sys.executable,str(gateway),"file","--path",str(path),"--cache-dir",str(cache_dir),
          "--head",str(head),"--tail",str(tail),"--token-budget",str(per_file_budget),"--output",output]
    if pattern: args.extend(["--pattern",pattern])
    try:
        completed=subprocess.run(args,capture_output=True,text=True,check=False)
        if completed.returncode:
            raise RuntimeError(f"File inspector failed for {path}: {completed.stderr.strip()}")
        return json.loads(Path(output).read_text(encoding="utf-8"))
    finally:
        try: os.unlink(output)
        except OSError: pass

def pack_command(args):
    gateway=Path(args.gateway).resolve()
    sources=[Path(x).resolve() for x in args.files]
    missing=[str(p) for p in sources if not p.is_file()]
    if missing: raise FileNotFoundError("Missing source files: "+", ".join(missing))
    source_identity=[]
    for p in sources:
        stat=p.stat()
        source_identity.append({"path":str(p),"size":stat.st_size,"mtime_ns":stat.st_mtime_ns,
                                "sha256":digest_file(p)})
    key=digest_text(json_stable({"version":VERSION,"sources":source_identity,"head":args.head,"tail":args.tail,
                                "pattern":args.pattern,"budget":args.token_budget,"tokenizer":args.tokenizer}))
    cached=cache_get(args.cache_dir,key)
    if cached is not None:
        cached["cache_hit"]=True
        emit(fit_budget(cached,args.token_budget,args.tokenizer),args.output)
        return
    # Allocate a deterministic share to each source, preserving room for the manifest envelope.
    per_file=max(200,args.token_budget//max(1,len(sources)+1))
    packs=[]
    for path in sources:
        packs.append(inspect_source(path,gateway,args.cache_dir,args.head,args.tail,args.pattern,per_file))
    sections=[]
    for pack_item in packs:
        excerpts="\\n".join(x.get("text","") for x in pack_item.get("evidence",[]))
        sections.append({"source":pack_item.get("source"),"sha256":pack_item.get("sha256"),
                         "total_lines":pack_item.get("total_lines"),"outline":outline(excerpts),
                         "evidence":pack_item.get("evidence",[])})
    payload={"schema":1,"gateway_version":VERSION,"orchestrator_version":VERSION,
             "source_type":"multi_file_evidence_pack","created_at":now(),"cache_hit":False,
             "source_count":len(sources),"sources":source_identity,"sections":sections,
             "summary":"Multi-source pack with per-file bounded excerpts. Outlines are structural, not semantic summaries.",
             "tokenizer_requested":args.tokenizer}
    payload=fit_budget(payload,args.token_budget,args.tokenizer)
    cache_put(args.cache_dir,key,payload)
    emit(payload,args.output)

def session_metadata(db_path,session_id):
    db=Path(db_path).resolve()
    if not db.is_file(): raise FileNotFoundError(str(db))
    uri=db.as_uri()+"?mode=ro"
    con=sqlite3.connect(uri,uri=True,timeout=10); con.row_factory=sqlite3.Row
    try:
        con.execute("PRAGMA query_only=ON")
        columns={r["name"] for r in con.execute('PRAGMA table_info("session_v2")')}
        required={"id","directory","title","model","agent","time_updated"}
        if not required.issubset(columns): raise RuntimeError("Unsupported OpenCode session_v2 schema")
        row=con.execute("SELECT * FROM session_v2 WHERE id=?",(session_id,)).fetchone()
        if not row: raise KeyError("Session not found: "+session_id)
        msg_columns={r["name"] for r in con.execute('PRAGMA table_info("session_message")')}
        if not {"id","session_id","type","seq","data"}.issubset(msg_columns):
            raise RuntimeError("Unsupported OpenCode session_message schema")
        messages=con.execute("SELECT id,seq,data FROM session_message WHERE session_id=? AND type='compaction' ORDER BY seq",(session_id,)).fetchall()
        compact=[]
        for m in messages:
            try: data=json.loads(m["data"] or "{}")
            except (ValueError,TypeError): data={}
            model=data.get("model") or {}
            summary=data.get("summary")
            compact.append({"message_id":m["id"],"seq":m["seq"],"status":data.get("status"),
                            "reason":data.get("reason"),"model":model,"summary":redact(summary or ""),
                            "summary_readable":bool(summary and isinstance(summary,str))})
        model_value=row["model"]
        try: model=json.loads(model_value) if isinstance(model_value,str) else model_value
        except ValueError: model={"raw":model_value}
        count=con.execute("SELECT count(*) FROM session_message WHERE session_id=?",(session_id,)).fetchone()[0]
        max_seq=con.execute("SELECT coalesce(max(seq),0) FROM session_message WHERE session_id=?",(session_id,)).fetchone()[0]
        # Tool outputs are represented as concise text parts in assistant message data.
        tool_counts={}
        tool_calls=[]
        for message in con.execute("SELECT seq,data FROM session_message WHERE session_id=? AND type='assistant' ORDER BY seq DESC LIMIT 500",(session_id,)):
            try: message_data=json.loads(message["data"] or "{}")
            except (ValueError,TypeError): continue
            parts=message_data.get("content",[])
            if not isinstance(parts,list): continue
            for part in parts:
                if not isinstance(part,dict) or part.get("type")!="tool": continue
                state=part.get("state") or {}
                name=part.get("name") or "unknown"
                status=state.get("status") or "unknown"
                key=name+"/"+status
                tool_counts[key]=tool_counts.get(key,0)+1
                content=state.get("content") or []
                excerpts=[]
                for item in content:
                    if isinstance(item,dict) and isinstance(item.get("text"),str):
                        excerpts.append(redact(item["text"][:400]))
                tool_calls.append({"seq":message["seq"],"name":name,"executed":bool(part.get("executed")),
                                   "status":status,"input_keys":sorted((state.get("input") or {}).keys()),
                                   "output_excerpt":"\\n".join(excerpts)[:500]})
                if len(tool_calls)>=12: break
            if len(tool_calls)>=12: break
        tool_calls.reverse()
        shell_events=[]
        for shell in con.execute("SELECT seq,data FROM session_message WHERE session_id=? AND type='shell' ORDER BY seq DESC LIMIT 6",(session_id,)):
            try: shell_data=json.loads(shell["data"] or "{}")
            except (ValueError,TypeError): continue
            output=shell_data.get("output") or {}
            raw=str(output.get("output","")) if isinstance(output,dict) else str(output)
            lines=[line.strip() for line in raw.splitlines() if line.strip()]
            signal=[line for line in lines if re.search(r"(?i)\\b(error|failed|warning|pass|success|created|updated|committed|exit code|blocked|denied)\\b",line)]
            excerpts=(signal or lines[:3])[:4]
            shell_events.append({"seq":shell["seq"],"command":redact(shell_data.get("command",""))[:160],
                                 "status":shell_data.get("status"),"exit":shell_data.get("exit"),
                                 "output_size":output.get("size") if isinstance(output,dict) else len(raw),
                                 "output_truncated":output.get("truncated") if isinstance(output,dict) else None,
                                 "output_summary":"\\n".join(redact(x[:200]) for x in excerpts)})
        shell_events.reverse()
        return {"database":str(db),"session_id":session_id,"directory":row["directory"],"title":row["title"],
                "model":model,"agent":row["agent"],"time_updated":row["time_updated"],
                "message_count":count,"max_sequence":max_seq,"compactions":compact,
                "tool_activity_counts":tool_counts,"tool_calls":tool_calls,"shell_events":shell_events}
    finally:
        con.close()

def recovery_prompt():
    return (
      "Recover the compacted context retained in this OpenCode session. Use your own conversation history and any "
      "compaction summaries available to you; do not rely on external filesystem inspection. Return a concise, "
      "structured report with: current objective; latest user-authorized scope and prohibitions; binding decisions; "
      "completed work with exact evidence only where visible; current state and blockers; next safe action; and "
      "historical facts that may be stale or superseded. Distinguish directly visible context from inference. "
      "Prioritize concise, high-signal context useful for continuing the task. Do not execute tools or modify anything."
    )

def extract_model_text(log_path):
    chunks=[]
    for line in Path(log_path).read_text(encoding="utf-8",errors="replace").splitlines():
        try:
            event=json.loads(line)
        except ValueError:
            continue
        if not isinstance(event,dict):
            continue
        kind=event.get("type")
        part=event.get("part") or {}
        if kind=="text" and isinstance(part,dict) and isinstance(part.get("text"),str):
            chunks.append(part["text"])
        elif kind in ("message","assistant") and isinstance(event.get("text"),str):
            chunks.append(event["text"])
        elif kind=="text" and isinstance(event.get("text"),str):
            chunks.append(event["text"])
    return "\\n".join(chunks).strip()

def run_same_model(args,metadata,cache_root,output_path):
    model=metadata.get("model") or {}
    model_id=model.get("id") if isinstance(model,dict) else None
    provider=model.get("providerID") if isinstance(model,dict) else None
    agent=metadata.get("agent") or "build"
    if not model_id or not provider:
        raise RuntimeError("Cannot safely recover same-model context: provider/model identity is incomplete")
    model_spec=f"{provider}/{model_id}"
    fingerprint={"session_id":metadata["session_id"],"max_sequence":metadata["max_sequence"],
                 "message_count":metadata["message_count"],"time_updated":metadata["time_updated"],
                 "model":model_spec,"agent":agent,"prompt_version":PROMPT_VERSION}
    key=digest_text(json_stable(fingerprint))
    cached=cache_get(cache_root,key)
    if cached is not None:
        cached["model_recovery_cache_hit"]=True
        emit(fit_budget(cached,args.token_budget,args.tokenizer))
        return
    prompt=recovery_prompt()
    command=[args.opencode,"run","--session",metadata["session_id"],"--fork","--model",model_spec,
             "--agent",agent,"--format","json",prompt]
    output_path=Path(output_path).resolve()
    output_path.parent.mkdir(parents=True,exist_ok=True)
    started=now()
    # Synchronous and intentionally without an arbitrary timeout; combined output streams to disk.
    with output_path.open("w",encoding="utf-8",newline="\n") as log:
        log.write(json.dumps({"event":"started","at":started,"model":model_spec,
                              "parent_session":metadata["session_id"],"fork":True},ensure_ascii=False)+"\n")
        log.flush()
        completed=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,text=True,check=False)
        log.write("\n"+json.dumps({"event":"finished","at":now(),"exit_code":completed.returncode})+"\n")
    response_text=redact(extract_model_text(output_path))
    result_path=output_path.with_suffix(".recovery.json")
    result={"schema":1,"orchestrator_version":VERSION,"source_type":"same_model_session_recovery",
            "parent_session_id":metadata["session_id"],"model":model_spec,"agent":agent,
            "fork_requested":True,"command_exit_code":completed.returncode,"log_path":str(output_path),
            "response_path":str(result_path),"response_text":response_text,
            "response_extracted":bool(response_text),"started_at":started,"finished_at":now(),
            "prompt_version":PROMPT_VERSION,"cache_fingerprint":fingerprint,
            "summary":"Same-model fork response extracted from OpenCode JSON events. Review against current source evidence before relying on it."}
    result["status"]="recovered" if completed.returncode==0 and response_text else "incomplete"
    result_path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\\n",encoding="utf-8")
    if result["status"]=="recovered":
        cache_put(cache_root,key,result)
    console_result=fit_budget(result,args.token_budget,args.tokenizer)
    console_result.pop("response_text",None)
    console_result["response_text_preview"]=response_text[:1200]
    emit(console_result)

def session_command(args):
    metadata=session_metadata(args.db,args.session_id)
    payload={"schema":1,"orchestrator_version":VERSION,"source_type":"opencode_session_context",
             "captured_at":now(),"metadata":metadata,
             "summary":"OpenCode session metadata and stored compaction summaries. Stored summaries are preferred when readable; opaque content is not decrypted."}
    if args.recover_model:
        run_same_model(args,metadata,args.cache_dir,args.recovery_log)
    else:
        emit(fit_budget(payload,args.token_budget,args.tokenizer),args.output)

def build_parser():
    p=argparse.ArgumentParser(description="Adaptive context orchestration for AI clients and OpenCode sessions.")
    sub=p.add_subparsers(dest="command",required=True)
    pack=sub.add_parser("pack",help="Build a bounded multi-file evidence pack.")
    pack.add_argument("--files",nargs="+",required=True); pack.add_argument("--gateway",default=str(Path(__file__).with_name("ai_context.py")))
    pack.add_argument("--cache-dir",default="runs/context-cache"); pack.add_argument("--head",type=int,default=20)
    pack.add_argument("--tail",type=int,default=20); pack.add_argument("--pattern")
    pack.add_argument("--token-budget",type=int,default=6000); pack.add_argument("--tokenizer",default="heuristic")
    pack.add_argument("--output"); pack.set_defaults(func=pack_command)
    sess=sub.add_parser("session",help="Read OpenCode compaction summaries and optionally ask the same model via a fork.")
    sess.add_argument("--db",required=True); sess.add_argument("--session-id",required=True)
    sess.add_argument("--token-budget",type=int,default=5000); sess.add_argument("--tokenizer",default="heuristic")
    sess.add_argument("--output"); sess.add_argument("--recover-model",action="store_true")
    sess.add_argument("--opencode",default="opencode"); sess.add_argument("--recovery-log",default="runs/session-recovery/same-model-recovery.jsonl")
    sess.add_argument("--cache-dir",default="runs/context-cache"); sess.set_defaults(func=session_command)
    return p

def main():
    parser=build_parser(); args=parser.parse_args()
    try:
        if args.command=="pack" and args.token_budget<500: raise ValueError("token-budget must be at least 500")
        if args.command=="session" and args.token_budget<500: raise ValueError("token-budget must be at least 500")
        return args.func(args) or 0
    except Exception as exc:
        print(json.dumps({"status":"error","error_type":type(exc).__name__,"error":str(exc)}),file=sys.stderr)
        return 2

if __name__=="__main__":
    sys.exit(main())
