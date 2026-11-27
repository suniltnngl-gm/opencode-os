import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
GATEWAY=ROOT/"ai_context.py"

class ContextGatewayTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.cache=self.root/"cache"
        self.state=self.root/"state"

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self,*args):
        return subprocess.run([sys.executable,str(GATEWAY),*map(str,args)],
                              capture_output=True,text=True)

    def json_result(self,result):
        self.assertEqual(result.returncode,0,result.stderr)
        return json.loads(result.stdout)

    def test_large_file_bounded_and_cached(self):
        source=self.root/"large.log"
        source.write_text("".join(f"line {i}\n" for i in range(2000)),encoding="utf-8")
        args=("file","--path",source,"--cache-dir",self.cache,"--head","3","--tail","4","--token-budget","1200")
        first=self.json_result(self.run_cli(*args))
        second=self.json_result(self.run_cli(*args))
        self.assertEqual(first["total_lines"],2000)
        self.assertLessEqual(first["estimated_tokens"],1200)
        self.assertFalse(first["cache_hit"])
        self.assertTrue(second["cache_hit"])
        self.assertEqual(first["sha256"],second["sha256"])

    def test_file_cache_invalidates_on_content_change(self):
        source=self.root/"change.txt"
        source.write_text("version one\n",encoding="utf-8")
        args=("file","--path",source,"--cache-dir",self.cache)
        first=self.json_result(self.run_cli(*args))
        source.write_text("version two\n",encoding="utf-8")
        second=self.json_result(self.run_cli(*args))
        self.assertNotEqual(first["sha256"],second["sha256"])
        self.assertFalse(second["cache_hit"])

    def test_secret_redaction(self):
        source=self.root/"secret.txt"
        source.write_text("api_key=abcdef123456789\nAuthorization: Bearer abc.def.ghi\n",encoding="utf-8")
        result=self.json_result(self.run_cli("file","--path",source,"--cache-dir",self.cache))
        rendered=json.dumps(result)
        self.assertNotIn("abcdef123456789",rendered)
        self.assertNotIn("abc.def.ghi",rendered)
        self.assertIn("[REDACTED]",rendered)

    def test_incremental_log_cursor_and_append(self):
        source=self.root/"service.log"
        source.write_text("startup ok\nERROR first failure\n",encoding="utf-8")
        args=("log","--path",source,"--state-dir",self.state)
        first=self.json_result(self.run_cli(*args))
        self.assertEqual(first["matched_lines"],1)
        second=self.json_result(self.run_cli(*args))
        self.assertEqual(second["lines_scanned"],0)
        with source.open("a",encoding="utf-8") as stream: stream.write("INFO recovered\nERROR second failure\n")
        third=self.json_result(self.run_cli(*args))
        self.assertEqual(third["matched_lines"],1)
        self.assertIn("second failure",third["evidence"][0]["text"])

    def test_log_rotation_same_size_is_detected(self):
        source=self.root/"rotate.log"
        source.write_text("ERROR before rotation\n",encoding="utf-8")
        args=("log","--path",source,"--state-dir",self.state)
        self.json_result(self.run_cli(*args))
        source.write_text("ERROR after rotation\n",encoding="utf-8")
        result=self.json_result(self.run_cli(*args))
        self.assertTrue(result["rotation_detected"])

    def test_utf8_partial_record_is_not_lost(self):
        source=self.root/"utf8.log"
        source.write_bytes(b"INFO caf\xc3")
        args=("log","--path",source,"--state-dir",self.state)
        first=self.json_result(self.run_cli(*args))
        self.assertEqual(first["cursor_after"],0)
        with source.open("ab") as stream: stream.write(b"\xa9\nERROR next\n")
        second=self.json_result(self.run_cli(*args))
        self.assertEqual(second["matched_lines"],1)
        self.assertIn("next",second["evidence"][0]["text"])

    def test_sqlite_schema_and_select_are_read_only(self):
        db=self.root/"test.db"
        con=sqlite3.connect(db)
        con.execute("CREATE TABLE sample(id INTEGER, value TEXT)")
        con.executemany("INSERT INTO sample VALUES (?,?)",[(1,"one"),(2,"two")])
        con.commit(); con.close()
        result=self.json_result(self.run_cli("sqlite","--path",db,"--cache-dir",self.cache,
                                             "--query","SELECT id,value FROM sample ORDER BY id","--limit","1"))
        self.assertEqual(result["query_row_count"],1)
        self.assertEqual(result["query_rows"][0]["value"],"one")
        con=sqlite3.connect(db)
        self.assertEqual(con.execute("SELECT count(*) FROM sample").fetchone()[0],2)
        con.close()

    def test_sqlite_rejects_mutation(self):
        db=self.root/"blocked.db"
        con=sqlite3.connect(db); con.execute("CREATE TABLE t(v INTEGER)"); con.commit(); con.close()
        result=self.run_cli("sqlite","--path",db,"--query","DELETE FROM t")
        self.assertNotEqual(result.returncode,0)
        self.assertIn("Only one read-only SELECT",result.stderr)

    def test_session_checkpoint_save_resume(self):
        args=("session-save","--session-id","session-a","--workspace","workspace-a",
              "--task","inspect logs","--summary","Reviewed recent service failures",
              "--state-dir",self.state,"--evidence","log:service.log:20-30",
              "--decision","read-only","--open-item","confirm restart")
        saved=self.json_result(self.run_cli(*args))
        self.assertEqual(saved["status"],"saved")
        resumed=self.json_result(self.run_cli("session-resume","--session-id","session-a",
                                               "--state-dir",self.state))
        self.assertEqual(resumed["status"],"resumed")
        self.assertEqual(resumed["decisions"],["read-only"])
        self.assertEqual(resumed["open_items"],["confirm restart"])


    def test_cache_eviction_is_bounded(self):
        source=self.root/"cache-bound.txt"
        source.write_text("bounded cache test\n",encoding="utf-8")
        cache=self.root/"bounded-cache"
        cache.mkdir()
        for index in range(128):
            (cache/(f"old-{index}.json")).write_text("{}",encoding="utf-8")
        result=self.json_result(self.run_cli("file","--path",source,"--cache-dir",cache))
        entries=list(cache.glob("*.json"))
        self.assertLessEqual(len(entries),128)
        payloads=[]
        for item in entries:
            envelope=json.loads(item.read_text(encoding="utf-8"))
            if "payload" in envelope:
                payloads.append(envelope["payload"])
        self.assertTrue(any(item.get("sha256")==result["sha256"] for item in payloads))

    def test_sqlite_output_respects_context_budget(self):
        db=self.root/"many.db"
        con=sqlite3.connect(db)
        con.execute("CREATE TABLE sample(id INTEGER, value TEXT)")
        con.executemany("INSERT INTO sample VALUES (?,?)",[(i,"long-value-"*12) for i in range(100)])
        con.commit(); con.close()
        result=self.json_result(self.run_cli("sqlite","--path",db,"--cache-dir",self.cache,
            "--query","SELECT id,value FROM sample ORDER BY id","--limit","100","--token-budget","300"))
        self.assertLessEqual(result["estimated_tokens"],300)
        self.assertTrue(result.get("budget_truncated"))


    def test_multiline_private_key_is_redacted(self):
        source=self.root/"private-key.txt"
        source.write_text(
            "before\n-----BEGIN PRIVATE KEY-----\nVERY_SECRET_PRIVATE_KEY_MATERIAL\n-----END PRIVATE KEY-----\nafter\n",
            encoding="utf-8")
        result=self.json_result(self.run_cli("file","--path",source,"--cache-dir",self.cache,"--head","10","--tail","0"))
        rendered=json.dumps(result)
        self.assertNotIn("VERY_SECRET_PRIVATE_KEY_MATERIAL",rendered)
        self.assertIn("[REDACTED PRIVATE KEY]",rendered)
        self.assertEqual(result["sensitive_values_redaction"],"best_effort_pattern_based")

    def test_checkpoint_secret_is_redacted(self):
        result=self.json_result(self.run_cli("session-save","--session-id","secret-session",
            "--workspace","workspace","--task","test","--summary","api_key=checkpoint-secret-value",
            "--state-dir",self.state))
        resumed=self.json_result(self.run_cli("session-resume","--session-id","secret-session","--state-dir",self.state))
        self.assertNotIn("checkpoint-secret-value",json.dumps(resumed))

if __name__=="__main__":
    unittest.main(verbosity=2)
