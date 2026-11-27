[CmdletBinding()]
param(
    [Parameter(Mandatory=$true,Position=0)][ValidateNotNullOrEmpty()][string]$Prompt,
    [string]$WorkingDirectory,
    [string]$ConfigPath,
    [ValidateSet('BackgroundService','Standalone')][string]$ExecutionMode,
    [string]$Model,
    [string]$Agent,
    [ValidateRange(1,86400)][int]$HardTimeoutSeconds = 0
)
if ($PSVersionTable.PSVersion.Major -lt 7) {
    [Console]::Error.WriteLine('OpenCode Headless v0.2.1 requires PowerShell 7.0 or later. Re-run with: pwsh -NoProfile -File .\Invoke-OpenCodeHeadless-v021.ps1')
    exit 2
}
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'OpenCodeHeadlessV021.psm1') -Force
if ([string]::IsNullOrWhiteSpace($ConfigPath)) { $ConfigPath = Join-Path $PSScriptRoot 'config.v0.2.1.json' }
$config = Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
if ([string]::IsNullOrWhiteSpace($WorkingDirectory)) { $WorkingDirectory = [string]$config.WorkingDirectory }
if (-not [IO.Path]::IsPathRooted($WorkingDirectory)) { $WorkingDirectory = Join-Path $PSScriptRoot $WorkingDirectory }
$workingPath = (Resolve-Path -LiteralPath $WorkingDirectory -ErrorAction Stop).Path
$outputRoot = [string]$config.OutputRoot
if ([string]::IsNullOrWhiteSpace($outputRoot)) { $outputRoot = 'runs-v0.2.1' }
if (-not [IO.Path]::IsPathRooted($outputRoot)) { $outputRoot = Join-Path $PSScriptRoot $outputRoot }
New-Item -ItemType Directory -Path $outputRoot -Force | Out-Null
$timeout = if ($HardTimeoutSeconds -gt 0) { $HardTimeoutSeconds } else { [int]$config.HardTimeoutSeconds }
$grace = [int]$config.CancellationGraceSeconds
if ([string]::IsNullOrWhiteSpace($ExecutionMode)) { $ExecutionMode = [string]$config.ExecutionMode }
if ([string]::IsNullOrWhiteSpace($ExecutionMode)) { $ExecutionMode = 'BackgroundService' }
if ($ExecutionMode -notin @('BackgroundService','Standalone')) { throw "Unsupported ExecutionMode: $ExecutionMode" }
if ([string]::IsNullOrWhiteSpace($Model)) { $Model = [string]$config.Model }
if ([string]::IsNullOrWhiteSpace($Agent)) { $Agent = [string]$config.Agent }
if ($timeout -lt 1 -or $timeout -gt 86400) { throw 'HardTimeoutSeconds must be between 1 and 86400.' }
if ($grace -lt 0 -or $grace -gt 120) { throw 'CancellationGraceSeconds must be between 0 and 120.' }
$lockPath = Join-Path $outputRoot '.opencode-headless-v021.lock'
$lock = $null
try { $lock = [IO.File]::Open($lockPath,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None) }
catch { throw "v0.2.1 runner lock exists; reconcile owner before retrying: $lockPath" }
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
    SchemaVersion=1; RunnerVersion='0.2.1'; RunId=$runId; State='Running'
    StartedAtUtc=$started.ToString('o'); WorkingDirectory=$workingPath
    ExecutionMode=$ExecutionMode; Model=$Model; Agent=$Agent
    SessionMode='NewSession'; PromptStored=$false; PromptLength=$Prompt.Length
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
    $metadata.Invocation = if ($ExecutionMode -eq 'Standalone') { 'opencode --standalone run [--model] [--agent] <prompt>' } else { 'opencode run [--model] [--agent] <prompt>' }
    $metadata | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $metadataPath -Encoding UTF8
    $arguments = New-OpenCodeRunArgumentList -Mode $ExecutionMode -Prompt $Prompt -Model $Model -Agent $Agent
    $result = Invoke-BoundedProcess -FilePath $exe -ArgumentList $arguments -WorkingDirectory $workingPath -StdOutPath $stdoutPath -StdErrPath $stderrPath -TimeoutSeconds $timeout -CancellationGraceSeconds $grace -CancelFilePath $cancelPath
    $metadata.State = $result.State
    $metadata.Process = $result
    $metadata.FinishedAtUtc = $result.FinishedAtUtc
    $metadata.DurationSeconds = $result.DurationSeconds
    $metadata.ExitCode = $result.ExitCode
    $metadata.StdOutSha256 = $result.StdOutSha256
    $metadata.StdErrSha256 = $result.StdErrSha256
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
