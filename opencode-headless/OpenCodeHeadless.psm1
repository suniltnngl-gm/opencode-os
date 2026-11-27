Set-StrictMode -Version Latest
$script:ModuleRoot = Split-Path -Parent $PSCommandPath
Import-Module (Join-Path $script:ModuleRoot 'OpenCodeSessionRecovery.psm1') -Force -DisableNameChecking

function Get-OpenCodeHeadlessConfig {
    [CmdletBinding()]
    param([string]$ConfigPath = (Join-Path $script:ModuleRoot 'config.json'))
    if (-not [System.IO.Path]::IsPathRooted($ConfigPath)) { $ConfigPath = Join-Path $script:ModuleRoot $ConfigPath }
    if (-not (Test-Path -LiteralPath $ConfigPath -PathType Leaf)) { throw "Configuration file not found: $ConfigPath" }
    $config = Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ([string]::IsNullOrWhiteSpace([string]$config.OpenCodeCommand)) { throw 'Config OpenCodeCommand must not be empty.' }
    if ([string]::IsNullOrWhiteSpace([string]$config.WorkingDirectory)) { throw 'Config WorkingDirectory must not be empty.' }
    [pscustomobject]@{
        OpenCodeCommand=[string]$config.OpenCodeCommand
        WorkingDirectory=[string]$config.WorkingDirectory
        OutputRoot=[string]$config.OutputRoot
        ContinueSession=[bool]$config.ContinueSession
        RecoveryEnabled=if ($null -eq $config.RecoveryEnabled) { $true } else { [bool]$config.RecoveryEnabled }
        PythonCommand=if ([string]::IsNullOrWhiteSpace([string]$config.PythonCommand)) { 'python' } else { [string]$config.PythonCommand }
        OpenCodeDataDirectory=[string]$config.OpenCodeDataDirectory
        OpenCodeDebugLog=[string]$config.OpenCodeDebugLog
        MinimumObservationSeconds=if ($null -eq $config.MinimumObservationSeconds) { 300 } else { [int]$config.MinimumObservationSeconds }
    }
}

function Invoke-OpenCodeHeadless {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory=$true)][ValidateNotNullOrEmpty()][string]$Prompt,
        [string]$WorkingDirectory,
        [string]$ConfigPath=(Join-Path $script:ModuleRoot 'config.json')
    )
    $config = Get-OpenCodeHeadlessConfig -ConfigPath $ConfigPath
    if (-not $config.ContinueSession) { throw 'This runner requires ContinueSession=true; new-session execution is unsupported.' }
    if ([string]::IsNullOrWhiteSpace($WorkingDirectory)) { $WorkingDirectory=$config.WorkingDirectory }
    if (-not [System.IO.Path]::IsPathRooted($WorkingDirectory)) { $WorkingDirectory=Join-Path $script:ModuleRoot $WorkingDirectory }
    if (-not (Test-Path -LiteralPath $WorkingDirectory -PathType Container)) { throw "Working directory does not exist: $WorkingDirectory" }
    $workingPath=(Resolve-Path -LiteralPath $WorkingDirectory).Path
    $command = Get-Command -Name $config.OpenCodeCommand -CommandType Application -ErrorAction Stop | Select-Object -First 1
    $executable = $command.Source
    $outputRoot = $config.OutputRoot
    if ([string]::IsNullOrWhiteSpace($outputRoot)) { $outputRoot='runs' }
    if (-not [System.IO.Path]::IsPathRooted($outputRoot)) { $outputRoot=Join-Path $script:ModuleRoot $outputRoot }
    New-Item -ItemType Directory -Path $outputRoot -Force | Out-Null
    $lockPath=Join-Path $outputRoot '.opencode-headless.lock'
    $lockStream=$null
    try {
        $lockStream=[System.IO.File]::Open($lockPath,[System.IO.FileMode]::CreateNew,[System.IO.FileAccess]::Write,[System.IO.FileShare]::None)
        $lockInfo="PID=$PID"+[Environment]::NewLine+"StartedAt=$((Get-Date).ToString('o'))"+[Environment]::NewLine+"WorkingDirectory=$workingPath"
        $lockBytes=[Text.Encoding]::UTF8.GetBytes($lockInfo)
        $lockStream.Write($lockBytes,0,$lockBytes.Length)
        $lockStream.Flush()
    } catch { if ($null -ne $lockStream) { $lockStream.Dispose() }; throw "Another headless run may be active. Lock exists: $lockPath. Reconcile process ownership before removing it." }
    $runId = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
    $runDirectory = Join-Path $outputRoot $runId
    New-Item -ItemType Directory -Path $runDirectory -Force | Out-Null
    $logPath = Join-Path $runDirectory 'combined-output.log'
    $metadataPath = Join-Path $runDirectory 'run-metadata.json'
    $snapshotPath = Join-Path $runDirectory 'session-snapshot.json'
    $responsePath = Join-Path $runDirectory 'recovered-response.md'
    $startedAt = Get-Date
    $stopwatch = [System.Diagnostics.Stopwatch]::StartNew()
    $exitCode = $null
    $runState = 'Running'
    $failure = $null
    $recoveryStatus = if ($config.RecoveryEnabled) { 'SnapshotPending' } else { 'Disabled' }
    $recoveryResult = $null
    $recoveryError = $null
    $snapshotCreated = $false
    $metadata = $null
    $promptHash = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($Prompt))).ToLowerInvariant()
    $dataDirectory=$config.OpenCodeDataDirectory
    if ([string]::IsNullOrWhiteSpace($dataDirectory)) { $dataDirectory=Join-Path $env:USERPROFILE '.local\share\opencode' }
    $debugLogPath=$config.OpenCodeDebugLog
    if ([string]::IsNullOrWhiteSpace($debugLogPath)) { $debugLogPath=Join-Path $dataDirectory 'log\opencode.log' }
    try {
        if ($config.RecoveryEnabled) {
            try {
                $null=New-OpenCodeSessionSnapshot -WorkingDirectory $workingPath -SnapshotPath $snapshotPath -PythonCommand $config.PythonCommand -DataDirectory $dataDirectory
                $snapshotCreated=$true
                $recoveryStatus='SnapshotCaptured'
            } catch { $recoveryStatus='SnapshotFailed'; $recoveryError=$_.Exception.Message }
        }
        @(
            "OpenCode headless run: $runId",
            "Started: $($startedAt.ToString('o'))",
            "Executable: $executable",
            "Working directory: $workingPath",
            'Invocation: opencode run -c [prompt omitted]',
            'Continuation: -c (alias of --continue)',
            'Capture: stdout and stderr redirected directly to this file',
            'Wait policy: synchronous; no hard timeout; minimum observation window is advisory only',
            'Recovery: prompt-correlated debug log + OpenCode SQLite read-only session reconciliation',
            '--- OpenCode output begins ---'
        ) | Set-Content -LiteralPath $logPath -Encoding UTF8
        $metadata = [ordered]@{
            SchemaVersion=2; RunnerVersion='0.2.0'; RunId=$runId; State=$runState
            ProcessState=$runState; RecoveryStatus=$recoveryStatus
            StartedAt=$startedAt.ToString('o'); FinishedAt=$null; DurationSeconds=$null
            MinimumObservationSeconds=$config.MinimumObservationSeconds; HardTimeoutSeconds=$null
            Executable=$executable; WorkingDirectory=$workingPath
            Invocation='opencode run -c'; ContinueFlagLongForm='--continue'
            PromptStored=$false; PromptLength=$Prompt.Length; PromptSha256=$promptHash
            ExitCode=$null; Failure=$null; OutputLog=$logPath
            OpenCodeDatabase=(Join-Path $dataDirectory 'opencode.db'); OpenCodeDebugLog=$debugLogPath
            SessionSnapshot=$snapshotPath; SessionSnapshotCaptured=$snapshotCreated
            RecoveredResponse=$null; RecoveryResult=$null; RecoveryError=$recoveryError
        }
        $metadata | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $metadataPath -Encoding UTF8
        $previousLocation = Get-Location
        try {
            Set-Location -LiteralPath $workingPath
            & $executable run -c $Prompt *>> $logPath
            $exitCode = $LASTEXITCODE
            if ($null -eq $exitCode) { $exitCode = 0 }
            $runState = if ($exitCode -eq 0) { 'Completed' } else { 'Failed' }
        } finally { Set-Location -LiteralPath $previousLocation }
        $processFinishedAt=Get-Date
        if ($config.RecoveryEnabled -and $snapshotCreated) {
            try {
                $recoveryResult=Resolve-OpenCodeSessionResponse -WorkingDirectory $workingPath -SnapshotPath $snapshotPath -StartedAt $startedAt -FinishedAt $processFinishedAt -OutputPath $responsePath -PromptSha256 $promptHash -DebugLogPath $debugLogPath -PythonCommand $config.PythonCommand -DataDirectory $dataDirectory
                $recoveryStatus=[string]$recoveryResult.status
            } catch { $recoveryStatus='RecoveryError'; $recoveryError=$_.Exception.Message }
        } elseif ($config.RecoveryEnabled -and -not $snapshotCreated) { $recoveryStatus='Unavailable' }
        $metadata.State=$runState
        $metadata.ProcessState=$runState
        $metadata.RecoveryStatus=$recoveryStatus
        $metadata.RecoveryResult=$recoveryResult
        $metadata.RecoveryError=$recoveryError
        if ($recoveryStatus -eq 'recovered') { $metadata.RecoveredResponse=$responsePath }
    }
    catch {
        $failure=$_.Exception.Message
        $runState='RunnerError'
        Add-Content -LiteralPath $logPath -Value ([Environment]::NewLine + "RUNNER ERROR: $failure") -Encoding UTF8
        throw
    }
    finally {
        $stopwatch.Stop()
        $finishedAt = Get-Date
        if ($null -ne $metadata) {
            $metadata.State=$runState
            $metadata.ProcessState=$runState
            $metadata.RecoveryStatus=$recoveryStatus
            $metadata.FinishedAt=$finishedAt.ToString('o')
            $metadata.DurationSeconds=[math]::Round($stopwatch.Elapsed.TotalSeconds,3)
            $metadata.ExitCode=$exitCode
            $metadata.Failure=$failure
            $metadata.RecoveryResult=$recoveryResult
            $metadata.RecoveryError=$recoveryError
            $metadata | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $metadataPath -Encoding UTF8
        }
        if (Test-Path -LiteralPath $logPath) {
            Add-Content -LiteralPath $logPath -Value ([Environment]::NewLine + "--- OpenCode process finished: state=$runState exitCode=$exitCode recovery=$recoveryStatus durationSeconds=$([math]::Round($stopwatch.Elapsed.TotalSeconds,3)) ---") -Encoding UTF8
        }
        if ($null -ne $lockStream) { $lockStream.Dispose() }
        if (Test-Path -LiteralPath $lockPath) { Remove-Item -LiteralPath $lockPath -Force -ErrorAction SilentlyContinue }
    }
    [pscustomobject]@{
        RunId=$runId; State=$runState; ExitCode=$exitCode
        RecoveryStatus=$recoveryStatus; RecoveredResponse=if ($recoveryStatus -eq 'recovered') { $responsePath } else { $null }
        DurationSeconds=[math]::Round($stopwatch.Elapsed.TotalSeconds,3)
        LogPath=$logPath; MetadataPath=$metadataPath; WorkingDirectory=$workingPath
    }
}

Export-ModuleMember -Function Get-OpenCodeHeadlessConfig, Invoke-OpenCodeHeadless
