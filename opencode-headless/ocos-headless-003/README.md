# OCOS-HEADLESS-003

Reusable session-aware execution coordinator for OpenCode Headless v0.2.4 and AETHER.

## Quick start

PowerShell 7+ and Python 3.10+.

~~~powershell
Set-Location 'C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\ocos-headless-003'
python -m unittest discover -s tests -v
python .\ocosctl.py validate-run --run-dir '..\runs-v0.2.4\RUN_ID' --evidence-root '..\runs-v0.2.4'
~~~

Read docs/WORKFLOW.md before using mutating commands.

## Design

- Reuses AETHER Todo, Task Tracking, Session Manager, Continuity Core and Recovery Coordinator.
- Keeps Todo, Task, Attempt, logical Session, native Session and Run IDs distinct.
- Validates v0.2.4 run metadata, session-link and JSONL identity.
- Verifies stdout/stderr SHA-256 and isolated database location.
- Uses deterministic Attempt identity derived from Run ID.
- Makes repeated run ingestion idempotent.
- Records execution and independent verification separately.
- Requires an explicit native-session probe and operator approval for any continuation candidate.

## Commands

- validate-run — read-only evidence validation.
- ensure-context — resolve an already authorized Todo to Task and logical Session.
- ingest-run — record a completed run; does not execute it.
- verify-attempt — append a separate verification.
- assess-continuation — Python API / CLI assessment only; no native continuation.
- assess-recovery — read-only AETHER recovery assessment.

## Safety policy

No process launch, prompt send, automatic retry, prompt replay, provider fallback, model switch, warming, permission bypass, global database/config access, credential export, session migration, or workspace-write enablement.

The default route is console-openrouter/openrouter/free. ollama-cloud remains excluded by operator instruction.

## Current verification

Synthetic suite: 8/8 PASS.
Python compileall: PASS.
CLI help/command registration: PASS.
Config and schema JSON syntax: PASS (JSON Schema semantic validation not run; jsonschema package is not installed).
Live v0.2.4 evidence validator: PASS against run 20261103-122758-842; read-only.

Live v0.2.4 route and session persistence are verified separately in the parent workspace's runs-v0.2.4/OCOS-HEADLESS-002-verification.json. No live run has been ingested into the OCOS-003 implementation Task: the successful probe belongs to a separate diagnostic activity and must not be misattributed to this implementation. No native session continuation was executed. AETHER Task verification is recorded separately.
