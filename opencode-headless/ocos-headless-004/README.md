# OCOS-HEADLESS-004 — Live Handoff and Recovery

Status: PARTIAL — live execution and AETHER correlation completed; task-level verification failed due to a read-only scope violation.

## Objective

Exercise one bounded OpenCode v0.2.4 task end to end: authorized AETHER intent, Task and logical Session, bounded provider execution, native-session capture, evidence validation, AETHER ingestion, independent verification, and read-only recovery.

## Result

- Provider route: console-openrouter/openrouter/free.
- Runner: OpenCode Headless v0.2.4.
- Working directory: C:\Users\Public\projects\opencode-os.
- Run ID: 20261103-132521-387.
- Native session: ses_e5f97ea6affeoZX4MQFwAEKUQV.
- Runner exit: 0; session identity captured; isolated database verified.
- AETHER Task: failed verification, not passed.
- Reason: agent invoked glob pattern * twice. OpenCode glob recursively enumerated paths beneath the workspace, contrary to the immediate-children-only boundary. Results included nested node_modules paths. No file contents were read and no workspace mutation was observed.
- Native session was confirmed present by a later preflight-only session-list check. No continuation prompt was sent.

## Corrective control

The OCOS-004-specific agent config now explicitly denies glob and allows list only. The effective policy test confirms:
- list allow
- glob deny
- no glob allow
- wildcard deny

The corrected policy was used for Retry 2. The agent avoided recursive tools, but the required inventory remained NOT_OBSERVED because the active tool catalog did not expose a usable list tool.

## AETHER tracking

- Todo: 986dbd96-691c-479c-adf9-65f5a2870216
- Task: 1318fdb2-52ae-56ef-9453-195cf873ac6c
- Attempt 1: 6958eb79-2f45-5b19-a519-a5a477bb5e4d (failed verification)
- Attempt 2: 73eec9a1-4718-438d-811b-6007a8883f4f (inconclusive)
- Logical Session: 3eaee5fa-69f0-50b9-91bb-90425d816ede

The first runner attempt succeeded at the process level; its task verification failed because recursive glob violated scope. The initial recovery assessment did not itself authorize a retry or continuation. Retry 2 was later separately operator-authorized; it completed at process level but remains inconclusive because the list capability was unavailable. The Todo remains ready and the Task awaits a new disposition.

## Quick checks

~~~powershell
pwsh -NoProfile -File .\scripts\Test-ReadOnlyAgentPolicy.ps1
python .\scripts\Reconcile-OCOS004-Run.py
python .\scripts\Assess-OCOS004-NativeSession.py
~~~

Read docs/WORKFLOW.md and tracking/verification.json before any further execution.

## Safety

No global OpenCode config/database was modified. The existing isolated authenticated profile was reused; its pre-state database and AETHER database were backed up before this milestone. No Ollama Cloud route, automatic retry, fallback, model switch, prompt replay, or native session continuation was used.


## Retry 2 — 2026-11-03

A second fresh-session request used the corrected OCOS-004 agent configuration. OpenCode CLI v2.2.3 did not expose a usable list tool in the active tool catalog. The model attempted skill with id=list, received Unable to load skill list, and returned NOT_OBSERVED. No filesystem, recursive search, content-reading, shell, MCP, or network tool was invoked.

- Run: 20261103-135340-281
- Native session: ses_e5f7de219ffeJfHizoMWWJmjpF
- Process exit: 0
- AETHER Attempt: succeeded at process level
- Task verification: inconclusive
- Native session: persisted, then detached from the logical session; not resumed
- AETHER continuity: valid, 97 events

This retry did not complete the inventory. It did avoid the prior recursive-scope violation. A future request requires a dedicated non-recursive directory-listing tool installed in the isolated profile and a new operator authorization.
