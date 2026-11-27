import hashlib, json, sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless")
DEST = ROOT / "backups" / "pre-OCOS-HEADLESS-004-20261103"
SOURCES = {
    "aether.db": ROOT / ".aether" / "state" / "aether.db",
    "opencode-isolated.db": ROOT / "runs-v0.2.4-profile" / "data" / "opencode" / "opencode.db",
}

def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

if not DEST.is_dir():
    raise SystemExit("BACKUP_DESTINATION_NOT_PRECREATED")
records = []
for name, source_path in SOURCES.items():
    target_path = DEST / name
    if not source_path.is_file():
        raise SystemExit("SOURCE_DB_MISSING:" + str(source_path))
    if target_path.exists():
        raise SystemExit("BACKUP_TARGET_ALREADY_EXISTS:" + str(target_path))
    source = sqlite3.connect("file:" + source_path.as_posix() + "?mode=ro", uri=True)
    target = sqlite3.connect(target_path)
    try:
        source.execute("PRAGMA query_only=ON")
        source.backup(target)
        target.commit()
    finally:
        target.close()
        source.close()
    check = sqlite3.connect("file:" + target_path.as_posix() + "?mode=ro", uri=True)
    check.execute("PRAGMA query_only=ON")
    integrity = check.execute("PRAGMA integrity_check").fetchone()[0]
    tables = {r[0] for r in check.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    event_count = check.execute("SELECT COUNT(*) FROM events").fetchone()[0] if "events" in tables else None
    session_count = check.execute("SELECT COUNT(*) FROM session_v2").fetchone()[0] if "session_v2" in tables else None
    check.close()
    records.append({
        "name": name,
        "source": str(source_path),
        "backup": str(target_path),
        "bytes": target_path.stat().st_size,
        "sha256": sha(target_path),
        "sqlite_integrity": integrity,
        "event_count": event_count,
        "session_row_count": session_count,
        "source_open_mode": "read-only",
        "backup_method": "SQLite online backup API"
    })
manifest = {
    "schema": "ocos-headless-004-prestate-backup-1",
    "created_at_utc": datetime.now(timezone.utc).isoformat(),
    "backup_root": str(DEST),
    "records": records,
    "source_mutation": False
}
(DEST / "backup-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
if any(x["sqlite_integrity"] != "ok" for x in records):
    raise SystemExit("BACKUP_INTEGRITY_FAILURE")
print(json.dumps(manifest, indent=2))
