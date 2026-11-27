[CmdletBinding()]
param(
    [Parameter(Position=0)][string]$Prompt,
    [string]$WorkingDirectory,
    [string]$ConfigPath,
    [ValidateSet('BackgroundService','Standalone')][string]$ExecutionMode,
    [string]$Model,
    [string]$Agent,
    [string]$SessionId,
    [switch]$PreflightOnly,
    [ValidateRange(1,86400)][int]$HardTimeoutSeconds = 0
)
if ($PSVersionTable.PSVersion.Major -lt 7) {
    [Console]::Error.WriteLine('OpenCode Headless v0.2.3 requires PowerShell 7.0 or later. Re-run with: pwsh -NoProfile -File .\Invoke-OpenCodeHeadless-v023.ps1')
    exit 2
}
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'OpenCodeHeadlessV022.psm1') -Force
Import-Module (Join-Path $PSScriptRoot 'OpenCodeSessionCoordinatorV023.psm1') -Force
if ([string]::IsNullOrWhiteSpace($ConfigPath)) { $ConfigPath = Join-Path $PSScriptRoot 'config.v0.2.3-runner.json' }
$config = Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
if ([string]::IsNullOrWhiteSpace($WorkingDirectory)) { $WorkingDirectory = [string]$config.WorkingDirectory }
if (-not [IO.Path]::IsPathRooted($WorkingDirectory)) { $WorkingDirectory = Join-Path $PSScriptRoot $WorkingDirectory }
$workingPath = (Resolve-Path -LiteralPath $WorkingDirectory -ErrorAction Stop).Path
$outputRoot = [string]$config.OutputRoot
if ([string]::IsNullOrWhiteSpace($outputRoot)) { $outputRoot = 'runs-v0.2.3-runner' }
if (-not [IO.Path]::IsPathRooted($outputRoot)) { $outputRoot = Join-Path $PSScriptRoot $outputRoot }
New-Item -ItemType Directory -Path $outputRoot -Force | Out-Null
$timeout = if ($HardTimeoutSeconds -gt 0) { $HardTimeoutSeconds } else { [int]$config.HardTimeoutSeconds }
$grace = [int]$config.CancellationGraceSeconds
$preflightTimeout = if ([int]$config.PreflightTimeoutSeconds -gt 0) { [int]$config.PreflightTimeoutSeconds } else { 20 }
if ($preflightTimeout -lt 1 -or $preflightTimeout -gt 120) { throw 'PreflightTimeoutSeconds must be between 1 and 120.' }
if ([string]::IsNullOrWhiteSpace($ExecutionMode)) { $ExecutionMode = [string]$config.ExecutionMode }
if ([string]::IsNullOrWhiteSpace($ExecutionMode)) { $ExecutionMode = 'BackgroundService' }
if ($ExecutionMode -notin @('BackgroundService','Standalone')) { throw "Unsupported ExecutionMode: $ExecutionMode" }
if ([string]::IsNullOrWhiteSpace($Model)) { $Model = [string]$config.Model }
if ([string]::IsNullOrWhiteSpace($Agent)) { $Agent = [string]$config.Agent }
if (-not [string]::IsNullOrWhiteSpace($SessionId)) {
    if ($PSBoundParameters.ContainsKey('Model') -and -not [string]::IsNullOrWhiteSpace($Model)) { throw 'Do not override Model while continuing an existing native session; omit -Model to preserve its assignment.' }
    if ($PSBoundParameters.ContainsKey('Agent') -and -not [string]::IsNullOrWhiteSpace($Agent)) { throw 'Do not override Agent while continuing an existing native session; omit -Agent to preserve its assignment.' }
    $Model = $null
    $Agent = $null
}
if ($timeout -lt 1 -or $timeout -gt 86400) { throw 'HardTimeoutSeconds must be between 1 and 86400.' }
if ($grace -lt 0 -or $grace -gt 120) { throw 'CancellationGraceSeconds must be between 0 and 120.' }
$lockPath = Join-Path $outputRoot '.opencode-headless-v023.lock'
$lock = $null
try { $lock = [IO.File]::Open($lockPath,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None) }
catch { throw "v0.2.3 runner lock exists; reconcile owner before retrying: $lockPath" }
$runId = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
$runDir = Join-Path $outputRoot $runId
New-Item -ItemType Directory -Path $runDir -Force | Out-Null
$stdoutPath = Join-Path $runDir 'stdout.log'
$stderrPath = Join-Path $runDir 'stderr.log'
$combinedPath = Join-Path $runDir 'combined-output.log'
$metadataPath = Join-Path $runDir 'run-metadata.json'
$cancelPath = Join-Path $runDir 'cancel.request'
$started = [DateTimeOffset]::UtcNow
$metadata = [ordered]@{
    SchemaVersion=1; RunnerVersion='0.2.3'; RunId=$runId; State='Running'
    StartedAtUtc=$started.ToString('o'); WorkingDirectory=$workingPath
    ExecutionMode=$ExecutionMode; Model=$Model; Agent=$Agent
    SessionMode=$(if([string]::IsNullOrWhiteSpace($SessionId)){'NewSession'}else{'ExistingSession'}); NativeSessionId=$SessionId; SessionSelectionSource=$(if([string]::IsNullOrWhiteSpace($SessionId)){'RunnerSelection'}else{'NativeSession'}); PromptStored=$false; PromptLength=$Prompt.Length
    PromptSha256=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($Prompt))).ToLowerInvariant()
    HardTimeoutSeconds=$timeout; CancellationGraceSeconds=$grace
    StdOutPath=$stdoutPath; StdErrPath=$stderrPath; CombinedOutputPath=$combinedPath
}
try {
    $command = Get-Command -Name ([string]$config.OpenCodeCommand) -CommandType Application -ErrorAction Stop | Select-Object -First 1
    $exe = $command.Source
    if ([IO.Path]::GetExtension($exe) -ieq '.cmd') {
        $shim = Get-Content -LiteralPath $exe -Raw
        $match = [regex]::Match($shim,'@"(?<target>[^"]+\.exe)"')
        if (-not $match.Success) { throw "Cannot resolve native executable from command shim: $exe" }
        $target = $match.Groups['target'].Value.Replace('%~dp0',((Split-Path -Parent $exe) + '\'))
        $exe = [IO.Path]::GetFullPath([Environment]::ExpandEnvironmentVariables($target))
    }
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw "OpenCode executable not found: $exe" }
    $metadata.Executable = $exe
    $metadata.Invocation = if ($ExecutionMode -eq 'Standalone') { 'opencode --standalone run [--session] [--model] [--agent] <prompt>' } else { 'opencode run [--session] [--model] [--agent] <prompt>' }
    $metadata | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $metadataPath -Encoding UTF8

    if (-not $PreflightOnly -and [string]::IsNullOrWhiteSpace($Prompt)) { throw 'Prompt is required unless -PreflightOnly is specified.' }
    $preflightDir = Join-Path $runDir 'preflight'
    New-Item -ItemType Directory -Path $preflightDir -Force | Out-Null
    $prefixArgs = if ($ExecutionMode -eq 'Standalone') { @('--standalone') } else { @() }
    $modelsOut = Join-Path $preflightDir 'models.stdout.log'
    $modelsErr = Join-Path $preflightDir 'models.stderr.log'
    $agentsOut = Join-Path $preflightDir 'agents.stdout.log'
    $agentsErr = Join-Path $preflightDir 'agents.stderr.log'
    $authOut = Join-Path $preflightDir 'auth.stdout.log'
    $authErr = Join-Path $preflightDir 'auth.stderr.log'
    $authRawOut = Join-Path $preflightDir 'auth.raw.stdout.tmp'
    $authRawErr = Join-Path $preflightDir 'auth.raw.stderr.tmp'
    $modelsResult = Invoke-BoundedProcess -FilePath $exe -ArgumentList (@($prefixArgs) + @('models')) -WorkingDirectory $workingPath -StdOutPath $modelsOut -StdErrPath $modelsErr -TimeoutSeconds $preflightTimeout -CancellationGraceSeconds 2
    $agentsResult = Invoke-BoundedProcess -FilePath $exe -ArgumentList (@($prefixArgs) + @('debug','agents')) -WorkingDirectory $workingPath -StdOutPath $agentsOut -StdErrPath $agentsErr -TimeoutSeconds $preflightTimeout -CancellationGraceSeconds 2
    $authResult = Invoke-BoundedProcess -FilePath $exe -ArgumentList (@($prefixArgs) + @('auth','list','--format','json')) -WorkingDirectory $workingPath -StdOutPath $authRawOut -StdErrPath $authRawErr -TimeoutSeconds $preflightTimeout -CancellationGraceSeconds 2
    foreach ($check in @(@{Name='models';Result=$modelsResult},@{Name='agents';Result=$agentsResult},@{Name='auth';Result=$authResult})) {
        if ($check.Result.State -ne 'Completed' -or $check.Result.ExitCode -ne 0) { throw "OpenCode preflight command failed: $($check.Name), state=$($check.Result.State), exit=$($check.Result.ExitCode)" }
    }
    $availableModels = @(Get-Content -LiteralPath $modelsOut | ForEach-Object { ([string]$_).Trim() } | Where-Object { $_ -match '^[A-Za-z0-9_.-]+/.+$' })
    $agentData = Get-Content -LiteralPath $agentsOut -Raw | ConvertFrom-Json
    $availableAgents = @($agentData | ForEach-Object { [string]$_.id } | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
    $authData = Get-Content -LiteralPath $authRawOut -Raw | ConvertFrom-Json
    $authProviderIds = @($authData | ForEach-Object { [string]$_.id } | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
    $authInventory = @($authData | ForEach-Object {
        [pscustomobject]@{
            ProviderId=[string]$_.id
            ProviderName=[string]$_.name
            ConnectionTypes=@($_.connections | ForEach-Object { [string]$_.type } | Select-Object -Unique)
            EnvironmentVariableNames=@($_.connections | Where-Object { $_.type -eq 'env' } | ForEach-Object { [string]$_.name })
        }
    })
    $authSafeJson = ConvertTo-Json -InputObject $authInventory -Depth 6
    Set-Content -LiteralPath $authOut -Value $authSafeJson -Encoding UTF8
    $authSanitizedSha256 = (Get-FileHash -LiteralPath $authOut -Algorithm SHA256).Hash.ToLowerInvariant()
    $authErrorSummary = [ordered]@{
        State=$authResult.State
        ExitCode=$authResult.ExitCode
        StdErrBytes=$authResult.StdErrBytes
        StdErrSha256=$authResult.StdErrSha256
    }
    $authErrorSummary | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $authErr -Encoding UTF8
    Remove-Item -LiteralPath $authRawOut,$authRawErr -Force -ErrorAction SilentlyContinue
    $assessment = New-OpenCodePreflightAssessment -Model $Model -Agent $Agent -AvailableModels $availableModels -AvailableAgents $availableAgents -AuthProviderIds $authProviderIds
    $preflightRecord = [ordered]@{
        Schema='opencode-provider-preflight-record-1'
        RecordedAtUtc=[DateTimeOffset]::UtcNow.ToString('o')
        ExecutionMode=$ExecutionMode
        Assessment=$assessment
        AuthInventory=$authInventory
        Checks=[ordered]@{
            ModelCatalogue=[ordered]@{State=$modelsResult.State;ExitCode=$modelsResult.ExitCode;Count=$availableModels.Count;StdOutSha256=$modelsResult.StdOutSha256;StdErrSha256=$modelsResult.StdErrSha256}
            AgentCatalogue=[ordered]@{State=$agentsResult.State;ExitCode=$agentsResult.ExitCode;Ids=$availableAgents;StdOutSha256=$agentsResult.StdOutSha256;StdErrSha256=$agentsResult.StdErrSha256}
            AuthInventory=[ordered]@{State=$authResult.State;ExitCode=$authResult.ExitCode;ProviderIds=$authProviderIds;RawStdOutSha256=$authResult.StdOutSha256;SanitizedStdOutSha256=$authSanitizedSha256;StdErrBytes=$authResult.StdErrBytes;StdErrSha256=$authResult.StdErrSha256}
        }
    }
    $preflightPath = Join-Path $preflightDir 'preflight-assessment.json'
    $preflightRecord | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $preflightPath -Encoding UTF8
    $metadata.PreflightPath = $preflightPath
    $metadata.PreflightCanProceed = $assessment.CanProceed
    $metadata.PreflightModelStatus = $assessment.ModelStatus
    $metadata.PreflightAgentStatus = $assessment.AgentStatus
    $metadata | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $metadataPath -Encoding UTF8
    if (-not $assessment.CanProceed) {
        $metadata.State = 'PreflightBlocked'
        $metadata.FinishedAtUtc = [DateTimeOffset]::UtcNow.ToString('o')
        $metadata | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $metadataPath -Encoding UTF8
        [pscustomobject]@{RunId=$runId;State='PreflightBlocked';PreflightPath=$preflightPath;Blockers=($assessment.Blockers -join ',')} | Format-List
        exit 4
    }
    if ($PreflightOnly) {
        $metadata.State = 'PreflightCompleted'
        $metadata.FinishedAtUtc = [DateTimeOffset]::UtcNow.ToString('o')
        $metadata | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $metadataPath -Encoding UTF8
        [pscustomobject]@{RunId=$runId;State='PreflightCompleted';PreflightPath=$preflightPath;ModelStatus=$assessment.ModelStatus;AgentStatus=$assessment.AgentStatus;AuthProviderStatus=$assessment.AuthProviderStatus;ProviderAcceptance='NOT_TESTED'} | Format-List
        exit 0
    }

    $arguments = New-OpenCodeRunArgumentListV023 -Mode $ExecutionMode -Prompt $Prompt -Model $Model -Agent $Agent -SessionId $SessionId
    $result = Invoke-BoundedProcess -FilePath $exe -ArgumentList $arguments -WorkingDirectory $workingPath -StdOutPath $stdoutPath -StdErrPath $stderrPath -TimeoutSeconds $timeout -CancellationGraceSeconds $grace -CancelFilePath $cancelPath
    $metadata.State = $result.State
    $metadata.Process = $result
    $metadata.FinishedAtUtc = $result.FinishedAtUtc
    $metadata.DurationSeconds = $result.DurationSeconds
    $metadata.ExitCode = $result.ExitCode
    $metadata.StdOutSha256 = $result.StdOutSha256
    $metadata.StdErrSha256 = $result.StdErrSha256
    $recoveryDecision = $null
    if ($result.State -ne 'Completed' -or $result.ExitCode -ne 0) {
        $observedExitCode = if ($null -eq $result.ExitCode) { 1 } else { [int]$result.ExitCode }
        $failureAssessment = Get-OpenCodeFailureAssessmentV023 -StdOut (Get-Content -LiteralPath $stdoutPath -Raw) -StdErr (Get-Content -LiteralPath $stderrPath -Raw) -ExitCode $observedExitCode
        $retryPlan = Get-OpenCodeRetryPlanV023 -Assessment $failureAssessment -Attempt 1 -MaxRetries ([int]$config.MaxRetries) -BaseDelaySeconds ([int]$config.BaseDelaySeconds) -MaxDelaySeconds ([int]$config.MaxDelaySeconds) -JitterFraction ([double]$config.JitterFraction)
        $cooldownUpdated = $false
        $cooldownSkippedReason = $null
        if ($failureAssessment.Kind -in @('DAILY_ALLOWANCE_EXHAUSTED','TRANSIENT_RATE_LIMIT')) {
            if ([string]::IsNullOrWhiteSpace($Model)) {
                $cooldownSkippedReason = 'MODEL_SELECTION_DEFERRED; cannot safely attribute cooldown to a model.'
            } else {
                $cooldownPath = [string]$config.CooldownRegistryPath
                if (-not [IO.Path]::IsPathRooted($cooldownPath)) { $cooldownPath = Join-Path $PSScriptRoot $cooldownPath }
                $null = Set-OpenCodeModelCooldownV023 -Path $cooldownPath -Model $Model -Assessment $failureAssessment -SessionId $SessionId
                $cooldownUpdated = $true
            }
        }
        $recoveryDecision = [ordered]@{
            Schema='opencode-session-recovery-decision-v023'
            RecordedAtUtc=[DateTimeOffset]::UtcNow.ToString('o')
            RunnerVersion='0.2.3'
            RunId=$runId
            ProcessState=$result.State
            Model=$Model
            OriginalSessionId=$SessionId
            SessionMode=$metadata.SessionMode
            Assessment=$failureAssessment
            RetryPlan=$retryPlan
            CooldownRegistryUpdated=$cooldownUpdated
            CooldownSkippedReason=$cooldownSkippedReason
            OriginalSessionDisposition='PRESERVE'
            OriginalModelDisposition='PRESERVE'
            AlternateSessionPolicy='NEW_WORK_ONLY'
            ProviderCacheRetention='NOT_ASSUMED'
            RetryExecuted=$false
        }
        $recoveryPath = Join-Path $runDir 'recovery-decision.json'
        $recoveryDecision | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $recoveryPath -Encoding UTF8
        $metadata.RecoveryDecisionPath = $recoveryPath
        $metadata.RecoveryKind = $failureAssessment.Kind
        $metadata.AutomaticRetryPermittedByPolicy = $retryPlan.AutomaticRetryAllowed
        $metadata.RetryExecuted = $false
        $metadata.CooldownRegistryUpdated = $cooldownUpdated
    }
    $combined = '=== STDOUT ===' + [Environment]::NewLine + (Get-Content -LiteralPath $stdoutPath -Raw) + [Environment]::NewLine + '=== STDERR ===' + [Environment]::NewLine + (Get-Content -LiteralPath $stderrPath -Raw)
    Set-Content -LiteralPath $combinedPath -Value $combined -Encoding UTF8
    $metadata.CombinedOutputSha256 = (Get-FileHash -LiteralPath $combinedPath -Algorithm SHA256).Hash.ToLowerInvariant()
    $metadata | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $metadataPath -Encoding UTF8
    [pscustomobject]@{ RunId=$runId; State=$result.State; ExitCode=$result.ExitCode; DurationSeconds=$result.DurationSeconds; StdOutPath=$stdoutPath; StdErrPath=$stderrPath; MetadataPath=$metadataPath } | Format-List
    if ($result.State -ne 'Completed' -or $result.ExitCode -ne 0) { exit 3 }
}
catch {
    $metadata.State = 'RunnerError'
    $metadata.Error = $_.Exception.Message
    $metadata.FinishedAtUtc = [DateTimeOffset]::UtcNow.ToString('o')
    $metadata | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $metadataPath -Encoding UTF8
    throw
}
finally {
    if ($null -ne $lock) { $lock.Dispose() }
    if (Test-Path -LiteralPath $lockPath) { Remove-Item -LiteralPath $lockPath -Force -ErrorAction SilentlyContinue }
}

