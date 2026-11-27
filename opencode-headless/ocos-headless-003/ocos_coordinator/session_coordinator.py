"""Reusable OpenCode-to-AETHER session and evidence coordinator.

This module records completed OpenCode runs in existing AETHER services.
It never launches OpenCode, sends prompts, resumes native sessions, retries,
switches providers/models, or grants authorization.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

from aether_runtime.continuity_core import ContinuityError, ContinuityStore
from aether_runtime.todo_helper import TodoHelper
from aether_runtime.task_tracking import TaskTracker
from aether_runtime.session_manager import SessionManager
from aether_runtime.recovery_coordinator import RecoveryCoordinator

SCHEMA = "ocos-session-coordinator-1"
ATTEMPT_NAMESPACE = uuid.NAMESPACE_URL


class EvidenceError(ValueError):
    """Run evidence is missing, ambiguous, outside scope, or inconsistent."""


class ReconciliationRequired(ContinuityError):
    """Evidence is valid but state cannot be safely reconciled automatically."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise EvidenceError(f"Cannot read JSON evidence {path.name}: {exc}") from exc
    if not isinstance(value, dict):
        raise EvidenceError(f"{path.name} must contain a JSON object")
    return value


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


class OpenCodeSessionCoordinator:
    """Coordinates logical AETHER identities with native OpenCode evidence."""

    def __init__(
        self,
        store: ContinuityStore,
        *,
        todos: TodoHelper | None = None,
        tasks: TaskTracker | None = None,
        sessions: SessionManager | None = None,
    ) -> None:
        self.store = store
        self.todos = todos or TodoHelper(store)
        self.tasks = tasks or TaskTracker(store, self.todos)
        self.sessions = sessions or SessionManager(store, self.tasks)

    def ensure_task_session(
        self, todo_id: str, *, operator_id: str, title: str | None = None
    ) -> dict[str, Any]:
        """Resolve existing operator intent to stable Task and logical Session IDs.

        Does not create a Todo, grant authorization, or change its lifecycle.
        """
        todo = self.todos.get(todo_id)
        if todo["status"] != "ready":
            raise ContinuityError(
                f"Todo must already be ready and authorized; observed {todo['status']}"
            )
        task = self.tasks.create_task(todo_id, actor_id=operator_id)
        session = self.sessions.create_session(
            task["task_id"], operator_id=operator_id, title=title
        )
        return {"todo": todo, "task": task, "session": session}

    def create_checkpoint(
        self,
        session_id: str,
        *,
        operator_id: str,
        context: dict[str, Any],
        source_refs: list[str] | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """Append an immutable context snapshot and checkpoint."""
        self.sessions.create_snapshot(
            session_id,
            actor_kind="operator",
            actor_id=operator_id,
            context=context,
            source_refs=source_refs or [],
        )
        return self.sessions.checkpoint(
            session_id, operator_id=operator_id, note=note
        )

    @staticmethod
    def validate_run_evidence(
        run_dir: str | Path, *, evidence_root: str | Path
    ) -> dict[str, Any]:
        """Validate a v0.2.4 completed run without trusting its narrative fields."""
        root = Path(evidence_root).resolve(strict=True)
        run = Path(run_dir).resolve(strict=True)
        if not _inside(run, root) or run == root:
            raise EvidenceError("Run directory escapes the declared evidence root")
        if not run.is_dir():
            raise EvidenceError("Run evidence path is not a directory")

        metadata_path = (run / "run-metadata.json").resolve(strict=True)
        link_path = (run / "session-link.json").resolve(strict=True)
        stdout_path = (run / "stdout.jsonl").resolve(strict=True)
        stderr_path = (run / "stderr.log").resolve(strict=True)
        for candidate in (metadata_path, link_path, stdout_path, stderr_path):
            if not _inside(candidate, run) or not candidate.is_file():
                raise EvidenceError("Required evidence file is absent or escapes run directory")

        metadata = _read_json(metadata_path)
        if (
            Path(str(metadata.get("StdOutPath", ""))).resolve() != stdout_path
            or Path(str(metadata.get("StdErrPath", ""))).resolve() != stderr_path
        ):
            raise EvidenceError("Runner metadata output paths do not match captured artifacts")
        link = _read_json(link_path)
        if metadata.get("RunnerVersion") != "0.2.4":
            raise EvidenceError("Only the verified v0.2.4 run contract is accepted")
        if metadata.get("State") != "Completed" or metadata.get("ExitCode") != 0:
            raise EvidenceError("Run is not a completed zero-exit execution")
        if metadata.get("SessionIdentityStatus") != "CAPTURED":
            raise EvidenceError("Native session identity was not captured")
        if metadata.get("SessionMode") not in {"NewSession", "ExistingSession"}:
            raise EvidenceError("Unsupported or missing session mode")
        if metadata.get("PromptStored") is not False:
            raise EvidenceError("Run prompt-retention state is not explicitly false")

        run_id = metadata.get("RunId")
        native_id = metadata.get("NativeSessionId")
        model = metadata.get("Model")
        agent = metadata.get("Agent")
        working_directory = metadata.get("WorkingDirectory")
        if not all(isinstance(v, str) and v.strip() for v in
                   (run_id, native_id, model, agent, working_directory)):
            raise EvidenceError("Run identity, model, agent, or directory is missing")
        if not model.startswith("console-") or "/" not in model:
            raise EvidenceError("Model identity is not a fully qualified Console model")
        provider = model.split("/", 1)[0]
        cli = "opencode-cli"

        if link.get("Schema") != "opencode-run-session-link-v024":
            raise EvidenceError("Unsupported session-link schema")
        expected = {
            "RunId": run_id,
            "NativeSessionId": native_id,
            "SessionMode": metadata.get("SessionMode"),
            "Model": model,
            "Agent": agent,
            "WorkingDirectory": working_directory,
            "DatabasePath": metadata.get("DatabasePath"),
            "IsolationRoot": metadata.get("IsolationRoot"),
        }
        for key, value in expected.items():
            if link.get(key) != value:
                raise EvidenceError(f"Run metadata/session-link mismatch: {key}")

        isolation_root = Path(str(metadata.get("IsolationRoot", ""))).resolve(strict=True)
        database = Path(str(metadata.get("DatabasePath", ""))).resolve(strict=True)
        if not _inside(database, isolation_root) or not database.is_file():
            raise EvidenceError("OpenCode database is not inside the verified isolated profile")
        assessment = metadata.get("IsolationAssessment")
        if not isinstance(assessment, dict) or assessment.get("Verified") is not True:
            raise EvidenceError("Run metadata does not contain verified storage isolation")
        if assessment.get("DatabasePathMatches") is not True:
            raise EvidenceError("Isolated database path mismatch was recorded")
        if (
            Path(str(assessment.get("ObservedDatabasePath", ""))).resolve() != database
            or Path(str(assessment.get("IsolationRoot", ""))).resolve() != isolation_root
        ):
            raise EvidenceError("Observed isolation paths do not match run metadata")

        stdout_hash = _sha256(stdout_path)
        stderr_hash = _sha256(stderr_path)
        if stdout_hash != metadata.get("StdOutSha256"):
            raise EvidenceError("stdout SHA-256 mismatch")
        if stderr_hash != metadata.get("StdErrSha256"):
            raise EvidenceError("stderr SHA-256 mismatch")

        observed_ids: set[str] = set()
        try:
            for line_number, line in enumerate(
                stdout_path.read_text(encoding="utf-8-sig").splitlines(), start=1
            ):
                if not line.strip():
                    continue
                event = json.loads(line)
                if not isinstance(event, dict):
                    raise EvidenceError(f"JSONL event {line_number} is not an object")
                for candidate in (
                    event.get("sessionID"),
                    (event.get("part") or {}).get("sessionID")
                    if isinstance(event.get("part"), dict) else None,
                ):
                    if isinstance(candidate, str) and candidate.startswith("ses_"):
                        observed_ids.add(candidate)
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise EvidenceError(f"Invalid OpenCode JSONL: {exc}") from exc
        if observed_ids != {native_id}:
            raise EvidenceError(
                "JSONL must contain exactly the one session ID recorded by the runner"
            )

        return {
            "schema": SCHEMA,
            "run_id": run_id,
            "native_session_id": native_id,
            "session_mode": metadata["SessionMode"],
            "provider": provider,
            "cli": cli,
            "model": model,
            "agent": agent,
            "working_directory": working_directory,
            "database_path": str(database),
            "isolation_root": str(isolation_root),
            "run_directory": str(run),
            "evidence": {
                "metadata": str(metadata_path),
                "session_link": str(link_path),
                "stdout": str(stdout_path),
                "stderr": str(stderr_path),
                "stdout_sha256": stdout_hash,
                "stderr_sha256": stderr_hash,
            },
        }

    def ingest_completed_run(
        self,
        task_id: str,
        logical_session_id: str,
        run_dir: str | Path,
        *,
        evidence_root: str | Path,
        agent_id: str,
        operator_id: str,
    ) -> dict[str, Any]:
        """Record one already-completed v0.2.4 run; never launches or resumes it.

        A deterministic attempt UUID makes repeated ingestion idempotent.
        An interrupted active attempt is not auto-finished; it requires explicit
        reconciliation. The run's native session is attached to its logical
        session only after identity and evidence checks pass.
        """
        evidence = self.validate_run_evidence(run_dir, evidence_root=evidence_root)
        task = self.tasks.get_task(task_id)
        session = self.sessions.get_session(logical_session_id)
        if session["task_id"] != task_id:
            raise ReconciliationRequired("Logical session belongs to a different Task")
        if session["status"] != "active":
            raise ReconciliationRequired("Logical session is not active")
        if task["todo_status"] != "ready":
            raise ContinuityError("Task Todo is no longer ready/authorized")
        run_id = evidence["run_id"]
        attempt_id = str(uuid.uuid5(ATTEMPT_NAMESPACE, "ocos:opencode-run:" + run_id))
        run_marker = "ocos-run:" + run_id
        native_marker = "native-session:" + evidence["native_session_id"]
        refs = [
            run_marker, native_marker,
            evidence["evidence"]["metadata"],
            evidence["evidence"]["session_link"],
            evidence["evidence"]["stdout"],
            evidence["evidence"]["stderr"],
        ]

        current = self.tasks.get_task(task_id)
        existing = next(
            (item for item in current["attempts"] if item["attempt_id"] == attempt_id),
            None,
        )
        prior_run_is_same = bool(
            existing
            and existing["status"] == "succeeded"
            and existing["finish"] is not None
            and run_marker in set(existing["finish"].get("output_refs", []))
            and native_marker in set(existing["finish"].get("output_refs", []))
        )

        # Reject native identity conflicts before creating any Task attempt.
        same_session_native = None
        for other in self.sessions.list_sessions():
            for native in other["native_sessions"]:
                if native["native_session_id"] == evidence["native_session_id"]:
                    if other["session_id"] != logical_session_id:
                        raise ReconciliationRequired(
                            "Native session ID is already attached to another logical session"
                        )
                    if native["provider"] != evidence["provider"] or native["cli"] != evidence["cli"]:
                        raise ReconciliationRequired(
                            "Existing native session provider/CLI identity conflicts"
                        )
                    same_session_native = native
        if (
            evidence["session_mode"] == "NewSession"
            and same_session_native is not None
            and not prior_run_is_same
        ):
            raise ReconciliationRequired("NewSession run reused an already registered native session ID")
        if evidence["session_mode"] == "ExistingSession":
            if same_session_native is None or same_session_native["detached_at"] is not None:
                raise ReconciliationRequired("ExistingSession run requires an attached, active native session")

        if existing is None:
            if evidence["session_mode"] == "ExistingSession":
                attached = [
                    n for n in session["native_sessions"]
                    if n["native_session_id"] == evidence["native_session_id"]
                    and n["detached_at"] is None
                ]
                if not attached:
                    raise ReconciliationRequired(
                        "ExistingSession run has no matching attached native session"
                    )
            self.tasks.start_attempt(
                task_id,
                provider=evidence["provider"],
                cli=evidence["cli"],
                actor_id=agent_id,
                model=evidence["model"],
                headless=True,
                execution_policy="read-only",
                attempt_id=attempt_id,
            )
            current = self.tasks.get_task(task_id)
            existing = next(a for a in current["attempts"] if a["attempt_id"] == attempt_id)
        else:
            if existing["status"] == "running":
                raise ReconciliationRequired(
                    "Deterministic attempt already exists in running state; inspect before recovery"
                )
            if existing["status"] != "succeeded" or existing["finish"] is None:
                raise ReconciliationRequired("Existing attempt conflicts with completed run evidence")
            old_refs = set(existing["finish"].get("output_refs", []))
            if run_marker not in old_refs or native_marker not in old_refs:
                raise ReconciliationRequired("Attempt ID collision or incomplete prior ingestion")
            if (existing["provider"], existing["cli"], existing["model"]) != (
                evidence["provider"], evidence["cli"], evidence["model"]
            ):
                raise ReconciliationRequired("Prior attempt identity differs from run evidence")

        # Attach is idempotent at this boundary; SessionManager itself remains append-only.
        session = self.sessions.get_session(logical_session_id)
        attached = next(
            (n for n in session["native_sessions"]
             if n["native_session_id"] == evidence["native_session_id"]),
            None,
        )
        if attached is None:
            if evidence["session_mode"] == "ExistingSession":
                raise ReconciliationRequired("Existing native session is not attached")
            self.sessions.attach_native_session(
                logical_session_id,
                provider=evidence["provider"],
                cli=evidence["cli"],
                native_session_id=evidence["native_session_id"],
                owner="opencode",
                operator_id=operator_id,
            )
        elif attached["detached_at"] is not None:
            raise ReconciliationRequired("Native session was already detached")
        elif (attached["provider"], attached["cli"]) != (
            evidence["provider"], evidence["cli"]
        ):
            raise ReconciliationRequired("Attached native session identity mismatch")

        current = self.tasks.get_task(task_id)
        existing = next(a for a in current["attempts"] if a["attempt_id"] == attempt_id)
        if existing["status"] == "running":
            self.tasks.finish_attempt(
                task_id,
                attempt_id,
                actor_id=agent_id,
                status="succeeded",
                exit_code=0,
                outcome="Completed OpenCode v0.2.4 run reconciled from verified JSONL and hashed artifacts",
                output_refs=refs,
            )
        elif run_marker not in set(existing["finish"].get("output_refs", [])):
            raise ReconciliationRequired("Completed attempt has no matching run evidence")
        return {
            "schema": SCHEMA,
            "disposition": "RUN_RECONCILED",
            "execution_performed": False,
            "run_id": run_id,
            "task_id": task_id,
            "attempt_id": attempt_id,
            "logical_session_id": logical_session_id,
            "native_session_id": evidence["native_session_id"],
            "provider": evidence["provider"],
            "cli": evidence["cli"],
            "model": evidence["model"],
            "task_status": self.tasks.get_task(task_id)["status"],
            "evidence": evidence["evidence"],
        }

    def verify_attempt(
        self,
        task_id: str,
        attempt_id: str,
        *,
        verifier_id: str,
        verdict: str,
        evidence_refs: list[str],
        note: str,
        verifier_kind: str = "operator",
    ) -> dict[str, Any]:
        """Record a separate verification; never completes the Todo."""
        return self.tasks.record_verification(
            task_id,
            attempt_id,
            verifier_id=verifier_id,
            verdict=verdict,
            evidence_refs=evidence_refs,
            note=note,
            verifier_kind=verifier_kind,
        )

    def assess_continuation(
        self,
        logical_session_id: str,
        *,
        native_session_id: str,
        provider: str,
        cli: str,
        model: str,
        working_directory: str,
        native_probe: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """Assess a proposed continuation without invoking the native CLI."""
        session = self.sessions.get_session(logical_session_id)
        native = next(
            (n for n in session["native_sessions"]
             if n["native_session_id"] == native_session_id
             and n["detached_at"] is None),
            None,
        )
        if native is None:
            return {
                "disposition": "BLOCKED_NATIVE_SESSION_NOT_ATTACHED",
                "execution_authorized": False,
                "execution_performed": False,
            }
        if (native["provider"], native["cli"]) != (provider, cli):
            return {
                "disposition": "BLOCKED_PROVIDER_CLI_MISMATCH",
                "execution_authorized": False,
                "execution_performed": False,
            }
        task = self.tasks.get_task(session["task_id"])
        binding = None
        for attempt in task["attempts"]:
            refs = set((attempt.get("finish") or {}).get("output_refs", []))
            if "native-session:" + native_session_id in refs:
                binding = attempt
                break
        if binding is None or binding["model"] != model:
            return {
                "disposition": "BLOCKED_MODEL_BINDING_UNPROVEN",
                "execution_authorized": False,
                "execution_performed": False,
            }
        finish_refs = (binding.get("finish") or {}).get("output_refs", [])
        metadata_ref = next(
            (ref for ref in finish_refs if str(ref).endswith("run-metadata.json")),
            None,
        )
        if not metadata_ref or not Path(metadata_ref).is_file():
            return {
                "disposition": "BLOCKED_RUN_METADATA_UNAVAILABLE",
                "execution_authorized": False,
                "execution_performed": False,
            }
        source_metadata = _read_json(Path(metadata_ref))
        if (
            source_metadata.get("NativeSessionId") != native_session_id
            or source_metadata.get("Model") != model
            or source_metadata.get("WorkingDirectory") != working_directory
            or source_metadata.get("Model", "").split("/", 1)[0] != provider
        ):
            return {
                "disposition": "BLOCKED_RUN_BINDING_MISMATCH",
                "execution_authorized": False,
                "execution_performed": False,
            }
        if not isinstance(native_probe, dict):
            return {
                "disposition": "NATIVE_RECONCILIATION_REQUIRED",
                "execution_authorized": False,
                "execution_performed": False,
            }
        expected = {
            "native_session_id": native_session_id,
            "provider": provider,
            "cli": cli,
            "model": model,
            "working_directory": working_directory,
            "database_path": source_metadata.get("DatabasePath"),
            "available": True,
        }
        if any(native_probe.get(key) != value for key, value in expected.items()):
            return {
                "disposition": "BLOCKED_NATIVE_PROBE_MISMATCH",
                "execution_authorized": False,
                "execution_performed": False,
            }
        if not native_probe.get("database_path") or not native_probe.get("checked_at"):
            return {
                "disposition": "BLOCKED_INCOMPLETE_NATIVE_PROBE",
                "execution_authorized": False,
                "execution_performed": False,
            }
        return {
            "disposition": "CONTINUATION_CANDIDATE_REQUIRES_OPERATOR_APPROVAL",
            "execution_authorized": False,
            "execution_performed": False,
            "task_id": task["task_id"],
            "logical_session_id": logical_session_id,
            "native_session_id": native_session_id,
            "provider": provider,
            "cli": cli,
            "model": model,
            "working_directory": working_directory,
            "probe_database_path": native_probe["database_path"],
            "probe_checked_at": native_probe["checked_at"],
        }

    def assess_recovery(self) -> dict[str, Any]:
        """Return AETHER's read-only recovery assessment; records no decision."""
        assessment = RecoveryCoordinator(
            self.store, self.tasks, self.sessions
        ).collect()
        return assessment.to_dict()
