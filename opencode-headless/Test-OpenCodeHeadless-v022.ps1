$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if ($PSVersionTable.PSVersion.Major -lt 7) { throw 'Test suite requires PowerShell 7.' }
$root = $PSScriptRoot
$modulePath = Join-Path $root 'OpenCodeHeadlessV022.psm1'
$entryPath = Join-Path $root 'Invoke-OpenCodeHeadless-v022.ps1'
$tokens = $null; $errors = $null
[System.Management.Automation.Language.Parser]::ParseFile($entryPath,[ref]$tokens,[ref]$errors) | Out-Null
if ($errors.Count) { throw ($errors -join '; ') }
[System.Management.Automation.Language.Parser]::ParseFile($modulePath,[ref]$tokens,[ref]$errors) | Out-Null
if ($errors.Count) { throw ($errors -join '; ') }
Import-Module $modulePath -Force
Write-Output 'PARSE PASS: v0.2.2 entry and module'
Write-Output 'MODULE IMPORT PASS'

$testRoot = Join-Path $root 'runs-v0.2.2-test'
New-Item -ItemType Directory -Path $testRoot -Force | Out-Null
$stdout = Join-Path $testRoot 'stream.stdout.log'
$stderr = Join-Path $testRoot 'stream.stderr.log'
$streamResult = Invoke-BoundedProcess -FilePath $env:ComSpec -ArgumentList @('/d','/c','echo STDOUT_MARKER & echo STDERR_MARKER 1>&2') -WorkingDirectory $testRoot -StdOutPath $stdout -StdErrPath $stderr -TimeoutSeconds 10 -CancellationGraceSeconds 1
$outText = Get-Content -LiteralPath $stdout -Raw
$errText = Get-Content -LiteralPath $stderr -Raw
if ($streamResult.State -ne 'Completed' -or $streamResult.ExitCode -ne 0) { throw 'Stream fixture process did not complete successfully.' }
if ($outText -notmatch 'STDOUT_MARKER' -or $outText -match 'STDERR_MARKER') { throw 'stdout isolation assertion failed.' }
if ($errText -notmatch 'STDERR_MARKER' -or $errText -match 'STDOUT_MARKER') { throw 'stderr isolation assertion failed.' }
if ((Get-FileHash $stdout -Algorithm SHA256).Hash.ToLowerInvariant() -ne $streamResult.StdOutSha256) { throw 'stdout SHA-256 mismatch.' }
if ((Get-FileHash $stderr -Algorithm SHA256).Hash.ToLowerInvariant() -ne $streamResult.StdErrSha256) { throw 'stderr SHA-256 mismatch.' }
Write-Output ('STREAM CAPTURE PASS: stdout=' + $streamResult.StdOutBytes + ' bytes; stderr=' + $streamResult.StdErrBytes + ' bytes; independent hashes match')

$stdinOut = Join-Path $testRoot 'stdin-eof.stdout.log'
$stdinErr = Join-Path $testRoot 'stdin-eof.stderr.log'
$pwshExe = (Get-Command pwsh -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$stdinResult = Invoke-BoundedProcess -FilePath $pwshExe -ArgumentList @('-NoProfile','-Command','[Console]::Out.Write([Console]::In.ReadToEnd().Length)') -WorkingDirectory $testRoot -StdOutPath $stdinOut -StdErrPath $stdinErr -TimeoutSeconds 5 -CancellationGraceSeconds 1
$stdinText = Get-Content -LiteralPath $stdinOut -Raw
if ($stdinResult.State -ne 'Completed' -or $stdinResult.ExitCode -ne 0 -or $stdinText -ne '0') { throw 'stdin EOF contract assertion failed.' }
Write-Output 'STDIN EOF PASS: child received immediate EOF and exited'

$serviceArgs = @(New-OpenCodeRunArgumentList -Mode BackgroundService -Prompt 'service prompt')
if (($serviceArgs -join '|') -ne 'run|service prompt') { throw 'BackgroundService argument contract failed.' }
$standaloneArgs = @(New-OpenCodeRunArgumentList -Mode Standalone -Prompt 'standalone prompt' -Model 'provider/model-id' -Agent 'plan')
if (($standaloneArgs -join '|') -ne '--standalone|run|--model|provider/model-id|--agent|plan|standalone prompt') { throw 'Standalone argument contract failed.' }
$overrideArgs = @(New-OpenCodeRunArgumentList -Mode BackgroundService -Prompt 'override prompt' -Model 'provider/other-model' -Agent 'build')
if (($overrideArgs -join '|') -ne 'run|--model|provider/other-model|--agent|build|override prompt') { throw 'Model/agent override argument contract failed.' }
Write-Output 'ARGUMENT CONTRACT PASS: service default, standalone mode, model and agent overrides'

$config = Get-Content -LiteralPath (Join-Path $root 'config.v0.2.2.json') -Raw | ConvertFrom-Json
if ($config.ExecutionMode -ne 'BackgroundService' -or $null -ne $config.Model -or $null -ne $config.Agent) { throw 'Default configuration compatibility assertion failed.' }
if ($config.PreflightTimeoutSeconds -ne 20) { throw 'Preflight timeout default assertion failed.' }
Write-Output 'CONFIG DEFAULT PASS: background service retained; model/agent remain unset'
$preflightGood = New-OpenCodePreflightAssessment -Model 'console-nvidia/nvidia/nemotron-3.5-lightning-30b-a3b' -Agent 'plan' -AvailableModels @('console-nvidia/nvidia/nemotron-3.5-lightning-30b-a3b') -AvailableAgents @('plan','build') -AuthProviderIds @('opencode')
if (-not $preflightGood.CanProceed -or $preflightGood.ModelStatus -ne 'AVAILABLE_IN_CATALOGUE' -or $preflightGood.AgentStatus -ne 'AVAILABLE') { throw 'Known model/agent preflight assertion failed.' }
if ($preflightGood.ProviderAcceptance -ne 'NOT_TESTED' -or $preflightGood.GuardrailAcceptance -ne 'NOT_TESTED' -or $preflightGood.CredentialValidity -ne 'NOT_TESTED') { throw 'Preflight overclaimed provider acceptance or credential validity.' }
if ($preflightGood.AuthProviderStatus -ne 'NO_DIRECT_AUTH_PROVIDER_MATCH') { throw 'Provider auth correlation contract failed.' }
$preflightMissingModel = New-OpenCodePreflightAssessment -Model 'missing-provider/missing-model' -AvailableModels @('console-nvidia/model-a')
if ($preflightMissingModel.CanProceed -or $preflightMissingModel.ModelStatus -ne 'NOT_IN_CATALOGUE') { throw 'Missing model was not blocked.' }
$preflightMissingAgent = New-OpenCodePreflightAssessment -Agent 'not-an-agent' -AvailableAgents @('plan')
if ($preflightMissingAgent.CanProceed -or $preflightMissingAgent.AgentStatus -ne 'NOT_FOUND') { throw 'Missing agent was not blocked.' }
$preflightDeferred = New-OpenCodePreflightAssessment -AvailableModels @('console-nvidia/model-a') -AvailableAgents @('plan')
if (-not $preflightDeferred.CanProceed -or $preflightDeferred.ModelStatus -ne 'MODEL_SELECTION_DEFERRED') { throw 'Deferred default model selection contract failed.' }
Write-Output 'PREFLIGHT CONTRACT PASS: catalogue match, missing model/agent fail-closed, deferred selection and no provider-acceptance overclaim'

$timeoutOut = Join-Path $testRoot 'timeout.stdout.log'
$timeoutErr = Join-Path $testRoot 'timeout.stderr.log'
$timeoutResult = Invoke-BoundedProcess -FilePath $env:ComSpec -ArgumentList @('/d','/c','ping -n 30 127.0.0.1 > nul') -WorkingDirectory $testRoot -StdOutPath $timeoutOut -StdErrPath $timeoutErr -TimeoutSeconds 2 -CancellationGraceSeconds 1
if ($timeoutResult.State -ne 'TimedOut') { throw ('Expected TimedOut, got ' + $timeoutResult.State) }
if (-not $timeoutResult.GracefulCloseAttempted) { throw 'Expected graceful-close attempt on timeout.' }
if (-not $timeoutResult.ForcedProcessTreeTermination) { throw 'Expected process-tree termination fallback for console fixture.' }
if (Get-Process -Id $timeoutResult.ProcessId -ErrorAction SilentlyContinue) { throw 'Timed-out process remains alive.' }
if ($timeoutResult.DurationSeconds -gt 10) { throw 'Timeout exceeded bounded tolerance.' }
Write-Output ('TIMEOUT/CLEANUP PASS: elapsed=' + $timeoutResult.DurationSeconds + 's; termination=' + $timeoutResult.Termination)

$cancelOut = Join-Path $testRoot 'cancel.stdout.log'
$cancelErr = Join-Path $testRoot 'cancel.stderr.log'
$cancelFile = Join-Path $testRoot 'cancel.request'
$cancelJob = Start-Job -ArgumentList $cancelFile -ScriptBlock { param($p) Start-Sleep -Seconds 1; Set-Content -LiteralPath $p -Value 'cancel' }
$cancelResult = Invoke-BoundedProcess -FilePath $env:ComSpec -ArgumentList @('/d','/c','ping -n 30 127.0.0.1 > nul') -WorkingDirectory $testRoot -StdOutPath $cancelOut -StdErrPath $cancelErr -TimeoutSeconds 15 -CancellationGraceSeconds 1 -CancelFilePath $cancelFile
Wait-Job $cancelJob -Timeout 5 | Out-Null
Remove-Job $cancelJob -Force
if ($cancelResult.State -ne 'Cancelled') { throw ('Expected Cancelled, got ' + $cancelResult.State) }
if (-not $cancelResult.GracefulCloseAttempted) { throw 'Expected graceful-close attempt on cancellation.' }
if (Get-Process -Id $cancelResult.ProcessId -ErrorAction SilentlyContinue) { throw 'Cancelled process remains alive.' }
Write-Output ('CANCELLATION PASS: elapsed=' + $cancelResult.DurationSeconds + 's; termination=' + $cancelResult.Termination)

$entryGuard = & powershell.exe -NoProfile -File $entryPath -Prompt 'must not run' 2>&1
$guardExit = $LASTEXITCODE
if ($guardExit -ne 2 -or (($entryGuard | Out-String) -notmatch 'requires PowerShell 7')) { throw 'Windows PowerShell 5.1 entry guard did not fail closed with exit 2.' }
Write-Output 'ENTRY GUARD PASS: Windows PowerShell 5.1 refused before module import'
Write-Output ('POWERSHELL VERSION: ' + $PSVersionTable.PSVersion)
Write-Output 'ALL V0.2.2 SYNTHETIC DIAGNOSTIC TESTS PASSED'
