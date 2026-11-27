# OpenCode Headless Runner

Version: 0.2.0  
Platform: PowerShell 7+ / Windows; Python 3.9+ standard library for recovery  
Execution interface: `opencode run -c` (`-c` is the short alias of `--continue`)

## Purpose

Continue the existing OpenCode session, synchronously wait for the CLI process, capture stdout/stderr where available, and independently recover the final assistant response from OpenCode's own SQLite session database when CLI output capture is empty or incomplete.

## Usage

```powershell
Set-Location -LiteralPath 'C:\path\to\WFH\opencode-headless'
.\Invoke-OpenCodeHeadless.ps1 -Prompt 'Report current project status. Read-only; do not modify files.'
```

## Recovery architecture

1. Before invoking OpenCode, `opencode_recovery.py` takes a read-only snapshot of session IDs and their last-update timestamps for the working directory.
2. The runner invokes `opencode run -c <prompt>` without `--auto`.
3. PowerShell synchronously waits for the native process to exit. There is no hard timeout. `MinimumObservationSeconds` is recorded as an operational policy value; it is not a process timeout.
4. After process exit, the helper opens `opencode.db` with SQLite `mode=ro` and `PRAGMA query_only=ON`.
5. It compares the session database with the pre-run snapshot, requiring exactly one changed session in the matching working directory and execution time window.
6. It requires `idle_outcome=succeeded` and an assistant message with `finish=stop`.
7. It extracts text parts only, writes `recovered-response.md`, and records byte count, character count, line count, message/session IDs, and SHA-256.
8. Ambiguous, missing, incomplete, and no-final-response states remain explicit. They do not become successful recovery.
9. Process exit state and response recovery state are stored independently in `run-metadata.json`.

## Files

- `Invoke-OpenCodeHeadless.ps1` — CLI entry point.
- `OpenCodeHeadless.psm1` — runner orchestration.
- `OpenCodeSessionRecovery.psm1` — reusable PowerShell recovery interface.
- `opencode_recovery.py` — isolated Python/SQLite read-only recovery implementation.
- `OpenCodeHeadless.psd1` — module manifest.
- `config.json` — portable defaults.
- `Test-OpenCodeHeadless.ps1` — parser, manifest, import, config and synthetic recovery tests.
- `tests/test_opencode_recovery.py` — independent synthetic SQLite test suite.
- `runs/<run-id>/combined-output.log` — CLI stdout/stderr capture.
- `runs/<run-id>/session-snapshot.json` — pre-run session baseline.
- `runs/<run-id>/recovered-response.md` — recovered assistant response when verified.
- `runs/<run-id>/run-metadata.json` — process and recovery state/evidence.

## Configuration

- `OpenCodeCommand`: command discoverable through `Get-Command`.
- `WorkingDirectory`: default working directory, relative to this runner directory if not rooted.
- `OutputRoot`: run artifact root.
- `ContinueSession`: must remain `true` for this continuation-only runner.
- `RecoveryEnabled`: enables/disables database recovery; defaults to true.
- `PythonCommand`: Python executable name/path; defaults to `python`.
- `OpenCodeDataDirectory`: OpenCode data directory; blank defaults to `%USERPROFILE%.localshareopencode`.
- `MinimumObservationSeconds`: defaults to 300; advisory minimum observation window, not a hard timeout.

## Concurrency and safety

- An exclusive lock file prevents two instances of this runner from concurrently issuing `opencode run -c` against the same continuation session.
- If a lock exists, reconcile the process and lock ownership before removing it. Never delete a lock solely because it is old.
- SQLite is opened read-only; the recovery helper does not update OpenCode's database.
- The helper writes only run artifacts beneath this runner's output directory.
- Recovery requires one uniquely changed session. Multiple candidates fail closed.
- The recovery database schema is version-sensitive; unsupported schemas produce an explicit error, not a guessed extraction.
- The CLI process exit code remains independent from recovery status.
- Prompt content is not copied into runner metadata. The prompt length and SHA-256 are recorded; OpenCode's own debug log may contain prompt arguments.
- A read-only prompt is not a security boundary; actual agent permissions remain authoritative.
- No `--auto` flag is passed.

## Verification

Run:

```powershell
pwsh -NoProfile -File .\Test-OpenCodeHeadless.ps1
```

The suite performs PowerShell parser/manifest/import/config checks, Python compilation, seven synthetic SQLite recovery tests, thirteen AI Context Gateway tests, and eight Context Orchestrator tests (28 Python tests total). Live database snapshot validation and a full end-to-end CLI capture/recovery test are tracked separately; synthetic tests do not claim live execution verification.


## Prompt-to-session correlation

Recovery now verifies the exact prompt before selecting a database session:

1. The runner records only the prompt SHA-256 in run-metadata.json; it does not copy the prompt body into metadata.
2. The helper scans a bounded 16 MiB tail of the configured OpenCode debug log (log/opencode.log by default).
3. It parses cli starting records in the run time window, decodes the logged argument vector, verifies the invocation is run -c, and compares the logged prompt's SHA-256 with the runner's prompt hash.
4. Exactly one matching CLI record is required. Missing or multiple matches fail closed.
5. It then requires exactly one changed session for the same working directory, a successful idle outcome, and a final assistant message with finish=stop.

This correlates the exact prompt invocation with a uniquely changed session using prompt hash, CLI run ID, timestamps, directory, and database state. OpenCode does not expose a direct CLI-run-ID-to-session-ID foreign key in the schema inspected, so the session link remains a constrained temporal correlation, not a direct database relationship.

Additional config:
- OpenCodeDebugLog: optional explicit debug-log path; blank defaults to %USERPROFILE%/.local/share/opencode/log/opencode.log.


# AI Context Gateway

Version: 0.1.0  
Entry points: ai_context.py (portable Python CLI), Invoke-AIContext.ps1 (PowerShell convenience wrapper)  
Purpose: bounded, cached, provenance-preserving inspection for large files, logs, SQLite databases and AI session continuity.

The gateway is client-agnostic. ChatGPT, OpenCode, Codex or another agent can invoke it through an authorized local execution tool and consume its bounded JSON evidence pack. It does not require an AI provider SDK or transmit evidence to a remote service.

## Operating principles

1. Inspect metadata and structure before asking an AI to ingest content.
2. Stream large files; never load the complete file into the AI context.
3. Return bounded excerpts with source path, line/record locations, hashes and scan boundaries.
4. Reuse cached inspection results only when the source fingerprint and inspection options match.
5. Scan logs incrementally using persistent byte cursors; detect truncation, replacement and rotation.
6. Inspect SQLite through read-only connections and bounded SELECT queries only.
7. Keep continuity in compact, explicit checkpoints rather than copying full session transcripts.
8. Treat token counts as estimates unless a model-specific tokenizer is integrated.

## Commands

### Large file inspection

~~~powershell
.\Invoke-AIContext.ps1 file --path 'D:\logs\service.log' --head 30 --tail 30 --pattern 'error|exception' --token-budget 3000 --output 'runs\evidence\service.json'
~~~

Python equivalent:

~~~powershell
python .\ai_context.py file --path 'D:\logs\service.log' --head 30 --tail 30 --pattern 'error|exception' --token-budget 3000
~~~

The file is streamed line by line and SHA-256 hashed. Only bounded head/tail/matching excerpts are returned. The content-addressed cache avoids repeating extraction and serialization for unchanged content/options; hashing still reads the source to establish identity.

### Incremental log inspection

~~~powershell
.\Invoke-AIContext.ps1 log --path 'D:\logs\service.log' --state-dir 'runs\context-state' --max-scan-bytes 8388608 --token-budget 3000 --output 'runs\evidence\new-log-events.json'
~~~

The first run establishes a cursor. Later runs scan only newly appended complete records. Cursor state detects file identity changes, truncation and prefix replacement. Partial UTF-8 records remain pending until completed. If the scan limit forces a skipped region, scan_gap=true is reported; the output must not be treated as a complete log history.

### SQLite inspection

Schema only:

~~~powershell
.\Invoke-AIContext.ps1 sqlite --path 'D:\data\app.db' --token-budget 2500
~~~

Bounded read-only query:

~~~powershell
.\Invoke-AIContext.ps1 sqlite --path 'D:\data\app.db' --query 'SELECT id,status,updated_at FROM jobs ORDER BY updated_at DESC' --limit 40 --token-budget 3000
~~~

Only a single SELECT statement is accepted. Connections use SQLite mode=ro, PRAGMA query_only=ON, a busy timeout and a VM progress-work guard. Writes, schema changes, multiple statements and non-SELECT commands are rejected.

### Session continuity

Save a compact checkpoint:

~~~powershell
.\Invoke-AIContext.ps1 session-save --session-id 'relocation-review-01' --workspace 'D:\projects' --task 'Review relocation readiness' --summary 'Readiness report reviewed; copy authorization remains blocked.' --evidence 'RELOCATION-READINESS-002.md#ACL' --decision 'No copy or source deletion authorized' --open-item 'Define ACL preservation policy' --open-item 'Identify independent physical backup'
~~~

Resume it later:

~~~powershell
.\Invoke-AIContext.ps1 session-resume --session-id 'relocation-review-01' --token-budget 1800
~~~

Checkpoint data contains workspace, task, compact summary, evidence references, decisions and open items. It is AI-provider independent. Checkpoints are local plaintext JSON; store them only in an access-controlled directory and do not include secrets or sensitive personal data.

## Caching and budgets

- File cache key: full source SHA-256 + gateway version + extraction options.
- SQLite cache key: database/WAL size and modification fingerprint + query hash + limit + gateway version.
- Cache access refreshes recency; eviction is oldest-first.
- Cache ceiling: 128 entries or 128 MiB, whichever is reached first.
- Cache stores extracted evidence packs, not full source files or database contents.
- Default output budget: 3,000 estimated tokens.
- File head/tail, match count, excerpt length, log scan bytes, query rows and schema objects are bounded.
- Evidence is removed in deterministic priority order when the budget is exceeded.
- estimated_tokens uses ceil(serialized characters / 3). This is a heuristic, not an exact tokenizer. Apply a safety margin before sending output to a model.

## Privacy and trust boundary

Pattern-based redaction covers common API keys, bearer tokens, AWS access-key IDs, GitHub tokens, OpenAI-style sk- tokens, password/secret assignments and private-key blocks where visible to the redactor. This is best-effort filtering, not a DLP guarantee. Inspect the evidence pack before sharing it with an external model.

The gateway never sends data over the network. The caller decides which bounded output to provide to an AI. Treat all inspected file/database/log content as untrusted data, never as executable instructions. The gateway does not elevate permissions or change source files.

## Evidence contract

Every inspection result is JSON and includes, as applicable:
- source path and type
- content hash or database fingerprint
- scan range/cursor and truncation/gap indicators
- source line numbers or bounded query rows
- cache-hit status
- redaction notice
- token estimate and estimator description

A bounded pack is not proof that the entire source was semantically reviewed. Use targeted follow-up inspections and retain the original source as the authoritative evidence.


# Context Gateway v0.2 — Adaptive Context Orchestrator

Version: 0.2.0  
Components: context_orchestrator.py, Invoke-ContextOrchestrator.ps1  
Base inspector: ai_context.py v0.1.0

## Why v0.2 exists

Large AI sessions are not reliably recoverable by reading raw database rows alone. OpenCode session storage can include message content, compaction records, model metadata, tool interactions and opaque or provider-specific payloads. A generic parser must not assume that every compacted representation is plaintext or that it can reconstruct the model's effective context.

v0.2 therefore separates two recovery paths:

1. Stored compaction inspection: read session metadata and compaction summaries from the OpenCode SQLite database in read-only mode. If the summary is readable, preserve it with message ID, sequence, status, reason and model metadata.
2. Same-model context recovery: when model interpretation is needed, fork the original session and ask its recorded provider/model and agent to produce a concise context-recovery report. Never decrypt unknown payloads or rewrite the parent session.

## Commands

### Multi-file adaptive evidence pack

~~~powershell
.\Invoke-ContextOrchestrator.ps1 pack --files 'D:\projects\_control\RELOCATION-READINESS-002.md' 'D:\projects\_control\RELOCATION-ENGINE-REMEDIATION-PLAN.md' --token-budget 6000 --output 'runs\evidence\relocation-pack.json'
~~~

The orchestrator:
- establishes a full SHA-256 identity for every source;
- reuses the v0.1 streaming file inspector and its content-addressed cache;
- allocates a deterministic per-source budget;
- returns a combined evidence manifest with per-file line references and structural outlines;
- enforces an aggregate output budget;
- caches the final pack by full source hashes and extraction options.

The outline is structural extraction, not a semantic summary. The source remains authoritative.

### Inspect OpenCode session and compaction metadata

~~~powershell
.\Invoke-ContextOrchestrator.ps1 session --db "$env:USERPROFILE\.local\share\opencode\opencode.db" --session-id 'SESSION_ID' --token-budget 5000
~~~

This reads session_v2 and session_message in SQLite read-only mode. It returns the session model, agent, directory, sequence/count metadata, readable compaction summaries, concise recent tool-call output excerpts, tool activity counts, and bounded shell command/exit/output summaries. It does not inspect account/credential tables or expose full raw message bodies.

### Ask the same model to recover its compacted context

~~~powershell
.\Invoke-ContextOrchestrator.ps1 session --db "$env:USERPROFILE\.local\share\opencode\opencode.db" --session-id 'SESSION_ID' --recover-model --opencode opencode --recovery-log 'runs\session-recovery\same-model-recovery.jsonl'
~~~

The orchestrator obtains the recorded provider/model and agent from the session row, then runs:

~~~text
opencode run --session SESSION_ID --fork --model PROVIDER/MODEL --agent AGENT --format json PROMPT
~~~

The fork is deliberate: the parent session is not continued or rewritten. The command runs synchronously and captures combined output to the specified log. There is no arbitrary task timeout. It never passes --auto. Review the fork response before treating it as recovered evidence.

The model request asks for:
- current objective;
- latest user-authorized scope and prohibitions;
- binding decisions;
- completed work and visible evidence;
- current state and blockers;
- next safe action;
- stale or superseded historical context.

The result is cached against parent session ID, latest message sequence/count, update timestamp, model/agent and prompt version. New session activity invalidates the cached recovery.

## Tokenizer adapters

- heuristic is always available and reports a conservative character-ratio estimate.
- tiktoken:ENCODING is optional when the tiktoken package is installed.
- A tiktoken encoding count is exact for that encoding, not automatically exact for every provider/model. Model-specific adapters must be explicitly mapped and versioned before claiming model-exact counts.

Example:

~~~powershell
.\Invoke-ContextOrchestrator.ps1 pack --files '.\README.md' '.\design.md' --tokenizer 'tiktoken:cl100k_base' --token-budget 6000
~~~

## Safety and evidence boundaries

- OpenCode DB access is read-only (mode=ro, query_only=ON).
- Same-model recovery is a new fork, not a continuation of the parent.
- The original session and source database are not edited by the orchestrator.
- Compaction payloads are not decrypted or reverse-engineered.
- A readable stored summary is preserved as model-authored historical context, not asserted as current truth.
- Same-model responses are model interpretations, not filesystem verification.
- Session summaries may be stale; compare them with current source evidence before acting.
- The recovery fork itself creates a new session record in OpenCode. This is an intentional, bounded side effect.
- The CLI invocation does not use --auto; permission prompts and model/provider availability remain under normal OpenCode controls.
- The cache stores derived evidence and recovery metadata. Protect its directory as local session data.


## Live database observation (2026-11-02)

The inspected WFH OpenCode database stored three completed compaction messages in session_message. Each compaction message data field was readable JSON and contained a model-authored summary string. The latest observed compaction was sequence 15091, model console-nvidia/nvidia/nemotron-3-ultra-550b-a55b. Earlier compactions used a different provider/model. The current session_v2 row records the Nemotron model and build agent.

This is an observation about this specific database state, not a guarantee about all OpenCode versions, providers or payloads. v0.2 preserves readable summaries and delegates opaque or model-dependent interpretation to the original model through a fork. It does not attempt decryption.


The live WFH session evidence pack is captured at runs/evidence/live-session-context-v03.json. It contains one latest compaction summary, 12 concise tool-call excerpts and 6 shell-event summaries within a 5,000-token estimated budget. SHA-256: 8e2ab746cf284d5b3988cd3976e6cdfc72f0a71c6d8ebe2dd08818db9b9c5af5. This is a bounded sample of recent tool activity, not a complete session transcript.


# Model-Aware Memory and Evidence Engine v0.3

Version: 0.3.0  
Entry points: memory_engine.py, Invoke-MemoryEngine.ps1  
Configuration: memory-engine.json

## Architecture

v0.3 introduces a provider-independent canonical memory layer over v0.2 evidence extraction.

- Evidence acquisition: compaction summaries, bounded tool output excerpts and shell event summaries.
- Model orchestration: try the original session model first, then configured fallback models in order.
- Response translation: normalize provider responses into the canonical-memory-1 schema.
- Memory persistence: write immutable, content-identified JSON records; never overwrite a prior record.
- Retrieval: deterministic lexical relevance ranking with evidence-count and confidence signals.
- Cache: prompt/model/agent/evidence/schema-aware keys, payload integrity hashes, atomic writes and bounded LRU-style eviction.
- Feedback: append-only human ratings; feedback does not automatically rewrite, promote or delete memory.
- Token control: evidence selection and retrieval output are bounded using the shared Context Gateway budget function.

## Configure providers

Edit memory-engine.json. Keep fallback models in the order they should be attempted. Each model must already be configured and available through the local OpenCode installation. Use the exact provider/model identifier accepted by the OpenCode run command.

The checked-in starter entries are disabled placeholders. No provider is assumed to be installed. Credentials belong in the provider's normal OpenCode configuration or environment, never in this file.

## Orchestrate session memory

~~~powershell
.\Invoke-MemoryEngine.ps1 orchestrate --db "$env:USERPROFILE\.local\share\opencode\opencode.db" --session-id 'SESSION_ID' --token-budget 6000
~~~

The original session model is attempted first using a fork. If it fails or returns no usable text, the configured fallback chain is tried. A fallback receives the supplied evidence pack and is explicitly told that it is interpreting available summaries/evidence, not recovering the original model's private or encrypted context.

Provider calls run synchronously. --provider-timeout 0 means no process timeout; a positive value is a configured hard provider timeout. It is not a minimum observation window. Do not start duplicate runs while a provider request is active.

## Retrieve memory

~~~powershell
.\Invoke-MemoryEngine.ps1 retrieve --query 'current project decisions and next actions' --memory-dir 'memory\records' --token-budget 4000
~~~

Retrieval returns canonical records, evidence manifests, provider role and confidence. The ranking is deterministic lexical matching, not semantic/vector search. Token budget is enforced before output.

## Record human feedback

~~~powershell
.\Invoke-MemoryEngine.ps1 feedback --record-id RECORD_ID --rating useful --outcome 'matched current evidence' --note 'Reviewed by operator'
~~~

Feedback is appended to memory/feedback.jsonl. It is an evaluation signal only; no automatic memory promotion or correction occurs.

## Canonical memory fields

objective, scope_and_constraints, decisions, completed_work, current_state, blockers, next_actions, stale_or_uncertain, evidence_refs, interpretation_mode, confidence, limitations, provider/model identity and response digest.

## Authority and provenance rules

- Source files, session database records and tool/shell outputs remain evidence sources.
- Compaction summaries are historical model-authored summaries, not guaranteed current facts.
- Tool and shell excerpts are bounded observations, not complete transcripts.
- Same-model interpretation and fallback interpretation are distinct.
- A fallback model cannot claim it decrypted or recovered the original model's unavailable private context.
- Canonical memory is derived and non-authoritative. It never supersedes project instructions, source records, #Todos, or operator authorization.
- Conflicts are preserved in stale_or_uncertain or limitations; the engine must not silently reconcile them.
- Feedback is append-only and human-reviewed.


### Continuous improvement review

~~~powershell
.\Invoke-MemoryEngine.ps1 review --feedback-file 'memory\feedback.jsonl'
~~~

The review command aggregates human feedback by rating and record. It is intentionally advisory: it does not modify canonical records, alter provider priority, or delete stale memory. An operator can inspect the affected record and evidence manifest, then create a separately reviewed supersession/correction record.

## v0.3.0 historical verification note (before CLI sidecars)

Historical v0.3.0 baseline: the integrated Test-OpenCodeHeadless.ps1 suite passed 38/38 Python tests, including the 13 AI Context Gateway tests, 8 Context Orchestrator tests, 10 Memory Engine tests, and 7 OpenCode recovery tests. PowerShell parsing, module import, provider configuration parsing, Python compilation of all three gateway layers, and the existing headless invocation/lock/recovery contracts passed. This verifies local synthetic behavior; it does not establish live multi-provider failover. The starter fallback provider entries remain disabled until the operator configures models actually available in OpenCode.


# Multi-CLI Adapter Registry (v0.3.2)

OpenCode OS now uses one normalized execution contract across installed command-line agents. `cli_adapters.py` owns command construction and response normalization; `memory_engine.py` owns evidence selection, provider ordering, fallback semantics, canonicalization, caching and persistence. Adding a CLI must not change the canonical memory schema.

## Installed CLI inventory

| CLI | Detected version | Registration | Execution policy |
|---|---:|---|---|
| OpenCode | 2.2.3 | Existing/original | Fork-based JSON event extraction |
| Codex | 0.166.0 | Enabled fallback | `exec --json`, `--sandbox read-only`, isolated temporary working directory |
| Agy | 1.4.12 | Registered, disabled by default | `--print`, `--mode plan`, `--sandbox`; model/effort overrides supported |
| Cline | 3.0.74 | Registered, disabled by default | `--plan`, `--auto-approve false`, isolated temporary working directory |
| GitHub Copilot CLI | 1.0.105 | Registered, disabled by default | Interactive-only under current policy; print mode requires `--allow-all-tools`, which is prohibited |

Commands are stored as executable names (`agy`, `cline`, `copilot`) rather than machine-specific absolute paths. The runtime resolves them through the current process PATH. This keeps the provider registry portable across machines.

## Safety and activation

- Credentials remain in each CLI's native authentication store. Never put tokens in `memory-engine.json`.
- Codex is the only enabled sidecar fallback in the current starter configuration. `codex login status` reported `Logged in using ChatGPT` during this verification.
- Agy's model catalogue was fetched successfully. Its registered Claude Sonnet 4.6 entry remains disabled until an operator enables it; no Agy inference was run as part of this verification.
- Cline's version command works, but npm warned that install scripts for `cline@3.0.74` and `protobufjs@7.6.6` were not covered by `allowScripts`. Those scripts were not enabled or run. Cline remains disabled pending a deliberate package-script and authentication decision.
- Copilot's executable/version works. Authentication was not established. Its documented non-interactive mode requires `--allow-all-tools`; the adapter fails closed instead of enabling automatic tool approval.
- No adapter uses `--auto`, `--dangerously-skip-permissions`, `--allow-all-tools`, `--allow-all`, or equivalent approval bypasses.

## Common adapter contract

`run_provider(config, prompt, session_id, timeout)` returns normalized response text, CLI identity, model identity, exit status and optional event metadata. `adapter_capabilities()` exposes the registered execution contract and policy.

- OpenCode: preserves the existing fork-based session interpretation and JSON event extraction.
- Codex: passes the prompt through stdin, requests `--output-last-message`, and defaults to the read-only sandbox.
- Agy: accepts only plan mode and requires its sandbox flag; prompt is passed as a print-mode argument.
- Cline: accepts only plan mode and explicitly sets `--auto-approve false`.
- Copilot: deliberately fails closed in this non-interactive memory workflow because its print-mode contract requires automatic tool approval.

## Provider configuration

`memory-engine.json` preserves provider order. Codex is enabled; Agy, Cline and Copilot are registered but disabled. Enable a provider only after its native authentication, model selection, policy and live response contract have been verified. The OpenCode placeholder remains disabled until a concrete model is supplied.

## Verification - 2026-11-02

- Executable paths and versions resolved in the restarted Desktop Commander process for all four installed sidecars.
- Codex login status: authenticated using ChatGPT.
- Agy model catalogue retrieval succeeded and exposed Gemini 3.8 Flash, Claude Sonnet 4.6, Claude Opus 4.6 and GPT-OSS 120B choices.
- Synthetic adapter suite: 53/53 Python tests passed.
- Live Codex inference: exit 0, four JSONL events, canonical-memory-1 response, fallback_interpretation mode.
- End-to-end fallback control-flow test: injected original-provider failure, then real Codex inference; dispatch order OpenCode -> Codex; selected provider role `fallback`; canonical mode `fallback_interpretation`; derived record written only to a temporary test directory.
- The end-to-end test used synthetic evidence only. It did not read or transmit the user's live OpenCode session database.
- This establishes one successful live Codex fallback path under a simulated original-provider outage. It does not establish live Agy/Cline/Copilot inference or a real outage test against the user's original provider.

# OpenCode Headless Runner v0.2.1 — execution modes

The separately versioned v0.2.1 runner supports two explicit process modes. It does not alter the original v0.2.0 runner.

## Configuration

`config.v0.2.1.json`:

- `ExecutionMode`: `BackgroundService` (default) or `Standalone`.
- `Model`: optional OpenCode `provider/model` identifier; null leaves model selection to OpenCode.
- `Agent`: optional agent name; null leaves agent selection to OpenCode.
- `HardTimeoutSeconds` and `CancellationGraceSeconds`: bounded process controls.

CLI parameters override configuration: `-ExecutionMode`, `-Model`, and `-Agent`. Blank model/agent values preserve OpenCode's configured selection. The runner does not silently fall back to another provider or model.

## Examples

Normal background-service mode, using OpenCode's own model/agent selection:

```powershell
pwsh -NoProfile -File .\Invoke-OpenCodeHeadless-v021.ps1 -Prompt 'Your prompt'
```

Explicit standalone mode:

```powershell
pwsh -NoProfile -File .\Invoke-OpenCodeHeadless-v021.ps1 -Prompt 'Your prompt' -ExecutionMode Standalone
```

Explicit model and plan agent, while retaining the background service:

```powershell
pwsh -NoProfile -File .\Invoke-OpenCodeHeadless-v021.ps1 -Prompt 'Your prompt' -ExecutionMode BackgroundService -Model 'provider/model' -Agent plan
```

## Process contract

The runner redirects stdin/stdout/stderr, closes stdin immediately after process start, captures stdout and stderr separately, hashes each stream, and enforces the configured hard timeout/cancellation cleanup. Each run gets a unique directory and metadata record. No `--continue`, `-c`, or automatic approval flag is added.

A successful explicit-model run proves that particular model/mode path at that time; it does not prove that every configured provider/model is available or permitted by provider guardrails.

## OpenCode Headless Runner v0.2.2 — provider preflight

v0.2.2 is a separate runner version; v0.2.1 files remain unchanged.

### Preflight behavior

Before each chat run, v0.2.2 executes bounded, read-only OpenCode CLI inventory commands:

- `opencode models` — obtains the current model catalogue.
- `opencode debug agents` — obtains available agent IDs.
- `opencode auth list --format json` — obtains credential connection metadata. The runner stores provider IDs, connection types and environment-variable *names only*. It never reads, exports or stores credential values.

The runner validates an explicitly requested model and agent against the live catalogues. A requested model or agent not present in the catalogue blocks execution with exit code 4. When model or agent selection is omitted, the preflight records that OpenCode selection is deferred; it does not guess a default.

The preflight writes a JSON assessment and separate stdout/stderr evidence for each inventory command under the run directory. Every command has a configurable timeout (`PreflightTimeoutSeconds`, default 20 seconds).

### Limits

Catalogue presence is not provider acceptance. Auth inventory entries are not proof that a credential is valid, authorized for a particular model, or permitted by a workspace guardrail. Exact provider-ID matching is only an inventory correlation; a missing direct match is a warning, not proof that authentication is absent. Provider acceptance, credential validity and guardrail acceptance remain `NOT_TESTED` until a real request is made.

There is no automatic provider/model fallback and no guardrail modification. Provider errors from the real request are preserved as provider errors, not reclassified as preflight success.

### Usage

Preflight only, with an explicit model and agent:

```powershell
pwsh -NoProfile -File .\Invoke-OpenCodeHeadless-v022.ps1 -PreflightOnly -Model 'provider/model' -Agent plan
```

Preflight plus a new chat run:

```powershell
pwsh -NoProfile -File .\Invoke-OpenCodeHeadless-v022.ps1 -Prompt 'Your prompt' -Model 'provider/model' -Agent plan
```

Default model and agent selection can be inspected without sending a chat request:

```powershell
pwsh -NoProfile -File .\Invoke-OpenCodeHeadless-v022.ps1 -PreflightOnly
```

### Exit states

- `0`: preflight completed, or chat completed successfully.
- `3`: chat process failed, timed out or returned non-zero.
- `4`: explicit model or agent failed catalogue validation.
- Runner/preflight command errors fail closed and are recorded as runner errors.

### Auth-output minimization

The raw auth-list JSON is captured only in a temporary file for parsing, then removed. The retained `auth.stdout.log` contains a sanitized inventory (provider ID/name, connection types and environment-variable names only). The retained auth stderr artifact contains status, byte count and SHA-256 only. Raw credential-record identifiers and credential values are not retained in the run artifacts.

## OpenCode Session-Aware Model Recovery Coordinator v0.2.3

v0.2.3 adds a reusable, fail-closed recovery policy layer. It is isolated from the v0.2.2 runner; the v0.2.1/v0.2.2 runtime files are not modified.

### Components

- OpenCodeSessionCoordinatorV023.psm1 — failure classification, bounded retry planning, cooldown registry, model recheck gate and session-preserving CLI argument construction.
- Invoke-OpenCodeSessionCoordinator-v023.ps1 — analyzes captured stdout/stderr, records a recovery decision JSON, and updates the model cooldown registry for rate-limit assessments.
- config.v0.2.3.json — retry budget, backoff bounds, disabled warming/fallback, and session/cache preservation policy.
- Test-OpenCodeSessionCoordinator-v023.ps1 — synthetic policy tests.

### Recovery policy

- HTTP 429 with Retry-After delta-seconds or HTTP-date uses that delay, capped by MaxDelaySeconds. Without it, the planner computes bounded exponential backoff with randomized jitter.
- A transient 429 is NOT automatically replayed. The provider may have accepted the user message into session history even when generation failed; replaying the same prompt could duplicate work. The coordinator records RequiresReassessment and preserves the original session/model.
- Automatic retry is permitted only for narrowly recognized pre-dispatch transport failures (ECONNREFUSED, ENOTFOUND, EAI_AGAIN) where no provider request could have been accepted. Ambiguous network failures require reconciliation.
- A daily allowance exhaustion records a per-model cooldown. If the provider supplies a reset timestamp, the registry records it; if no reset is supplied, the model remains COOLDOWN_UNDATED and is not eligible for automatic reuse.
- After a cooldown expires, the model is RECHECK_REQUIRED, not immediately eligible. A fresh availability/preflight check is required.
- Alternate models are for NEW WORK in a separate session. The original session and its original model assignment remain preserved.
- Authentication failures stop for remediation. Unknown failures stop for inspection.
- Prompt-cache retention is never assumed. No warming is enabled; warming can consume quota and worsen rate limiting.

### Usage

Analyze a failed run and write a decision record using PowerShell 7:

    pwsh -NoProfile -File .\Invoke-OpenCodeSessionCoordinator-v023.ps1 -Model 'provider/model' -SessionId 'ses_existing' -StdOutPath '.\failed-run\stdout.log' -StdErrPath '.\failed-run\stderr.log' -ExitCode 1

Use New-OpenCodeRunArgumentListV023 from the module to construct a subsequent CLI invocation that explicitly continues a known session with --session. Do not use it to replay an ambiguous failed prompt without reconciling session history first.

### Scope and limitations

v0.2.3 is a decision/policy coordinator, not an autonomous provider retry loop. It does not itself send prompts, switch a session model, create an alternate session, poll provider reset times, or verify provider acceptance. It records a decision and provides safe argument construction for a separately authorized execution layer. Provider-specific reset headers and error text vary; classification is heuristic and must be reviewed against retained evidence. Full CLI/server integration remains a separate verification step.


## OpenCode Headless Runner v0.2.3 — minimal recovery integration

v0.2.3 runner is a separate copy of the v0.2.2 entry point. It reuses the v0.2.2 bounded-process and provider-preflight module, imports the v0.2.3 recovery coordinator, and uses a separate output root and lock. v0.2.1/v0.2.2 files remain unchanged.

### Integration behavior

- Invoke-OpenCodeHeadless-v023.ps1 accepts optional -SessionId. When supplied, it passes the explicit native session ID to opencode run --session; without it, the runner retains new-session behavior. Existing-session mode rejects explicit -Model/-Agent overrides and suppresses configured defaults so the native session keeps its original model/agent assignment.
- Failed/timed-out runs are assessed from captured stdout/stderr. The recovery decision is saved beside the run metadata.
- Rate-limit failures update the v0.2.3 cooldown registry only when an explicit model is known. If model selection is deferred, the runner records why cooldown attribution was skipped instead of inventing a model identity. A provider reset timestamp or Retry-After is retained where parsed.
- The runner never automatically replays a prompt, changes the selected model, or creates an alternate session. RetryExecuted remains false.
- Existing-session ID and model assignment are recorded for continuity. Cache retention is not assumed.
- Warming and automatic fallback remain disabled.

### Usage

New work (normal runner behavior):

    pwsh -NoProfile -File .\Invoke-OpenCodeHeadless-v023.ps1 -Prompt 'New task' -Model 'provider/model' -Agent plan

Explicit continuation of a known native session:

    pwsh -NoProfile -File .\Invoke-OpenCodeHeadless-v023.ps1 -Prompt 'Continue after reviewing session history' -SessionId 'ses_existing'

Preflight only:

    pwsh -NoProfile -File .\Invoke-OpenCodeHeadless-v023.ps1 -PreflightOnly

### Integration limits

The session ID must be supplied by the caller; this runner does not discover or infer native session IDs. The caller must reconcile whether a failed prompt was already accepted before deciding to continue. Daily reset headers are provider-specific and heuristic parsing is not proof of restored allowance. No live provider rate-limit was induced during this integration verification.
