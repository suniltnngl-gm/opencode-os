# OCOS-HEADLESS-004 — Live Handoff and Recovery Workflow

Version: 0.1.0
Date: 2026-11-03
Status: PARTIAL / VERIFIED EXECUTION EVIDENCE / FAILED TASK VERIFICATION

## 1. Intent and authorization

A new AETHER Todo was created and explicitly authorized for:
execute:ocos-headless-004-live-e2e-handoff

- Todo: 986dbd96-691c-479c-adf9-65f5a2870216
- Task: 1318fdb2-52ae-56ef-9453-195cf873ac6c
- Logical Session: 3eaee5fa-69f0-50b9-91bb-90425d816ede
- Attempt: 6958eb79-2f45-5b19-a519-a5a477bb5e4d

AETHER pre-state was backed up before ledger mutations. Both the AETHER SQLite database and isolated OpenCode profile database passed SQLite integrity checks in the pre-state backup.

## 2. Execution configuration

- Runner: OpenCode Headless v0.2.4.
- Provider route: console-openrouter.
- Model: console-openrouter/openrouter/free.
- Agent: ocos-readonly-audit.
- Working directory: C:\Users\Public\projects\opencode-os.
- Profile root: runs-v0.2.4-profile.
- Output root: runs-v0.2.4\OCOS-HEADLESS-004.
- Hard timeout: 90 seconds.
- Prompt retention: false.
- Task policy: read-only.
- Ollama Cloud: excluded.

The isolated profile was reused to retain its existing OpenCode Console authentication. Global OpenCode config and global OpenCode database were not used or modified.

## 3. Preflight

Run 20261103-132420-744 completed as PreflightCompleted.

- Storage isolation: verified.
- Database path: exact isolated profile database.
- Model: AVAILABLE_IN_CATALOGUE.
- Agent: AVAILABLE.
- PreflightCanProceed: true.
- Provider/guardrail acceptance remained NOT_TESTED until the actual request.

The preflight did not send a model request.

## 4. Live execution

Run 20261103-132521-387 completed naturally.

- Process exit code: 0.
- Duration: 65.716 seconds.
- Native session: ses_e5f97ea6affeoZX4MQFwAEKUQV.
- Session identity: CAPTURED.
- Session mode: NewSession.
- stdout SHA-256: e1d989191a524a69413f22a704f338eaadd87cce01b82f591f059fa832b7b650.
- stderr SHA-256: e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855.
- Storage isolation: verified.

The OpenCode native session row was independently found in the isolated SQLite database. It matched the expected project directory, agent, provider and model. Six session-message rows were present; database integrity was ok.

## 5. Scope deviation and disposition

The requested task was immediate-child inventory only. The JSONL trace records two tool calls to glob with pattern "*"; the second included hidden=true. The glob tool recursively enumerated nested paths, including node_modules. The tool output was truncated at 100 results.

This violated the task's explicit no-recursion boundary. The agent did not use shell, read, edit, write, or MCP tools in the recorded trace. No file contents were read and no workspace mutation was observed.

Disposition:
- Runner process: succeeded.
- AETHER Attempt: succeeded with process exit code 0.
- Independent task verification: failed.
- AETHER Task: failed.
- Todo: remains ready.
- No automatic retry or continuation.

The failure is retained as evidence. It is not reclassified as a pass because the provider request itself completed successfully.

## 6. Corrective policy

The original agent config allowed glob. A new OCOS-004-specific config was created and selected in config.v0.2.4.json.

Effective policy was inspected using opencode --standalone debug agents under the same isolated profile:
- wildcard deny: present.
- list allow: present.
- glob deny: present.
- glob allow: absent.

The policy test passed. The corrected configuration was used for Retry 2, but the active tool catalog did not expose a usable list tool; the inventory remained NOT_OBSERVED.

## 7. Native session recovery

A second runner invocation used:
- -SessionId ses_e5f97ea6affeoZX4MQFwAEKUQV
- -PreflightOnly

Run 20261103-133044-497 returned PreflightCompleted and EXISTING_SESSION_CONFIRMED. The isolated database path matched; the current project directory matched; PromptLength was zero. No continuation prompt was sent.

The OCOS-003 coordinator returned:
CONTINUATION_CANDIDATE_REQUIRES_OPERATOR_APPROVAL

Both execution_authorized and execution_performed were false. The native session was not resumed.

## 8. AETHER recovery assessment

The read-only AETHER RecoveryCoordinator assessment reports:
- NATIVE_SESSION_RECONCILIATION_REQUIRED.
- FRESH_ATTEMPT_ELIGIBILITY for the failed Task.

The first disposition is due to the attached native-session reference not itself proving liveness or resumability. The later provider session-list preflight confirms the native ID exists in the isolated database, but does not prove that a continuation is safe or authorize one.

No recovery decision was recorded. No new attempt was started.

## 9. Reusable lessons

1. Prompt instructions alone are not an enforcement boundary.
2. Deny recursive tools at the effective permission layer when scope requires immediate-child-only inspection.
3. Test effective agent permissions with debug agents before any provider request.
4. Separate runner exit success from task-level verification.
5. Correlate the prestarted AETHER Attempt with the completed OpenCode Run using immutable evidence.
6. Confirm native-session persistence separately from session resumability.
7. Recovery assessment is not authorization to retry or resume.

## 10. Next authorized frontier

A future live retry requires an explicit operator decision and a new Task Attempt under the existing ready Todo or a new scoped Todo. It must use the corrected list-only policy and one fresh native session. The prior failed verification, Run ID and native session remain immutable evidence.


## 11. Retry 2 — corrected policy, missing listing capability

A new operator-authorized attempt was started after a fresh pre-state backup.

- Retry pre-state backup: backups/pre-OCOS-HEADLESS-004-retry-20261103
- AETHER database backup SHA-256: 413d29130ae9f36e230fbbae32d5aa948857ccb3ea4b41964abd5070539d1b89
- Isolated OpenCode database backup SHA-256: 14c1a71422ad2626aa028fc5ff7e6ac6217f7cbe86318a98e18ad3f02bf6e1e3
- Target repository HEAD before retry: 30c9b27c91ba79659f13a751a0d6ee5bbbafcbe4
- Target repository branch: master; upstream origin/master; branch ahead 2, behind 0; no working-tree changes reported.
- Prior native session was detached from the logical session after its presence probe. It was not resumed.
- New AETHER Attempt: 73eec9a1-4718-438d-811b-6007a8883f4f.

Run 20261103-135254-481 completed preflight successfully:
- Storage isolation verified.
- Model available in catalogue.
- Agent available.
- Provider/guardrail acceptance remained NOT_TESTED until live request.

Run 20261103-135340-281 completed:
- Exit code 0; duration 11.562 seconds.
- Native session: ses_e5f7de219ffeJfHizoMWWJmjpF.
- Storage isolation verified; native session identity captured.
- JSONL trace contained one tool call: skill with input id=list. It failed with Unable to load skill list.
- Agent returned NOT_OBSERVED for directories, files and git-root visibility.
- No list, glob, grep, read, bash, browser, MCP or network tool call was recorded.
- The inventory was not performed. No recursive scope violation was observed.

AETHER disposition:
- Attempt status: succeeded at process level.
- Task status: awaiting_verification.
- Verification verdict: inconclusive.
- Todo remains ready and authorized.
- New native session was attached for correlation, then detached because no continuation was planned.
- AETHER continuity: valid; 97 events; SQLite integrity ok.
- RecoveryCoordinator: OPERATOR_DECISION_REQUIRED due to the inconclusive attempt.

Important implementation finding:
The agent permission rule allowing action list did not make a list tool available in the active OpenCode tool catalog. The model interpreted list as a skill lookup and received a tool error. Tool permission and tool availability are separate conditions.

Do not retry by enabling glob, grep, read, or shell broadly. The next engineering step is to provide a dedicated, isolated custom tool that performs a single non-recursive directory enumeration using a direct directory-entry API, with no file-content access and no recursive traversal. Verify the tool catalog and permission boundary before any provider request. A further live request requires a new operator authorization.
