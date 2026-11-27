from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent / "aether-foundation"))

from aether_runtime.continuity_core import ContinuityStore
from aether_runtime.todo_helper import TodoHelper
from aether_runtime.task_tracking import TaskTracker
from aether_runtime.session_manager import SessionManager
from ocos_coordinator import EvidenceError, OpenCodeSessionCoordinator, ReconciliationRequired


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class CoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = ContinuityStore(str(self.root / "aether.db"))
        self.todos = TodoHelper(self.store)
        self.tasks = TaskTracker(self.store, self.todos)
        self.sessions = SessionManager(self.store, self.tasks)
        self.coordinator = OpenCodeSessionCoordinator(
            self.store, todos=self.todos, tasks=self.tasks, sessions=self.sessions
        )
        todo = self.todos.create(
            "Synthetic coordinator test",
            operator_id="test-operator",
            authorization_required=False,
            authorization_scope="test-only",
        )
        self.context = self.coordinator.ensure_task_session(
            todo["todo_id"], operator_id="test-operator"
        )
        self.task_id = self.context["task"]["task_id"]
        self.session_id = self.context["session"]["session_id"]
        self.evidence_root = self.root / "evidence"
        self.evidence_root.mkdir()
        self.run_dir = self.evidence_root / "run-001"
        self.run_dir.mkdir()
        self.isolation_root = self.root / "isolated-profile"
        (self.isolation_root / "data" / "opencode").mkdir(parents=True)
        self.database = self.isolation_root / "data" / "opencode" / "opencode.db"
        self.database.write_bytes(b"synthetic isolated database")
        self.native_id = "ses_synthetic001"
        self.model = "console-openrouter/openrouter/free"
        self.working_directory = "C:/synthetic-project"
        stdout = (
            json.dumps({"type":"step_start","sessionID":self.native_id}) + "\n"
            + json.dumps({"type":"text","sessionID":self.native_id,"part":{"sessionID":self.native_id,"text":"TEST_OK"}}) + "\n"
            + json.dumps({"type":"step_finish","sessionID":self.native_id}) + "\n"
        ).encode("utf-8")
        stderr = b""
        (self.run_dir / "stdout.jsonl").write_bytes(stdout)
        (self.run_dir / "stderr.log").write_bytes(stderr)
        self.run_id = "synthetic-run-001"
        metadata = {
            "RunnerVersion":"0.2.4",
            "RunId":self.run_id,
            "State":"Completed",
            "ExitCode":0,
            "SessionIdentityStatus":"CAPTURED",
            "SessionMode":"NewSession",
            "NativeSessionId":self.native_id,
            "Model":self.model,
            "Agent":"ocos-readonly-audit",
            "WorkingDirectory":self.working_directory,
            "PromptStored":False,
            "IsolationRoot":str(self.isolation_root),
            "DatabasePath":str(self.database),
            "IsolationAssessment":{"Verified":True,"DatabasePathMatches":True,"ObservedDatabasePath":str(self.database),"IsolationRoot":str(self.isolation_root)},
            "StdOutPath":str(self.run_dir / "stdout.jsonl"),
            "StdErrPath":str(self.run_dir / "stderr.log"),
            "StdOutSha256":digest(stdout),
            "StdErrSha256":digest(stderr),
        }
        (self.run_dir / "run-metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
        link = {
            "Schema":"opencode-run-session-link-v024",
            "RunId":self.run_id,
            "NativeSessionId":self.native_id,
            "SessionMode":"NewSession",
            "DatabasePath":str(self.database),
            "IsolationRoot":str(self.isolation_root),
            "Model":self.model,
            "Agent":"ocos-readonly-audit",
            "WorkingDirectory":self.working_directory,
        }
        (self.run_dir / "session-link.json").write_text(json.dumps(link), encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def ingest(self):
        return self.coordinator.ingest_completed_run(
            self.task_id,
            self.session_id,
            self.run_dir,
            evidence_root=self.evidence_root,
            agent_id="ocos-test-agent",
            operator_id="test-operator",
        )

    def test_ingest_and_idempotent_reconciliation(self):
        first = self.ingest()
        self.assertEqual(first["disposition"], "RUN_RECONCILED")
        self.assertEqual(first["provider"], "console-openrouter")
        self.assertEqual(first["model"], self.model)
        self.assertEqual(first["task_status"], "awaiting_verification")
        count_after_first = self.store.verify_chain()["event_count"]
        second = self.ingest()
        self.assertEqual(second["attempt_id"], first["attempt_id"])
        self.assertEqual(self.store.verify_chain()["event_count"], count_after_first)
        task = self.tasks.get_task(self.task_id)
        self.assertEqual(len(task["attempts"]), 1)
        self.assertEqual(task["attempts"][0]["finish"]["status"], "succeeded")
        session = self.sessions.get_session(self.session_id)
        self.assertEqual(len(session["native_sessions"]), 1)
        self.assertEqual(session["native_sessions"][0]["native_session_id"], self.native_id)

    def test_verification_is_separate_from_todo_completion(self):
        result = self.ingest()
        task = self.coordinator.verify_attempt(
            self.task_id,
            result["attempt_id"],
            verifier_id="independent-test-verifier",
            verdict="passed",
            evidence_refs=[result["evidence"]["metadata"], result["evidence"]["stdout"]],
            note="Synthetic evidence hashes and session identity independently checked.",
        )
        self.assertEqual(task["status"], "verified")
        self.assertEqual(task["todo_status"], "ready")

    def test_continuation_requires_native_probe_and_exact_binding(self):
        self.ingest()
        probe = {
            "native_session_id":self.native_id,
            "provider":"console-openrouter",
            "cli":"opencode-cli",
            "model":self.model,
            "working_directory":self.working_directory,
            "database_path":str(self.database),
            "available":True,
            "checked_at":"2026-11-03T00:00:00Z",
        }
        candidate = self.coordinator.assess_continuation(
            self.session_id,
            native_session_id=self.native_id,
            provider="console-openrouter",
            cli="opencode-cli",
            model=self.model,
            working_directory=self.working_directory,
            native_probe=probe,
        )
        self.assertEqual(candidate["disposition"], "CONTINUATION_CANDIDATE_REQUIRES_OPERATOR_APPROVAL")
        self.assertFalse(candidate["execution_authorized"])
        self.assertFalse(candidate["execution_performed"])
        probe["database_path"] = str(self.root / "wrong.db")
        blocked = self.coordinator.assess_continuation(
            self.session_id,
            native_session_id=self.native_id,
            provider="console-openrouter",
            cli="opencode-cli",
            model=self.model,
            working_directory=self.working_directory,
            native_probe=probe,
        )
        self.assertEqual(blocked["disposition"], "BLOCKED_NATIVE_PROBE_MISMATCH")

    def test_stdout_hash_mismatch_fails_closed(self):
        (self.run_dir / "stdout.jsonl").write_text('{"sessionID":"ses_synthetic001"}\n', encoding="utf-8")
        with self.assertRaises(EvidenceError):
            self.coordinator.validate_run_evidence(self.run_dir, evidence_root=self.evidence_root)

    def test_multiple_session_ids_fail_closed(self):
        stdout = (self.run_dir / "stdout.jsonl").read_bytes()
        extra = json.dumps({"sessionID":"ses_other"}).encode()
        combined = stdout + extra + b"\n"
        (self.run_dir / "stdout.jsonl").write_bytes(combined)
        metadata_path = self.run_dir / "run-metadata.json"
        metadata = json.loads(metadata_path.read_text())
        metadata["StdOutSha256"] = digest(combined)
        metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
        with self.assertRaises(EvidenceError):
            self.coordinator.validate_run_evidence(self.run_dir, evidence_root=self.evidence_root)

    def test_run_directory_escape_fails_closed(self):
        outside = self.root / "outside"
        outside.mkdir()
        with self.assertRaises(EvidenceError):
            self.coordinator.validate_run_evidence(outside, evidence_root=self.evidence_root)

    def test_existing_session_run_requires_and_uses_matching_attachment(self):
        todo = self.todos.create(
            "Existing native session test",
            operator_id="test-operator",
            authorization_required=False,
            authorization_scope="test-only",
        )
        context = self.coordinator.ensure_task_session(
            todo["todo_id"], operator_id="test-operator"
        )
        task_id = context["task"]["task_id"]
        session_id = context["session"]["session_id"]
        self.sessions.attach_native_session(
            session_id,
            provider="console-openrouter",
            cli="opencode-cli",
            native_session_id=self.native_id,
            owner="opencode",
            operator_id="test-operator",
        )
        metadata_path = self.run_dir / "run-metadata.json"
        metadata = json.loads(metadata_path.read_text())
        metadata["RunId"] = "synthetic-existing-run"
        metadata["SessionMode"] = "ExistingSession"
        metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
        link_path = self.run_dir / "session-link.json"
        link = json.loads(link_path.read_text())
        link["RunId"] = "synthetic-existing-run"
        link["SessionMode"] = "ExistingSession"
        link_path.write_text(json.dumps(link), encoding="utf-8")
        result = self.coordinator.ingest_completed_run(
            task_id,
            session_id,
            self.run_dir,
            evidence_root=self.evidence_root,
            agent_id="ocos-test-agent",
            operator_id="test-operator",
        )
        self.assertEqual(result["disposition"], "RUN_RECONCILED")
        self.assertEqual(result["native_session_id"], self.native_id)
        self.assertEqual(self.tasks.get_task(task_id)["status"], "awaiting_verification")
        self.assertEqual(len(self.sessions.get_session(session_id)["native_sessions"]), 1)

    def test_new_run_cannot_reuse_an_attached_native_id(self):
        self.ingest()
        metadata_path = self.run_dir / "run-metadata.json"
        metadata = json.loads(metadata_path.read_text())
        metadata["RunId"] = "synthetic-run-002"
        metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
        link_path = self.run_dir / "session-link.json"
        link = json.loads(link_path.read_text())
        link["RunId"] = "synthetic-run-002"
        link_path.write_text(json.dumps(link), encoding="utf-8")
        with self.assertRaises(ReconciliationRequired):
            self.ingest()


if __name__ == "__main__":
    unittest.main(verbosity=2)
