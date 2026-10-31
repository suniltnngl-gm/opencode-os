# OpenCode OS v0.1

> Anomaly Innovations workstation standard combining Git version control, Windows File History versioning, and automated exclusion management.

## Scope

This project implements the six frozen commands and v0.1 acceptance criteria for the OpenCode OS GitOps workstation standard, maintained by Anomaly Innovations.

## Six Frozen Commands

1. `bootstrap` — Establish workspace environment
2. `doctor` — Diagnose system state
3. `repair` — Recover from known failure modes
4. `start` — Begin operational session
5. `colab create` — Scaffold a new colab notebook
6. `colab connect` — Establish a provider tunnel

## Acceptance Criteria (Sprint 1)

- Bootstrap generates environment config
- Doctor checks Git, File History, dependencies
- Repair restores from last verified backup
- Start opens session without credential leakage
- Colab create/pro connect with provider schema
- Tests pass against scaffolded project

## Protection Model

- **Git**: committed history
- **File History**: uncommitted working files
- **File History / E: drive**: local backup store; restore-path verification passed for one archived version of `cli/doctor.ts` (scope-limited; not a blanket recovery guarantee)

## Status

Scaffold complete. Sprint 1 acceptance tests pending. File History restore-path verification passed for one specific archived source-file version on 2026-10-30; broader recoverability remains unverified. See AGENTS.md and `../other/OPENCODE-OS-RECOVERY-VERIFY-1-ADDENDUM.md` for scope and evidence.