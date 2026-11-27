# OCOS-HEADLESS-003 — Session-Aware Execution Coordinator

Version: 0.1.0
Status: VERIFIED_WITH_DOCUMENTED_LIMITATIONS; 8/8 synthetic tests and live v0.2.4 evidence validation passed.
Scope: reusable tracking and evidence coordinator for completed OpenCode Headless v0.2.4 runs.

## Purpose

OCOS-003 connects the existing OpenCode headless runner to the existing AETHER continuity services. It does not replace or duplicate AETHER Task Tracking, Session Manager, Continuity Core, or Recovery Coordinator.

The identity model is:

- Todo — operator-owned intent and exact-scope authorization.
- Task — stable execution unit derived from the Todo.
- Attempt — one completed headless run, with provider, CLI, model, exit status and evidence references.
- Logical Session — portable AETHER context associated with the Task.
- Native Session — provider/CLI-specific OpenCode continuation identifier attached as a child of the logical Session.
- Run ID — one concrete OpenCode v0.2.4 execution.
- Evidence — run metadata, session link, JSONL stdout, stderr and their hashes.

A native OpenCode session ID is never a Task ID or logical Session ID.

## Components

- ocos_coordinator/session_coordinator.py — reusable service adapter.
- ocosctl.py — command-line interface for validation, tracking, verification and assessment.
- config.json — defaults and fail-closed policy.
- schemas/coordinator-run-record.schema.json — normalized run-reconciliation result contract.
- tests/test_session_coordinator.py — synthetic tests.
- tracking/ — verification records and evidence.

The adapter imports the existing AETHER foundation from ../aether-foundation. It does not modify AETHER source files.

## Workflow

### 1. Operator intent and authorization

Create a Todo in AETHER and grant its exact implementation scope through the normal operator workflow. OCOS-003 does not create Todos or grant authorization.

The current implementation Todo is:

- Todo: 79801284-7136-46be-bf01-d0712e1d1cc5
- Task: a0c75052-4387-53d4-b2dc-04f1a770308d
- Logical Session: 63ecc3e8-5ca6-5c44-826b-e86590aeb707
- Scope: implement:ocos-headless-003-session-aware-coordinator

The Task/Session IDs are stable AETHER identities. They are independent of OpenCode native session IDs.

### 2. Resolve Task and logical Session

~~~powershell
Set-Location 'C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\ocos-headless-003'
python .\ocosctl.py ensure-context --todo-id 'TODO_UUID' --operator-id 'operator'
~~~

The Todo must already be ready. The call resolves the deterministic Task and logical Session identities and is idempotent. It does not grant authorization or launch a provider.

### 3. Validate a completed OpenCode run

~~~powershell
python .\ocosctl.py validate-run --run-dir '..\runs-v0.2.4\RUN_ID' --evidence-root '..\runs-v0.2.4'
~~~

Read-only validation requires:

- Runner version exactly 0.2.4.
- Completed state and exit code zero.
- Native session identity marked CAPTURED.
- Prompt retention explicitly false.
- Matching run-metadata.json and session-link.json.
- Matching run ID, native session ID, session mode, model, agent, working directory, database and isolation root.
- OpenCode database inside the verified isolated profile.
- Runner-reported stdout/stderr paths match the captured files.
- stdout/stderr SHA-256 values match their bytes.
- JSONL contains exactly one distinct ses_ identity and it matches the run/session link.

Any mismatch fails closed.

### 4. Ingest the completed run into AETHER

~~~powershell
python .\ocosctl.py ingest-run --task-id 'TASK_UUID' --logical-session-id 'LOGICAL_SESSION_UUID' --run-dir '..\runs-v0.2.4\RUN_ID' --evidence-root '..\runs-v0.2.4' --agent-id 'ocos-headless-adapter' --operator-id 'operator'
~~~

This command does not execute OpenCode. It records a run that has already completed.

The adapter:
1. Validates evidence before appending AETHER events.
2. Derives a deterministic Attempt UUID from the OpenCode Run ID.
3. Preserves provider identity (console-openrouter), CLI identity (opencode-cli) and exact model identity.
4. Attaches the native session to the specified logical Session only when its ownership and session mode are consistent.
5. Records the run ID, native session ID and artifact paths in the Attempt evidence references.
6. Finishes the Attempt as succeeded with exit code zero.

Repeated ingestion of the same Run ID is idempotent. A different run cannot silently reuse an already attached native session ID. An interrupted Attempt that remains running is not auto-finished; it requires reconciliation.

### 5. Independently verify the Attempt

~~~powershell
python .\ocosctl.py verify-attempt --task-id 'TASK_UUID' --attempt-id 'ATTEMPT_UUID' --verifier-id 'operator' --verdict passed --evidence-refs 'PATH_TO_RUN_METADATA' 'PATH_TO_SESSION_LINK' --note 'Independent evidence verification'
~~~

Verification is a separate event. A passed Attempt does not automatically complete the Todo. The operator retains control of Todo completion.

### 6. Assess continuation — never execute it

The Python API assess_continuation accepts an explicit provider-native probe result. It checks the attached native identity, provider, CLI, model, working directory, and exact isolated database path against the ingested run metadata.

Possible dispositions include:

- BLOCKED_NATIVE_SESSION_NOT_ATTACHED
- BLOCKED_PROVIDER_CLI_MISMATCH
- BLOCKED_MODEL_BINDING_UNPROVEN
- NATIVE_RECONCILIATION_REQUIRED
- BLOCKED_NATIVE_PROBE_MISMATCH
- CONTINUATION_CANDIDATE_REQUIRES_OPERATOR_APPROVAL

Even the final candidate disposition has execution_authorized=false and execution_performed=false. A separate operator decision and adapter execution workflow are required. This coordinator never sends a continuation prompt.

### 7. Read-only recovery assessment

~~~powershell
python .\ocosctl.py assess-recovery
~~~

This delegates to AETHER Recovery Coordinator. It verifies continuity and reconstructs Task/Session state; it does not append a recovery decision, probe processes, resume native sessions, start attempts, or mutate workspace files.

## Failure and recovery semantics

- Evidence mismatch: reject ingestion.
- Missing/ambiguous native identity: reject ingestion.
- Native session already attached elsewhere: require reconciliation.
- Provider/CLI/model mismatch: preserve the original identity and stop.
- Attempt already running: do not finish or replay automatically.
- Successful but unverified attempt: remains awaiting verification.
- Failed/inconclusive verification: AETHER Task Tracking governs whether another attempt is eligible.
- Provider 429, quota, guardrail or authentication failures: preserve source evidence; no automatic retry, fallback or model switch is performed by this layer.
- Global OpenCode sessions are not imported, copied or migrated.

## Reusable boundaries

The coordinator is an adapter, not a provider execution engine. Future adapters may normalize their completed-run evidence into the same contract while retaining provider-native session IDs as child references. A new adapter must supply its own verified evidence schema and native-session probe; it must not inherit OpenCode-specific assumptions.

AETHER remains authoritative for Todo, Task, Attempt, logical Session and continuity events. The coordinator does not create a second task ledger.

## Explicit non-goals

- Launching OpenCode or any other CLI.
- Automatic continuation or prompt replay.
- Automatic retries, provider fallback, model switching or cache warming.
- Permission bypass or automatic tool approval.
- Credential export or copying the global OpenCode database.
- Modifying global OpenCode config or service.
- Enabling workspace-write.
- Session migration.
- Automatically completing a Todo.
