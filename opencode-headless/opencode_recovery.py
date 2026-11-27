#!/usr/bin/env python3
"""Read-only OpenCode SQLite session recovery. Python standard library only."""
from __future__ import annotations
import argparse, hashlib, json, os, re, sqlite3, sys
from datetime import datetime, timezone
from pathlib import Path

def iso_ms(value):
    if value is None: return None
    return datetime.fromtimestamp(value / 1000, timezone.utc).isoformat()

def norm_path(value):
    return os.path.normcase(os.path.normpath(str(value or "").replace("/", os.sep)))

def connect_readonly(db_path):
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True, timeout=8)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA query_only=ON")
    con.execute("PRAGMA busy_timeout=8000")
    return con

def tables(con):
    return {r["name"] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}

def snapshot(args):
    con = connect_readonly(args.db)
    try:
        if "session_v2" not in tables(con):
            raise RuntimeError("Unsupported OpenCode database: session_v2 table missing")
        target = norm_path(args.cwd)
        rows = [r for r in con.execute("SELECT id, directory, time_updated FROM session_v2")
                if norm_path(r["directory"]) == target]
        result = {
            "schema": 1, "database": str(Path(args.db).resolve()),
            "working_directory": args.cwd, "captured_at": datetime.now(timezone.utc).isoformat(),
            "sessions": [{"id": r["id"], "time_updated": r["time_updated"]} for r in rows]
        }
        print(json.dumps(result, separators=(",", ":")))
    finally:
        con.close()

def find_cli_evidence(log_path, started, finished, prompt_sha256):
    path = Path(log_path)
    if not path.is_file(): return {"status":"missing"}
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 16 * 1024 * 1024))
        lines = stream.read().decode("utf-8", errors="replace").splitlines()
    matches = []
    for line in lines:
        if 'message="cli starting"' not in line: continue
        stamp = re.search(r"timestamp=([^\s]+)", line)
        args_match = re.search(r'args="((?:\\.|[^"])*)"', line)
        run_match = re.search(r"\brun=([A-Za-z0-9_-]+)", line)
        if not stamp or not args_match or not run_match: continue
        try:
            when = datetime.fromisoformat(stamp.group(1).replace("Z", "+00:00")).timestamp() * 1000
            encoded_args = json.loads('"' + args_match.group(1) + '"')
            argv = json.loads(encoded_args)
        except Exception:
            continue
        if not (started - 60000 <= when <= finished + 120000): continue
        if not isinstance(argv, list) or len(argv) < 3 or argv[0:2] != ["run", "-c"]: continue
        digest = hashlib.sha256(str(argv[2]).encode("utf-8")).hexdigest()
        if digest == prompt_sha256:
            matches.append({"run_id":run_match.group(1), "timestamp":stamp.group(1)})
    if len(matches) == 1: return {"status":"matched", **matches[0]}
    return {"status":"ambiguous" if matches else "missing", "match_count":len(matches)}

def extract_text(data):
    try: obj = json.loads(data)
    except Exception: return ""
    content = obj.get("content", [])
    if isinstance(content, str): return content
    if not isinstance(content, list): return ""
    chunks = []
    for part in content:
        if isinstance(part, dict) and part.get("type") == "text":
            value = part.get("text")
            if isinstance(value, str): chunks.append(value)
    return "\n".join(chunks)

def emit(status, **fields):
    print(json.dumps({"status": status, **fields}, separators=(",", ":")))
    return 0

def recover(args):
    start = datetime.fromisoformat(args.started.replace("Z", "+00:00")).timestamp() * 1000
    end = datetime.fromisoformat(args.finished.replace("Z", "+00:00")).timestamp() * 1000
    cli = find_cli_evidence(args.debug_log, start, end, args.prompt_sha256)
    if cli["status"] != "matched":
        return emit("cli_evidence_" + cli["status"], cli_evidence=cli,
                    reason="Could not uniquely match the exact run -c prompt in the OpenCode debug log.")
    cwd = norm_path(args.cwd)
    snapshot_obj = json.loads(Path(args.snapshot).read_text(encoding="utf-8-sig"))
    prior = {x["id"]: x.get("time_updated") for x in snapshot_obj.get("sessions", [])}
    con = connect_readonly(args.db)
    try:
        if "session_v2" not in tables(con) or "session_message" not in tables(con):
            raise RuntimeError("Unsupported OpenCode database schema")
        rows = con.execute(
            """SELECT id, directory, title, time_created, time_updated, time_idle,
                      idle_outcome, model, tokens_input, tokens_output
               FROM session_v2 WHERE time_updated >= ? AND time_updated <= ?
               ORDER BY time_updated DESC""",
            (start - 60000, end + args.clock_skew_ms)
        ).fetchall()
        changed = []
        for row in rows:
            if norm_path(row["directory"]) != cwd: continue
            old = prior.get(row["id"])
            if old is None or row["time_updated"] > old:
                changed.append(row)
        if len(changed) != 1:
            return emit("ambiguous" if changed else "not_found",
                        cli_evidence=cli, candidate_count=len(changed),
                        candidate_ids=[r["id"] for r in changed],
                        reason="Expected exactly one session changed during this run window.")
        session = changed[0]
        if session["idle_outcome"] != "succeeded" or session["time_idle"] is None:
            return emit("incomplete", cli_evidence=cli, session_id=session["id"],
                        idle_outcome=session["idle_outcome"],
                        reason="OpenCode session has not reached a successful idle outcome.")
        messages = con.execute(
            "SELECT id, seq, type, time_created, data FROM session_message WHERE session_id=? ORDER BY seq DESC",
            (session["id"],)
        ).fetchall()
        final_message = None
        response = ""
        for message in messages:
            if message["type"] != "assistant": continue
            try: data = json.loads(message["data"])
            except Exception: continue
            if data.get("finish") != "stop": continue
            candidate_text = extract_text(message["data"])
            if candidate_text.strip():
                final_message, response = message, candidate_text
                break
        if final_message is None:
            return emit("no_final_response", cli_evidence=cli, session_id=session["id"],
                        reason="No assistant message with finish=stop and extractable text.")
        raw = response.encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(raw)
        return emit(
            "recovered", cli_evidence=cli, session_id=session["id"], session_title=session["title"],
            session_created=iso_ms(session["time_created"]), session_updated=iso_ms(session["time_updated"]),
            session_idle=iso_ms(session["time_idle"]), idle_outcome=session["idle_outcome"],
            message_id=final_message["id"], message_seq=final_message["seq"],
            message_time=iso_ms(final_message["time_created"]), finish="stop",
            response_path=str(output.resolve()), response_bytes=len(raw),
            response_characters=len(response), response_lines=len(response.splitlines()),
            response_sha256=digest, database_read_only=True
        )
    finally:
        con.close()

def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("snapshot")
    s.add_argument("--db", required=True); s.add_argument("--cwd", required=True)
    s.set_defaults(func=snapshot)
    r = sub.add_parser("recover")
    r.add_argument("--db", required=True); r.add_argument("--cwd", required=True)
    r.add_argument("--snapshot", required=True); r.add_argument("--started", required=True)
    r.add_argument("--finished", required=True); r.add_argument("--output", required=True)
    r.add_argument("--debug-log", required=True); r.add_argument("--prompt-sha256", required=True)
    r.add_argument("--clock-skew-ms", type=int, default=120000)
    r.set_defaults(func=recover)
    args = parser.parse_args()
    try: return args.func(args) or 0
    except Exception as exc:
        print(json.dumps({"status":"error","error_type":type(exc).__name__,"error":str(exc)}), file=sys.stderr)
        return 10

if __name__ == "__main__":
    sys.exit(main())
