import sqlite3, json, os
p = r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\runs-v0.2.4-profile\data\opencode\opencode.db"
c = sqlite3.connect("file:" + p.replace("\\", "/") + "?mode=ro", uri=True)
c.execute("PRAGMA query_only=ON")
for table in ("session_v2", "session_message", "session_part", "account", "credential"):
    schema = c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    if schema:
        cols = [r[1] for r in c.execute('PRAGMA table_info("' + table + '")')]
        print("TABLE", table, "COUNT", c.execute('SELECT COUNT(*) FROM "' + table + '"').fetchone()[0])
        print("COLUMNS", json.dumps(cols))
        print("SCHEMA", schema[0])
        if table == "session_v2":
            rows = c.execute('SELECT * FROM session_v2').fetchall()
            print("ROWS", json.dumps([dict(zip(cols, row)) for row in rows], default=str))
c.close()
