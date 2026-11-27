import importlib.util,json,os,sqlite3,subprocess,sys,tempfile,unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
ORCH=ROOT/"context_orchestrator.py"
GATEWAY=ROOT/"ai_context.py"

class OrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.cache=self.root/"cache"
    def tearDown(self):
        self.tmp.cleanup()
    def run_cli(self,*args):
        return subprocess.run([sys.executable,str(ORCH),*map(str,args)],capture_output=True,text=True)
    def result(self,run):
        self.assertEqual(run.returncode,0,run.stderr)
        return json.loads(run.stdout)

    def test_multi_file_pack_bounded(self):
        a=self.root/"a.md"; b=self.root/"b.md"
        a.write_text("# Alpha\nObjective: first task\nDecision: keep baseline\n"+("detail alpha\n"*200),encoding="utf-8")
        b.write_text("# Beta\nStatus: blocked\nNext: inspect evidence\n"+("detail beta\n"*200),encoding="utf-8")
        run=self.run_cli("pack","--files",a,b,"--cache-dir",self.cache,"--token-budget","1800")
        payload=self.result(run)
        self.assertEqual(payload["source_count"],2)
        self.assertLessEqual(payload["estimated_tokens"],1800)
        self.assertEqual(len(payload["sections"]),2)
        self.assertTrue(all(x["sha256"] for x in payload["sections"]))

    def test_multi_file_pack_cache_hit(self):
        a=self.root/"a.txt"; a.write_text("one\ntwo\n",encoding="utf-8")
        args=("pack","--files",a,"--cache-dir",self.cache,"--token-budget","1500")
        first=self.result(self.run_cli(*args))
        second=self.result(self.run_cli(*args))
        self.assertFalse(first["cache_hit"])
        self.assertTrue(second["cache_hit"])

    def test_pack_cache_uses_content_hash_even_if_mtime_restored(self):
        source=self.root/"stable.txt"
        source.write_text("# First\\nObjective: alpha\\n",encoding="utf-8")
        args=("pack","--files",source,"--cache-dir",self.cache,"--token-budget","1500")
        first=self.result(self.run_cli(*args))
        original_stat=source.stat()
        source.write_text("# Other\\nObjective: bravo\\n",encoding="utf-8")
        os.utime(source,ns=(original_stat.st_atime_ns,original_stat.st_mtime_ns))
        second=self.result(self.run_cli(*args))
        self.assertFalse(second["cache_hit"])
        self.assertNotEqual(first["sources"][0]["sha256"],second["sources"][0]["sha256"])

    def test_structural_outline_is_present(self):
        source=self.root/"outline.md"
        source.write_text("# Heading\\nObjective: retain provenance\\nStatus: blocked\\n",encoding="utf-8")
        payload=self.result(self.run_cli("pack","--files",source,"--cache-dir",self.cache,"--token-budget","1500"))
        outline=payload["sections"][0]["outline"]
        self.assertTrue(any("Objective" in item["text"] for item in outline))

    def test_session_compaction_metadata_and_summary(self):
        db=self.root/"opencode.db"
        con=sqlite3.connect(db)
        con.execute("CREATE TABLE session_v2(id TEXT,directory TEXT,title TEXT,model TEXT,agent TEXT,time_updated INTEGER)")
        con.execute("CREATE TABLE session_message(id TEXT,session_id TEXT,type TEXT,seq INTEGER,data TEXT)")
        model=json.dumps({"id":"model-x","providerID":"provider-x"})
        con.execute("INSERT INTO session_v2 VALUES(?,?,?,?,?,?)",("s1","/workspace","test",model,"build",100))
        con.execute("INSERT INTO session_message VALUES(?,?,?,?,?)",("m1","s1","compaction",4,json.dumps({"status":"completed","reason":"auto","model":{"id":"model-x"},"summary":"## Objective\nKeep the task read-only."})))
        tool_data={"content":[{"type":"tool","id":"call-1","name":"read","executed":True,
            "state":{"status":"completed","input":{"path":"report.md"},
                     "content":[{"type":"text","text":"Read file report.md, lines 1-20\\nStatus: ready"}]}}]}
        con.execute("INSERT INTO session_message VALUES(?,?,?,?,?)",("m2","s1","assistant",5,json.dumps(tool_data)))
        shell_data={"command":"python build.py","status":"exited","exit":0,
                    "output":{"output":"Build completed successfully\\n","size":26,"truncated":False}}
        con.execute("INSERT INTO session_message VALUES(?,?,?,?,?)",("m3","s1","shell",6,json.dumps(shell_data)))
        con.commit(); con.close()
        payload=self.result(self.run_cli("session","--db",db,"--session-id","s1","--token-budget","2000"))
        self.assertEqual(payload["metadata"]["compactions"][0]["status"],"completed")
        self.assertIn("read-only",payload["metadata"]["compactions"][0]["summary"])
        self.assertEqual(payload["metadata"]["model"]["providerID"],"provider-x")
        self.assertEqual(payload["metadata"]["tool_calls"][0]["name"],"read")
        self.assertIn("lines 1-20",payload["metadata"]["tool_calls"][0]["output_excerpt"])
        self.assertEqual(payload["metadata"]["shell_events"][0]["exit"],0)
        self.assertIn("successfully",payload["metadata"]["shell_events"][0]["output_summary"])

    def test_session_missing_fails_closed(self):
        db=self.root/"empty.db"
        con=sqlite3.connect(db)
        con.execute("CREATE TABLE session_v2(id TEXT,directory TEXT,title TEXT,model TEXT,agent TEXT,time_updated INTEGER)")
        con.execute("CREATE TABLE session_message(id TEXT,session_id TEXT,type TEXT,seq INTEGER,data TEXT)")
        con.commit(); con.close()
        run=self.run_cli("session","--db",db,"--session-id","missing")
        self.assertNotEqual(run.returncode,0)


    def test_model_event_text_extraction(self):
        spec=importlib.util.spec_from_file_location("context_orchestrator",ORCH)
        module=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        log=self.root/"model-events.jsonl"
        log.write_text(
            json.dumps({"type":"step_start"})+"\n"+
            json.dumps({"type":"text","part":{"type":"text","text":"Recovered context summary"}})+"\n",
            encoding="utf-8")
        self.assertEqual(module.extract_model_text(log),"Recovered context summary")

    def test_nested_compaction_summaries_fit_budget(self):
        spec=importlib.util.spec_from_file_location("context_orchestrator",ORCH)
        module=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        payload={"metadata":{"compactions":[
            {"seq":1,"summary":"old "*2000},
            {"seq":2,"summary":"latest "*1000}]},
            "summary":"session metadata"}
        result=module.fit_budget(payload,1000,"heuristic")
        self.assertTrue(result["budget_satisfied"])
        self.assertEqual(result["metadata"]["compactions"][-1]["seq"],2)

if __name__=="__main__":
    unittest.main(verbosity=2)
