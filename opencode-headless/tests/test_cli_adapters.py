import importlib.util,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("cli_adapters",ROOT/"cli_adapters.py")
adapters=importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapters)

class CliAdapterTests(unittest.TestCase):
    def test_codex_uses_read_only_json_and_stdin(self):
        def fake_run(command,**kwargs):
            self.assertEqual(command[1:4],["exec","--json","--sandbox"])
            self.assertEqual(command[4],"read-only")
            self.assertIn("--skip-git-repo-check",command)
            self.assertIn("--output-last-message",command)
            self.assertEqual(command[-1],"-")
            self.assertEqual(kwargs["input"],"canonical memory prompt")
            self.assertTrue(Path(kwargs["cwd"]).name.startswith("memory-codex-"))
            self.assertNotEqual(Path(kwargs["cwd"]).resolve(),ROOT.resolve())
            output=Path(command[command.index("--output-last-message")+1])
            output.write_text('{"schema":"canonical-memory-1","confidence":"medium"}',encoding="utf-8")
            return subprocess.CompletedProcess(command,0,stdout='{"type":"turn.started"}\n{"type":"turn.completed"}\n',stderr="")
        with patch.object(adapters.shutil,"which",return_value="C:/codex.exe"), \
             patch.object(adapters.subprocess,"run",side_effect=fake_run):
            result=adapters.run_provider({"cli":"codex","command":"codex","sandbox":"read-only"},
                                         "canonical memory prompt","session-1",30)
        self.assertEqual(result["cli"],"codex")
        self.assertEqual(result["model"],"codex-config-default")
        self.assertEqual(result["jsonl_event_count"],2)
        self.assertIn("canonical-memory-1",result["text"])

    def test_codex_model_and_profile_are_optional_overrides(self):
        captured={}
        def fake_run(command,**kwargs):
            captured["command"]=command
            Path(command[command.index("--output-last-message")+1]).write_text("{}",encoding="utf-8")
            return subprocess.CompletedProcess(command,0,stdout="",stderr="")
        with patch.object(adapters.shutil,"which",return_value="codex.exe"), \
             patch.object(adapters.subprocess,"run",side_effect=fake_run):
            adapters.run_provider({"cli":"codex","model":"gpt-example","profile":"work",
                                    "sandbox":"read-only"},"prompt","s",5)
        self.assertIn("gpt-example",captured["command"])
        self.assertEqual(captured["command"][captured["command"].index("--profile")+1],"work")

    def test_codex_rejects_invalid_sandbox(self):
        with patch.object(adapters.shutil,"which",return_value="codex.exe"):
            with self.assertRaises(adapters.AdapterError):
                adapters.run_provider({"cli":"codex","sandbox":"unrestricted"},"p","s",5)

    def test_agy_uses_plan_sandbox_and_isolated_working_directory(self):
        captured={}
        def fake_run(command,**kwargs):
            captured["command"]=command; captured["kwargs"]=kwargs
            return subprocess.CompletedProcess(command,0,stdout='{"schema":"canonical-memory-1"}',stderr="")
        with patch.object(adapters.shutil,"which",return_value="C:/agy.exe"), \
             patch.object(adapters.subprocess,"run",side_effect=fake_run):
            result=adapters.run_provider({"cli":"agy","command":"agy","model":"claude-sonnet-4-6",
                "mode":"plan","sandbox":True,"effort":"medium"},"prompt","s",30)
        self.assertIn("--mode",captured["command"]); self.assertIn("plan",captured["command"])
        self.assertIn("--sandbox",captured["command"]); self.assertIn("--print",captured["command"])
        self.assertIn("claude-sonnet-4-6",captured["command"])
        self.assertTrue(Path(captured["kwargs"]["cwd"]).name.startswith("memory-agy-"))
        self.assertEqual(result["cli"],"agy")

    def test_agy_rejects_non_plan_or_unsandboxed_execution(self):
        with patch.object(adapters.shutil,"which",return_value="agy.exe"):
            with self.assertRaisesRegex(adapters.AdapterError,"only --mode plan"):
                adapters.run_provider({"cli":"agy","mode":"auto","sandbox":True},"p","s",5)
            with self.assertRaisesRegex(adapters.AdapterError,"requires --sandbox"):
                adapters.run_provider({"cli":"agy","mode":"plan","sandbox":False},"p","s",5)

    def test_cline_disables_auto_approval_and_uses_plan_mode(self):
        captured={}
        def fake_run(command,**kwargs):
            captured["command"]=command; captured["kwargs"]=kwargs
            return subprocess.CompletedProcess(command,0,stdout='{"type":"say","text":"ok"}',stderr="")
        with patch.object(adapters.shutil,"which",return_value="C:/cline.exe"), \
             patch.object(adapters.subprocess,"run",side_effect=fake_run):
            result=adapters.run_provider({"cli":"cline","mode":"plan","auto_approve":False},"prompt","s",20)
        self.assertIn("--plan",captured["command"])
        self.assertEqual(captured["command"][captured["command"].index("--auto-approve")+1],"false")
        self.assertIn("--json",captured["command"])
        self.assertEqual(result["cli"],"cline")

    def test_cline_rejects_auto_approval(self):
        with patch.object(adapters.shutil,"which",return_value="cline.exe"):
            with self.assertRaisesRegex(adapters.AdapterError,"refuses automatic tool approval"):
                adapters.run_provider({"cli":"cline","auto_approve":True},"p","s",5)

    def test_copilot_fails_closed_without_automatic_tool_approval(self):
        with self.assertRaisesRegex(adapters.AdapterError,"allow-all-tools"):
            adapters.run_provider({"cli":"copilot","command":"copilot"},"p","s",5)

    def test_adapter_capability_registry(self):
        caps=adapters.adapter_capabilities()
        self.assertTrue(caps["agy"]["available"])
        self.assertTrue(caps["cline"]["available"])
        self.assertFalse(caps["copilot"]["available"])

    def test_missing_cli_fails_closed(self):
        with patch.object(adapters.shutil,"which",return_value=None):
            with self.assertRaisesRegex(adapters.AdapterError,"not found"):
                adapters.run_provider({"cli":"codex","command":"codex"},"p","s",5)

    def test_unknown_cli_fails_closed(self):
        with self.assertRaisesRegex(adapters.AdapterError,"Unsupported CLI"):
            adapters.run_provider({"cli":"unknown"},"p","s",5)

if __name__=="__main__":
    unittest.main(verbosity=2)
