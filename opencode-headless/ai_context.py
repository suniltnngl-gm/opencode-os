#!/usr/bin/env python3
"""AI Context Gateway: bounded, cached, provenance-preserving inspection for large files/logs/SQLite."""
from __future__ import annotations
import argparse, collections, hashlib, json, os, re, sqlite3, sys, time
from datetime import datetime, timezone
from pathlib import Path

VERSION = "0.1.0"
SECRET_PATTERNS = [
    re.compile(r"(?i)\b(api[_-]?key|access[_-]?token|client[_-]?secret|password|passwd|secret)\b(\s*[:=]\s*)([^\s,;]+)"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?i)\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"(?i)\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"(?s)-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----"),
]
ERROR_PATTERN = re.compile(r"(?i)\b(error|exception|fatal|failed|traceback|denied|timeout|panic)\b")

def utc_now():
    return datetime.now(timezone.utc).isoformat()

def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def stable_json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))

def cache_path(cache_dir, key):
    folder = Path(cache_dir)
    folder.mkdir(parents=True, exist_ok=True)
    return folder / (key + ".json")

def cache_get(cache_dir, key):
    path = cache_path(cache_dir, key)
    if not path.exists(): return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if value.get("cache_key") == key and value.get("gateway_version") == VERSION:
            os.utime(path, None)
            return value.get("payload")
    except (OSError, ValueError):
        return None
    return None

def cache_put(cache_dir, key, payload):
    folder = Path(cache_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (key + ".json")
    envelope = {"gateway_version": VERSION, "cache_key": key, "cached_at": utc_now(), "payload": payload}
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(envelope, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)
    # Bound cache growth; oldest cache entries are evicted first.
    entries=sorted(folder.glob("*.json"), key=lambda item: item.stat().st_mtime_ns)
    total=sum(item.stat().st_size for item in entries)
    while entries and (len(entries) > 128 or total > 128*1024*1024):
        victim=entries.pop(0)
        try:
            size=victim.stat().st_size
            victim.unlink()
            total-=size
        except OSError:
            pass

def redact(text):
    result = text
    for pattern in SECRET_PATTERNS:
        if pattern.pattern.startswith("(?i)\\b(api"):
            result = pattern.sub(lambda m: m.group(1) + m.group(2) + "[REDACTED]", result)
        else:
            result = pattern.sub("[REDACTED]", result)
    return result

class StreamingRedactor:
    """Redact multi-line private-key blocks while processing streamed text."""
    def __init__(self):
        self.in_private_key = False
    def clean(self, line):
        if self.in_private_key:
            if "-----END " in line and "PRIVATE KEY-----" in line:
                self.in_private_key = False
            return "[REDACTED PRIVATE KEY]"
        if "-----BEGIN " in line and "PRIVATE KEY-----" in line:
            self.in_private_key = not ("-----END " in line and "PRIVATE KEY-----" in line)
            return "[REDACTED PRIVATE KEY]"
        return redact(line)

def estimate_tokens(text):
    # Conservative heuristic, not a model tokenizer. The output identifies this estimate.
    return (len(text) + 2) // 3

def bounded_payload(payload, budget):
    payload = json.loads(json.dumps(payload, ensure_ascii=False))
    payload["estimated_tokens"] = 0
    payload["token_estimator"] = "ceil(serialized_characters/3); heuristic, not tokenizer-exact"
    def size():
        return estimate_tokens(stable_json(payload))
    truncated = False
    for collection in ("evidence", "query_rows", "schema_objects", "decisions", "open_items"):
        items = payload.get(collection)
        while isinstance(items, list) and items and size() > budget:
            items.pop()
            truncated = True
    summary = str(payload.get("summary", ""))
    while size() > budget and summary:
        summary = summary[:max(0, len(summary) - max(32, len(summary)//4))]
        payload["summary"] = summary
        truncated = True
    if truncated:
        payload["budget_truncated"] = True
    payload["estimated_tokens"] = size()
    while size() > budget and payload.get("summary"):
        payload["summary"] = payload["summary"][:-32]
        payload["estimated_tokens"] = size()
        truncated = True
    if truncated:
        payload["budget_truncated"] = True
    return payload

def emit(payload, output=None):
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if output:
        target = Path(output)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + "\n", encoding="utf-8")
    print(text)

def inspect_file(args):
    path = Path(args.path).resolve()
    if not path.is_file(): raise FileNotFoundError(str(path))
    stat = path.stat()
    digest = sha256_file(path)
    options = {"head":args.head, "tail":args.tail, "pattern":args.pattern, "max_matches":args.max_matches}
    key = hashlib.sha256(stable_json({"version":VERSION,"sha256":digest,"options":options}).encode()).hexdigest()
    cached = cache_get(args.cache_dir, key)
    if cached is not None:
        cached["cache_hit"] = True
        emit(bounded_payload(cached, args.token_budget), args.output)
        return
    head, tail, matches = [], collections.deque(maxlen=args.tail), []
    line_redactor=StreamingRedactor()
    total_lines = 0
    regex = re.compile(args.pattern, re.IGNORECASE) if args.pattern else None
    with path.open("rb") as stream:
        for raw in stream:
            total_lines += 1
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            line = line_redactor.clean(line)
            if total_lines <= args.head: head.append(line)
            tail.append(line)
            if regex and regex.search(line) and len(matches) < args.max_matches:
                matches.append({"line":total_lines,"text":redact(line[:args.max_excerpt_chars])})
    evidence = []
    for index, line in enumerate(head, 1):
        evidence.append({"kind":"head","line":index,"text":redact(line[:args.max_excerpt_chars])})
    tail_start = max(1, total_lines - len(tail) + 1)
    for index, line in enumerate(tail, tail_start):
        if index > args.head:
            evidence.append({"kind":"tail","line":index,"text":redact(line[:args.max_excerpt_chars])})
    evidence.extend({"kind":"match", **item} for item in matches)
    payload = {
        "schema":1,"gateway_version":VERSION,"source_type":"file","source":str(path),
        "size_bytes":stat.st_size,"modified_utc":datetime.fromtimestamp(stat.st_mtime,timezone.utc).isoformat(),
        "sha256":digest,"total_lines":total_lines,"cache_hit":False,
        "summary":f"Inspected {total_lines} lines using streaming reads; only bounded head/tail/matching excerpts are included.",
        "options":options,"evidence":evidence,"sensitive_values_redaction":"best_effort_pattern_based","redaction_warning":"Pattern redaction is not a DLP guarantee; review evidence before sharing."
    }
    cache_put(args.cache_dir,key,payload)
    emit(bounded_payload(payload,args.token_budget),args.output)

def inspect_log(args):
    path = Path(args.path).resolve()
    if not path.is_file(): raise FileNotFoundError(str(path))
    stat = path.stat()
    state_root = Path(args.state_dir)
    state_root.mkdir(parents=True,exist_ok=True)
    state_id = hashlib.sha256(str(path).lower().encode()).hexdigest()
    state_path = state_root / (state_id + ".cursor.json")
    state = {}
    if state_path.exists():
        try: state=json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError,ValueError): state={}
    old_offset=int(state.get("offset",0))
    identity=f"{stat.st_dev}:{stat.st_ino}"
    previous_prefix_length=int(state.get("prefix_length", min(256, int(state.get("file_size", stat.st_size)))))
    with path.open("rb") as prefix_stream:
        previous_prefix_hash=hashlib.sha256(prefix_stream.read(previous_prefix_length)).hexdigest()
    rotated=(state.get("identity") not in (None,identity) or stat.st_size < old_offset or
             (state.get("prefix_sha256") not in (None,previous_prefix_hash)))
    with path.open("rb") as prefix_stream:
        prefix_hash=hashlib.sha256(prefix_stream.read(min(256,stat.st_size))).hexdigest()
    prefix_length=min(256,stat.st_size)
    start=0 if rotated else old_offset
    gap=False
    if stat.st_size-start > args.max_scan_bytes:
        start=max(start,stat.st_size-args.max_scan_bytes)
        gap=True
    with path.open("rb") as stream:
        stream.seek(start)
        data=stream.read(args.max_scan_bytes)
    end=start+len(data)
    # Use byte offsets for record boundaries; never re-encode decoded text to set a cursor.
    last_lf=data.rfind(b"\n")
    last_cr=data.rfind(b"\r")
    last_boundary=max(last_lf,last_cr)
    if data and last_boundary >= 0:
        complete=data[:last_boundary+1]
        lines=complete.decode("utf-8",errors="replace").splitlines()
        end=start+len(complete)
    elif data:
        lines=[]
        end=start
    else:
        lines=[]
    selected=[]
    line_redactor=StreamingRedactor()
    for index,line in enumerate(lines,1):
        line=line_redactor.clean(line)
        if ERROR_PATTERN.search(line) or (args.pattern and re.search(args.pattern,line,re.IGNORECASE)):
            if len(selected)<args.max_matches:
                selected.append({"relative_line":index,"text":redact(line[:args.max_excerpt_chars])})
    next_state={"path":str(path),"identity":identity,"prefix_sha256":prefix_hash,
                "prefix_length":prefix_length,"offset":end,"file_size":stat.st_size,"updated_at":utc_now()}
    temp=state_path.with_suffix(".tmp")
    temp.write_text(json.dumps(next_state,indent=2),encoding="utf-8")
    os.replace(temp,state_path)
    payload={
        "schema":1,"gateway_version":VERSION,"source_type":"log_incremental","source":str(path),
        "bytes_scanned":max(0,end-start),"cursor_before":old_offset,"cursor_after":end,
        "rotation_detected":rotated,"scan_gap":gap,"lines_scanned":len(lines),
        "matched_lines":len(selected),"cache_hit":False,"state_file":str(state_path),
        "summary":f"Scanned only newly appended log bytes; returned {len(selected)} bounded error/selected records.",
        "evidence":selected,"sensitive_values_redaction":"best_effort_pattern_based","redaction_warning":"Pattern redaction is not a DLP guarantee; review evidence before sharing."
    }
    emit(bounded_payload(payload,args.token_budget),args.output)

def db_fingerprint(path):
    stat=path.stat()
    wal=Path(str(path)+"-wal")
    wal_stat=wal.stat() if wal.exists() else None
    return {"size":stat.st_size,"mtime_ns":stat.st_mtime_ns,
            "wal_size":wal_stat.st_size if wal_stat else 0,
            "wal_mtime_ns":wal_stat.st_mtime_ns if wal_stat else 0}

def inspect_sqlite(args):
    path=Path(args.path).resolve()
    if not path.is_file(): raise FileNotFoundError(str(path))
    fingerprint=db_fingerprint(path)
    query_hash=hashlib.sha256((args.query or "").encode()).hexdigest()
    key=hashlib.sha256(stable_json({"version":VERSION,"path":str(path),"fingerprint":fingerprint,
                                    "query_hash":query_hash,"limit":args.limit}).encode()).hexdigest()
    cached=cache_get(args.cache_dir,key)
    if cached is not None:
        cached["cache_hit"]=True
        emit(bounded_payload(cached,args.token_budget),args.output)
        return
    uri=path.as_uri()+"?mode=ro"
    con=sqlite3.connect(uri,uri=True,timeout=10)
    con.row_factory=sqlite3.Row
    try:
        con.execute("PRAGMA query_only=ON")
        con.execute("PRAGMA busy_timeout=10000")
        con.set_progress_handler(lambda: 1, 2_000_000)
        schema_version=con.execute("PRAGMA schema_version").fetchone()[0]
        page_count=con.execute("PRAGMA page_count").fetchone()[0]
        page_size=con.execute("PRAGMA page_size").fetchone()[0]
        objects=con.execute("SELECT type,name,tbl_name,sql FROM sqlite_master WHERE type IN ('table','view','index','trigger') ORDER BY type,name").fetchall()
        schema=[{"type":r["type"],"name":r["name"],"table":r["tbl_name"],"sql":redact((r["sql"] or "")[:args.max_excerpt_chars])} for r in objects[:args.max_objects]]
        rows=[]
        if args.query:
            sql=args.query.strip().rstrip(";")
            if not re.match(r"(?is)^select\b",sql) or ";" in sql:
                raise ValueError("Only one read-only SELECT statement is accepted; PRAGMA, WITH, DML and multiple statements are rejected.")
            result=con.execute(f"SELECT * FROM ({sql}) AS context_query LIMIT ?",(args.limit,))
            names=[x[0] for x in result.description]
            for row in result.fetchmany(args.limit):
                rows.append({name:redact(str(value)[:args.max_excerpt_chars]) if value is not None else None
                             for name,value in zip(names,row)})
        payload={
            "schema":1,"gateway_version":VERSION,"source_type":"sqlite","source":str(path),
            "fingerprint":fingerprint,"schema_version":schema_version,
            "database_pages":page_count,"page_size":page_size,
            "approx_database_bytes":page_count*page_size,"schema_objects":schema,
            "query_supplied":bool(args.query),"query_rows":rows,"query_row_count":len(rows),
            "query_limit":args.limit,"cache_hit":False,
            "summary":f"Inspected SQLite schema read-only; returned {len(schema)} schema objects and {len(rows)} bounded query rows.",
            "sensitive_values_redaction":"best_effort_pattern_based","redaction_warning":"Pattern redaction is not a DLP guarantee; review evidence before sharing."
        }
        cache_put(args.cache_dir,key,payload)
        emit(bounded_payload(payload,args.token_budget),args.output)
    finally:
        con.close()

def session_save(args):
    root=Path(args.state_dir); root.mkdir(parents=True,exist_ok=True)
    key=hashlib.sha256(args.session_id.encode()).hexdigest()
    target=root/(key+".checkpoint.json")
    payload={"schema":1,"session_id":args.session_id,"workspace":redact(args.workspace),
             "task":redact(args.task),"summary":redact(args.summary),
             "evidence":[redact(x) for x in (args.evidence or [])],
             "decisions":[redact(x) for x in (args.decision or [])],
             "open_items":[redact(x) for x in (args.open_item or [])],
             "updated_at":utc_now()}
    temp=target.with_suffix(".tmp")
    temp.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding="utf-8")
    os.replace(temp,target)
    emit({"status":"saved","checkpoint":str(target),"session_id":args.session_id,
          "evidence_count":len(payload["evidence"]),"decision_count":len(payload["decisions"]),
          "open_item_count":len(payload["open_items"])},args.output)

def session_resume(args):
    key=hashlib.sha256(args.session_id.encode()).hexdigest()
    target=Path(args.state_dir)/(key+".checkpoint.json")
    if not target.is_file(): raise FileNotFoundError(f"No checkpoint for session {args.session_id}")
    payload=json.loads(target.read_text(encoding="utf-8"))
    payload["status"]="resumed"
    emit(bounded_payload(payload,args.token_budget),args.output)

def build_parser():
    p=argparse.ArgumentParser(description="Bounded AI context inspection and continuity tools.")
    sub=p.add_subparsers(dest="command",required=True)
    f=sub.add_parser("file",help="Stream-inspect a large text file with content-hash caching.")
    f.add_argument("--path",required=True); f.add_argument("--cache-dir",default="runs/context-cache")
    f.add_argument("--head",type=int,default=30); f.add_argument("--tail",type=int,default=30)
    f.add_argument("--pattern"); f.add_argument("--max-matches",type=int,default=20)
    f.add_argument("--max-excerpt-chars",type=int,default=1200); f.add_argument("--token-budget",type=int,default=3000)
    f.add_argument("--output"); f.set_defaults(func=inspect_file)
    l=sub.add_parser("log",help="Inspect only new log bytes since the previous cursor.")
    l.add_argument("--path",required=True); l.add_argument("--state-dir",default="runs/context-state")
    l.add_argument("--pattern"); l.add_argument("--max-scan-bytes",type=int,default=8*1024*1024)
    l.add_argument("--max-matches",type=int,default=100); l.add_argument("--max-excerpt-chars",type=int,default=1200)
    l.add_argument("--token-budget",type=int,default=3000); l.add_argument("--output"); l.set_defaults(func=inspect_log)
    s=sub.add_parser("sqlite",help="Inspect SQLite schema or execute a bounded SELECT, read-only.")
    s.add_argument("--path",required=True); s.add_argument("--cache-dir",default="runs/context-cache")
    s.add_argument("--query"); s.add_argument("--limit",type=int,default=50)
    s.add_argument("--max-objects",type=int,default=100); s.add_argument("--max-excerpt-chars",type=int,default=1200)
    s.add_argument("--token-budget",type=int,default=3000); s.add_argument("--output"); s.set_defaults(func=inspect_sqlite)
    ss=sub.add_parser("session-save",help="Save an AI-agnostic continuity checkpoint.")
    ss.add_argument("--session-id",required=True); ss.add_argument("--workspace",required=True)
    ss.add_argument("--task",required=True); ss.add_argument("--summary",required=True)
    ss.add_argument("--state-dir",default="runs/sessions"); ss.add_argument("--evidence",action="append")
    ss.add_argument("--decision",action="append"); ss.add_argument("--open-item",action="append"); ss.add_argument("--output")
    ss.set_defaults(func=session_save)
    sr=sub.add_parser("session-resume",help="Load a bounded continuity checkpoint.")
    sr.add_argument("--session-id",required=True); sr.add_argument("--state-dir",default="runs/sessions")
    sr.add_argument("--token-budget",type=int,default=2000); sr.add_argument("--output"); sr.set_defaults(func=session_resume)
    return p

def main():
    parser=build_parser()
    args=parser.parse_args()
    try:
        if args.command in ("file","log","sqlite") and args.token_budget<100:
            raise ValueError("token-budget must be at least 100")
        if args.command=="sqlite" and args.limit<1: raise ValueError("limit must be positive")
        return args.func(args) or 0
    except Exception as exc:
        print(json.dumps({"status":"error","error_type":type(exc).__name__,"error":str(exc)}),file=sys.stderr)
        return 2

if __name__=="__main__":
    sys.exit(main())
