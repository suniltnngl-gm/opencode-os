import importlib.util,json,tempfile,unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
ENGINE=ROOT/"memory_engine.py"
spec=importlib.util.spec_from_file_location("memory_engine",ENGINE)
mem=importlib.util.module_from_spec(spec)
spec.loader.exec_module(mem)

class MemoryEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
    def tearDown(self):
        self.tmp.cleanup()

    def test_provider_config_accepts_codex_default_model(self):
        cfg=self.root/"providers.json"
        cfg.write_text(json.dumps({"providers":[{"cli":"codex","command":"codex","model":None,
          "label":"Codex sidecar","sandbox":"read-only","enabled":True}]}),encoding="utf-8")
        loaded=mem.load_provider_config(cfg)
        self.assertEqual(loaded[0]["cli"],"codex")
        self.assertIsNone(loaded[0]["model"])
        self.assertEqual(loaded[0]["sandbox"],"read-only")

    def test_provider_config_accepts_registered_cli_adapters(self):
        cfg=self.root/"providers.json"
        cfg.write_text(json.dumps({"providers":[
          {"cli":"agy","command":"agy","model":"claude-sonnet-4-6","mode":"plan","sandbox":True,"enabled":True},
          {"cli":"cline","command":"cline","mode":"plan","auto_approve":False,"enabled":True},
          {"cli":"copilot","command":"copilot","enabled":True}]}),encoding="utf-8")
        loaded=mem.load_provider_config(cfg)
        self.assertEqual([x["cli"] for x in loaded],["agy","cline","copilot"])
        self.assertTrue(loaded[0]["sandbox"])
        self.assertFalse(loaded[1]["auto_approve"])

    def test_provider_chain_original_then_unique_fallbacks(self):
        chain=mem.provider_chain([
            {"model":"p2/m2","agent":"build","label":"backup","enabled":True},
            {"model":"p3/m3","agent":"plan","label":"third","enabled":True}],
            "p1/m1","build")
        self.assertEqual([x["role"] for x in chain],["original","fallback","fallback"])
        self.assertEqual([x["model"] for x in chain],["p1/m1","p2/m2","p3/m3"])

    def test_provider_chain_deduplicates_original(self):
        chain=mem.provider_chain([{"model":"p1/m1","agent":"build"}],"p1/m1","build")
        self.assertEqual(len(chain),1)

    def test_provider_chain_keeps_cli_sidecars_independent(self):
        chain=mem.provider_chain([{"cli":"codex","model":None,"label":"Codex CLI","sandbox":"read-only"}],
                                 "openai/model-x","build")
        self.assertEqual([item["cli"] for item in chain],["opencode","codex"])
        self.assertEqual(chain[1]["role"],"fallback")

    def test_execution_policy_changes_provider_cache_key(self):
        evidence=[{"id":"synthetic:e1","type":"tool_output_excerpt","authority":"observed_tool_output_excerpt","content":"test"}]
        provider={"cli":"agy","model":"claude-sonnet-4-6","label":"Agy","role":"fallback",
                  "mode":"plan","sandbox":True,"effort":"medium"}
        from unittest.mock import patch
        with patch.object(mem,"run_provider",return_value={"text":"{}","cli":"agy","model":"claude-sonnet-4-6"}):
            _,first=mem.invoke_provider("opencode","synthetic-session",provider,evidence,self.root/"cache",10)
            provider["effort"]="high"
            _,second=mem.invoke_provider("opencode","synthetic-session",provider,evidence,self.root/"cache",10)
        self.assertNotEqual(first["cache_key"],second["cache_key"])

    def test_canonical_translation_and_provenance(self):
        raw=json.dumps({"schema":"wrong","objective":["Continue task"],
          "scope_and_constraints":["Read only"],"confidence":"medium","evidence_refs":["tool:8"]})
        result=mem.parse_canonical(raw,"fallback_interpretation","backup","p2/m2",["compaction:c1"])
        self.assertEqual(result["schema"],mem.SCHEMA_VERSION)
        self.assertEqual(result["interpretation_mode"],"fallback_interpretation")
        self.assertEqual(set(result["evidence_refs"]),{"tool:8","compaction:c1"})
        self.assertEqual(result["provider"],"backup")

    def test_invalid_provider_response_is_low_confidence(self):
        result=mem.parse_canonical("not json","fallback_interpretation","backup","p2/m2",["x"])
        self.assertEqual(result["confidence"],"low")
        self.assertIn("unstructured_response",result)

    def test_cache_integrity_and_roundtrip(self):
        cache=self.root/"cache"
        payload={"objective":["one"],"confidence":"high"}
        key="a"*64
        mem.cache_write(cache,key,payload)
        self.assertEqual(mem.cache_read(cache,key),payload)
        path=cache/(key+".json")
        envelope=json.loads(path.read_text(encoding="utf-8"))
        envelope["payload"]["objective"]=["tampered"]
        path.write_text(json.dumps(envelope),encoding="utf-8")
        self.assertIsNone(mem.cache_read(cache,key))

    def test_memory_persistence_is_idempotent(self):
        record={"record_id":"abc123","schema":mem.SCHEMA_VERSION,"canonical_memory":{"objective":["x"]}}
        path,created=mem.persist_record(self.root/"memory",record)
        self.assertTrue(created)
        path2,created2=mem.persist_record(self.root/"memory",record)
        self.assertFalse(created2)
        self.assertEqual(path,path2)

    def test_retrieval_ranks_relevant_records(self):
        folder=self.root/"records"
        folder.mkdir()
        for rid,objective,confidence in [("a","relocation ACL backup policy","high"),("b","weather forecast","medium")]:
            record={"record_id":rid,"created_at":"2026-11-02","provider_role":"fallback",
                    "canonical_memory":{"objective":[objective],"confidence":confidence},
                    "evidence_manifest":[{"id":"e1"}]}
            (folder/(rid+".json")).write_text(json.dumps(record),encoding="utf-8")
        results=mem.retrieve("relocation backup",folder)
        self.assertEqual(results[0]["record_id"],"a")

    def test_feedback_append_only(self):
        path=self.root/"feedback.jsonl"
        mem.append_feedback(path,"abc","useful","verified","matches report")
        rows=[json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["rating"],"useful")

    def test_review_reports_feedback_without_mutating_memory(self):
        feedback=self.root/"feedback.jsonl"
        mem.append_feedback(feedback,"r1","stale","superseded","old context")
        mem.append_feedback(feedback,"r2","useful","verified","current")
        before=feedback.read_bytes()
        args=type("Args",(),{"feedback_file":str(feedback)})()
        from contextlib import redirect_stdout
        import io
        stream=io.StringIO()
        with redirect_stdout(stream): mem.review_command(args)
        report=json.loads(stream.getvalue())
        self.assertEqual(report["feedback_count"],2)
        self.assertEqual(report["rating_counts"]["stale"],1)
        self.assertEqual(feedback.read_bytes(),before)
        self.assertIn("No automatic",report["policy"])

    def test_evidence_builder_preserves_authority_labels(self):
        evidence=mem.build_evidence({"compactions":[{"message_id":"m1","seq":4,"summary":"old summary","model":{"id":"x"}}],
          "tool_calls":[{"seq":5,"name":"read","status":"completed","executed":True,"output_excerpt":"file read"}],
          "shell_events":[{"seq":6,"command":"test","exit":0,"status":"exited","output_summary":"PASS"}]})
        self.assertEqual(len(evidence),3)
        by_type={item["type"]:item["authority"] for item in evidence}
        self.assertEqual(by_type["model_authored_compaction_summary"],"historical_model_summary")
        self.assertEqual(by_type["tool_output_excerpt"],"observed_tool_output_excerpt")
        self.assertEqual(by_type["shell_event_summary"],"observed_shell_event_summary")
        self.assertEqual([item["sequence"] for item in evidence],[6,5,4])

if __name__=="__main__":
    unittest.main(verbosity=2)
