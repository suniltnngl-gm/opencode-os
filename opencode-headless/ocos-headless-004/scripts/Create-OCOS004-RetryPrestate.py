import hashlib, json, sqlite3, subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless")
DEST = ROOT / "backups" / "pre-OCOS-HEADLESS-004-retry-20261103"
PROJECT = Path(r"C:\Users\Public\projects\opencode-os")
SOURCES = {
    "aether.db": ROOT / ".aether" / "state" / "aether.db",
    "opencode-isolated.db": ROOT / "runs-v0.2.4-profile" / "data" / "opencode" / "opencode.db",
}

def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()

if not DEST.is_dir():
    raise SystemExit("PRESTATE_DESTINATION_NOT_PRECREATED")
records=[]
for name,src in SOURCES.items():
    dst=DEST/name
    if not src.is_file() or dst.exists():
        raise SystemExit("SOURCE_MISSING_OR_TARGET_EXISTS:"+name)
    source=sqlite3.connect("file:"+src.as_posix()+"?mode=ro",uri=True)
    target=sqlite3.connect(dst)
    try:
        source.execute("PRAGMA query_only=ON")
        source.backup(target)
        target.commit()
    finally:
        target.close()
        source.close()
    check=sqlite3.connect("file:"+dst.as_posix()+"?mode=ro",uri=True)
    check.execute("PRAGMA query_only=ON")
    integrity=check.execute("PRAGMA integrity_check").fetchone()[0]
    tables={r[0] for r in check.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    events=check.execute("SELECT COUNT(*) FROM events").fetchone()[0] if "events" in tables else None
    sessions=check.execute("SELECT COUNT(*) FROM session_v2").fetchone()[0] if "session_v2" in tables else None
    check.close()
    if integrity!="ok": raise SystemExit("BACKUP_INTEGRITY_FAILED:"+name)
    records.append({"name":name,"source":str(src),"backup":str(dst),"bytes":dst.stat().st_size,
                    "sha256":sha(dst),"sqlite_integrity":integrity,"event_count":events,
                    "session_row_count":sessions,"source_open_mode":"read-only",
                    "backup_method":"SQLite online backup API"})
def git(args):
    p=subprocess.run(["git","-C",str(PROJECT),*args],capture_output=True,text=True,encoding="utf-8",errors="replace")
    if p.returncode: raise SystemExit("GIT_READ_FAILED:"+ " ".join(args)+":"+p.stderr)
    return p.stdout.strip()
git_state={
 "project":str(PROJECT),
 "head":git(["rev-parse","HEAD"]),
 "branch":git(["branch","--show-current"]),
 "upstream":git(["rev-parse","--abbrev-ref","--symbolic-full-name","@{u}"]),
 "status_porcelain_v2":git(["status","--porcelain=v2","--branch"]),
 "read_only":True
}
manifest={"schema":"ocos-headless-004-retry-prestate-1","created_at_utc":datetime.now(timezone.utc).isoformat(),
          "backup_root":str(DEST),"records":records,"project_git_state":git_state,"source_mutation":False}
(DEST/"backup-manifest.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
print(json.dumps(manifest,indent=2))
