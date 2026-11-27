$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if ($PSVersionTable.PSVersion.Major -lt 7) { throw 'PowerShell 7 or later is required.' }
$root = $PSScriptRoot
$files = @('Invoke-OpenCodeHeadless.ps1','OpenCodeHeadless.psm1','OpenCodeSessionRecovery.psm1','Invoke-AIContext.ps1','Invoke-ContextOrchestrator.ps1','Invoke-MemoryEngine.ps1')
foreach ($name in $files) {
    $tokens = $null
    $parseErrors = $null
    [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $root $name), [ref]$tokens, [ref]$parseErrors) | Out-Null
    if ($parseErrors.Count -gt 0) { throw ($name + ': ' + ($parseErrors -join '; ')) }
    Write-Output ('PARSE PASS: ' + $name)
}
$moduleText = Get-Content -LiteralPath (Join-Path $root 'OpenCodeHeadless.psm1') -Raw
if ($moduleText -notmatch '&\s+\$executable\s+run\s+-c\s+\$Prompt') { throw 'Invocation contract violation: expected opencode run -c <prompt>.' }
if ($moduleText -notmatch '\*>>\s*\$logPath') { throw 'Capture contract violation: expected combined output redirection directly to the log.' }
if ($moduleText -notmatch 'CreateNew') { throw 'Concurrent-run lock contract missing.' }
if ($moduleText -notmatch 'MinimumObservationSeconds') { throw 'Minimum observation metadata missing.' }
if ($moduleText -match '--auto') { throw 'Forbidden --auto flag found.' }
$recoveryText = Get-Content -LiteralPath (Join-Path $root 'opencode_recovery.py') -Raw
foreach ($pattern in @('mode=ro','PRAGMA query_only=ON','idle_outcome','finish','response_sha256','ambiguous','cli starting','prompt_sha256')) {
    if ($recoveryText -notmatch [regex]::Escape($pattern)) { throw "Recovery contract missing: $pattern" }
}
Write-Output 'INVOCATION PASS: opencode run -c'
Write-Output 'CAPTURE PASS: stdout/stderr combined directly into log'
Write-Output 'LOCK PASS: concurrent invocation fails closed'
Write-Output 'RECOVERY PASS: prompt-correlated debug log + SQLite read-only session reconciliation'
$manifest = Test-ModuleManifest (Join-Path $root 'OpenCodeHeadless.psd1')
if ($manifest.Version -ne [version]'0.2.0') { throw "Unexpected manifest version: $($manifest.Version)" }
Import-Module (Join-Path $root 'OpenCodeHeadless.psd1') -Force
Write-Output 'MODULE IMPORT PASS'
$memoryConfig = Get-Content -LiteralPath (Join-Path $root 'memory-engine.json') -Raw | ConvertFrom-Json
if ($memoryConfig.schema -ne 1 -or -not $memoryConfig.providers) { throw 'Memory engine provider config invalid.' }
$codexProvider = @($memoryConfig.providers | Where-Object { $_.cli -eq 'codex' -and $_.enabled -eq $true -and $_.sandbox -eq 'read-only' })
if ($codexProvider.Count -ne 1) { throw 'Expected exactly one enabled read-only Codex sidecar provider.' }
$codex = Get-Command -Name 'codex' -CommandType Application -ErrorAction Stop | Select-Object -First 1
$codexVersion = (& $codex.Source --version 2>&1 | Out-String).Trim()
if ($LASTEXITCODE -ne 0 -or $codexVersion -notmatch '^codex-cli\s+') { throw 'Codex CLI sidecar version check failed.' }
Write-Output ('CODEX SIDECAR PASS: ' + $codexVersion)
Write-Output 'MEMORY PROVIDER CONFIG PASS'
$config = Get-OpenCodeHeadlessConfig
if (-not $config.ContinueSession) { throw 'ContinueSession must be true.' }
if (-not $config.RecoveryEnabled) { throw 'RecoveryEnabled must be true.' }
if ($config.MinimumObservationSeconds -ne 300) { throw 'MinimumObservationSeconds must be 300.' }
if ($config.WorkingDirectory -ne '..') { throw 'Unexpected default WorkingDirectory.' }
if ($config.OutputRoot -ne 'runs') { throw 'Unexpected OutputRoot.' }
Write-Output ('CONFIG LOAD PASS: ' + ($config | ConvertTo-Json -Compress))
$python = Get-Command -Name $config.PythonCommand -CommandType Application -ErrorAction Stop | Select-Object -First 1
$compileTargets = @((Join-Path $root 'ai_context.py'), (Join-Path $root 'context_orchestrator.py'), (Join-Path $root 'memory_engine.py'), (Join-Path $root 'cli_adapters.py'))
$compileResult = @(& $python.Source -m py_compile @compileTargets 2>&1)
if ($LASTEXITCODE -ne 0) { throw ("Context Gateway Python compilation failed:" + [Environment]::NewLine + ($compileResult -join [Environment]::NewLine)) }
Write-Output 'PYTHON COMPILE PASS: ai_context.py + context_orchestrator.py + memory_engine.py + cli_adapters.py'
$testResult = @(& $python.Source -m unittest discover -s (Join-Path $root 'tests') -p 'test_*.py' -v 2>&1)
if ($LASTEXITCODE -ne 0) { throw ("Python recovery tests failed:" + [Environment]::NewLine + ($testResult -join [Environment]::NewLine)) }
$testResult | ForEach-Object { Write-Output $_ }
Write-Output ('PYTHON VERSION: ' + (& $python.Source --version 2>&1))
Write-Output ('POWERSHELL VERSION: ' + $PSVersionTable.PSVersion)
Write-Output 'ALL STATIC AND SYNTHETIC RECOVERY TESTS PASSED'
