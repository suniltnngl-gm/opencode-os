"""OCOS-HEADLESS-003 coordinator CLI. No command launches an AI provider."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_WORKSPACE = HERE.parent
DEFAULT_AETHER = DEFAULT_WORKSPACE / "aether-foundation"
DEFAULT_DB = DEFAULT_WORKSPACE / ".aether" / "state" / "aether.db"
sys.path.insert(0, str(DEFAULT_AETHER))
sys.path.insert(0, str(HERE))

from aether_runtime.continuity_core import ContinuityStore
from aether_runtime.todo_helper import TodoHelper
from aether_runtime.task_tracking import TaskTracker
from aether_runtime.session_manager import SessionManager
from ocos_coordinator import OpenCodeSessionCoordinator


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Track and reconcile completed OpenCode v0.2.4 runs with AETHER."
    )
    p.add_argument("--database", default=str(DEFAULT_DB))
    sub = p.add_subparsers(dest="command", required=True)

    validate = sub.add_parser("validate-run", help="Read-only validation of v0.2.4 evidence")
    validate.add_argument("--run-dir", required=True)
    validate.add_argument("--evidence-root", required=True)

    context = sub.add_parser("ensure-context", help="Resolve an authorized Todo to Task and Session")
    context.add_argument("--todo-id", required=True)
    context.add_argument("--operator-id", required=True)
    context.add_argument("--title")

    ingest = sub.add_parser("ingest-run", help="Record a completed run; does not execute it")
    ingest.add_argument("--task-id", required=True)
    ingest.add_argument("--logical-session-id", required=True)
    ingest.add_argument("--run-dir", required=True)
    ingest.add_argument("--evidence-root", required=True)
    ingest.add_argument("--agent-id", required=True)
    ingest.add_argument("--operator-id", required=True)

    verify = sub.add_parser("verify-attempt", help="Record a separate verification")
    verify.add_argument("--task-id", required=True)
    verify.add_argument("--attempt-id", required=True)
    verify.add_argument("--verifier-id", required=True)
    verify.add_argument("--verdict", choices=("passed", "failed", "inconclusive"), required=True)
    verify.add_argument("--evidence-refs", nargs="+", required=True)
    verify.add_argument("--note", required=True)

    recovery = sub.add_parser("assess-recovery", help="Read-only AETHER recovery assessment")

    continuation = sub.add_parser("assess-continuation", help="Assess only; never continue a session")
    continuation.add_argument("--logical-session-id", required=True)
    continuation.add_argument("--native-session-id", required=True)
    continuation.add_argument("--provider", required=True)
    continuation.add_argument("--cli", required=True)
    continuation.add_argument("--model", required=True)
    continuation.add_argument("--working-directory", required=True)
    continuation.add_argument("--native-probe-file", required=True)

    return p


def emit(value) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.command == "validate-run":
        emit(OpenCodeSessionCoordinator.validate_run_evidence(
            args.run_dir, evidence_root=args.evidence_root
        ))
        return 0

    store = ContinuityStore(args.database)
    todos = TodoHelper(store)
    tasks = TaskTracker(store, todos)
    sessions = SessionManager(store, tasks)
    coordinator = OpenCodeSessionCoordinator(
        store, todos=todos, tasks=tasks, sessions=sessions
    )

    if args.command == "ensure-context":
        emit(coordinator.ensure_task_session(
            args.todo_id, operator_id=args.operator_id, title=args.title
        ))
    elif args.command == "ingest-run":
        emit(coordinator.ingest_completed_run(
            args.task_id,
            args.logical_session_id,
            args.run_dir,
            evidence_root=args.evidence_root,
            agent_id=args.agent_id,
            operator_id=args.operator_id,
        ))
    elif args.command == "verify-attempt":
        emit(coordinator.verify_attempt(
            args.task_id,
            args.attempt_id,
            verifier_id=args.verifier_id,
            verdict=args.verdict,
            evidence_refs=args.evidence_refs,
            note=args.note,
        ))
    elif args.command == "assess-recovery":
        emit(coordinator.assess_recovery())
    elif args.command == "assess-continuation":
        probe = json.loads(Path(args.native_probe_file).read_text(encoding="utf-8-sig"))
        emit(coordinator.assess_continuation(
            args.logical_session_id,
            native_session_id=args.native_session_id,
            provider=args.provider,
            cli=args.cli,
            model=args.model,
            working_directory=args.working_directory,
            native_probe=probe,
        ))
    else:
        raise AssertionError("unreachable command")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
