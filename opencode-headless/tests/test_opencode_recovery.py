import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "opencode_recovery.py"
CWD = r"C:\fixture\workspace"
START = "2026-11-02T08:00:00+00:00"
FINISH = "2026-11-02T08:10:00+00:00"
PROMPT = "fixture prompt"
PROMPT_HASH = hashlib.sha256(PROMPT.encode("utf-8")).hexdigest()
START_MS = int(datetime.fromisoformat(START).timestamp() * 1000)
END_MS = int(datetime.fromisoformat(FINISH).timestamp() * 1000)

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = self.root / "opencode.db"
        self.snapshot = self.root / "snapshot.json"
        self.output = self.root / "response.md"
        self.debug_log = self.root / "opencode.log"
        con = sqlite3.connect(self.db)
        con.executescript("""
        CREATE TABLE session_v2 (
          id TEXT PRIMARY KEY, directory TEXT, title TEXT, time_created INTEGER,
          time_updated INTEGER, time_idle INTEGER, idle_outcome TEXT, model TEXT,
          tokens_input INTEGER, tokens_output INTEGER
        );
        CREATE TABLE session_message (
          id TEXT, session_id TEXT, type TEXT, seq INTEGER, time_created INTEGER, data TEXT
        );
        """)
        con.commit()
        con.close()
        self.add_session("ses-existing", START_MS-600000, START_MS-600000, None, "running")
        self.write_cli_log(PROMPT)
        self.take_snapshot()

    def tearDown(self):
        self.temp.cleanup()

    def connect(self):
        return sqlite3.connect(self.db)

    def add_session(self, sid, created, updated, idle, outcome):
        con = self.connect()
        con.execute("INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (sid, CWD, "fixture", created, updated, idle, outcome, "fixture/model", 1, 1))
        con.commit()
        con.close()

    def update_session(self, sid, updated, idle, outcome):
        con = self.connect()
        con.execute("UPDATE session_v2 SET time_updated=?,time_idle=?,idle_outcome=? WHERE id=?",
                    (updated, idle, outcome, sid))
        con.commit()
        con.close()

    def add_final(self, sid, text="Recovered fixture response"):
        payload = {"finish":"stop","content":[{"type":"text","text":text}]}
        con = self.connect()
        con.execute("INSERT INTO session_message VALUES (?,?,?,?,?,?)",
                    ("msg-final", sid, "assistant", 99, END_MS-1000, json.dumps(payload)))
        con.commit()
        con.close()

    def write_cli_log(self, prompt):
        argv = json.dumps(["run", "-c", prompt], separators=(",", ":"))
        args_field = json.dumps(argv)
        self.debug_log.write_text(
            f'timestamp=2026-11-02T08:00:05.000Z level=INFO run=fixture123 message="cli starting" args={args_field}\n',
            encoding="utf-8"
        )

    def take_snapshot(self):
        result = subprocess.run([sys.executable, str(HELPER), "snapshot", "--db", str(self.db),
                                 "--cwd", CWD], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.snapshot.write_text(result.stdout, encoding="utf-8")

    def recover(self):
        return subprocess.run([sys.executable, str(HELPER), "recover", "--db", str(self.db),
            "--cwd", CWD, "--snapshot", str(self.snapshot), "--started", START,
            "--finished", FINISH, "--output", str(self.output), "--debug-log", str(self.debug_log),
            "--prompt-sha256", PROMPT_HASH], capture_output=True, text=True)

    def test_recover_changed_existing_continuation_session(self):
        self.update_session("ses-existing", END_MS, END_MS, "succeeded")
        self.add_final("ses-existing", "Exact response\nSecond line")
        result = self.recover()
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["status"], "recovered")
        self.assertEqual(data["cli_evidence"]["run_id"], "fixture123")
        self.assertEqual(data["response_lines"], 2)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "Exact response\nSecond line")
        self.assertTrue(data["database_read_only"])

    def test_new_session_recovery(self):
        self.add_session("ses-new", START_MS+1000, END_MS, END_MS, "succeeded")
        self.add_final("ses-new")
        result = self.recover()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["session_id"], "ses-new")

    def test_ambiguous_changed_sessions_fail_closed(self):
        self.update_session("ses-existing", END_MS, END_MS, "succeeded")
        self.add_session("ses-second", START_MS+1000, END_MS, END_MS, "succeeded")
        self.add_final("ses-existing")
        result = self.recover()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["status"], "ambiguous")
        self.assertFalse(self.output.exists())

    def test_incomplete_session_not_recovered(self):
        self.update_session("ses-existing", END_MS, None, "running")
        result = self.recover()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["status"], "incomplete")

    def test_no_changed_session(self):
        result = self.recover()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["status"], "not_found")

    def test_no_final_assistant_text(self):
        self.update_session("ses-existing", END_MS, END_MS, "succeeded")
        result = self.recover()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["status"], "no_final_response")

    def test_wrong_prompt_evidence_fails_closed(self):
        self.write_cli_log("a different prompt")
        self.update_session("ses-existing", END_MS, END_MS, "succeeded")
        self.add_final("ses-existing")
        result = self.recover()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["status"], "cli_evidence_missing")
        self.assertFalse(self.output.exists())

if __name__ == "__main__":
    unittest.main(verbosity=2)
