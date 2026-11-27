Set-StrictMode -Version Latest

function Invoke-BoundedProcess {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory=$true)][string]$FilePath,
        [Parameter(Mandatory=$true)][string[]]$ArgumentList,
        [Parameter(Mandatory=$true)][string]$WorkingDirectory,
        [Parameter(Mandatory=$true)][string]$StdOutPath,
        [Parameter(Mandatory=$true)][string]$StdErrPath,
        [ValidateRange(1,86400)][int]$TimeoutSeconds = 90,
        [ValidateRange(0,120)][int]$CancellationGraceSeconds = 5,
        [string]$CancelFilePath
    )
    if (-not (Test-Path -LiteralPath $FilePath -PathType Leaf)) { throw "Executable missing: $FilePath" }
    if (-not (Test-Path -LiteralPath $WorkingDirectory -PathType Container)) { throw "Working directory missing: $WorkingDirectory" }
    foreach ($p in @($StdOutPath,$StdErrPath)) {
        $parent = Split-Path -Parent $p
        if (-not (Test-Path -LiteralPath $parent -PathType Container)) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }
    }
    $psi = [Diagnostics.ProcessStartInfo]::new()
    $psi.FileName = $FilePath
    $psi.WorkingDirectory = (Resolve-Path -LiteralPath $WorkingDirectory).Path
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    foreach ($arg in $ArgumentList) { [void]$psi.ArgumentList.Add([string]$arg) }

    $outStream = [IO.File]::Open($StdOutPath,[IO.FileMode]::Create,[IO.FileAccess]::Write,[IO.FileShare]::Read)
    $errStream = [IO.File]::Open($StdErrPath,[IO.FileMode]::Create,[IO.FileAccess]::Write,[IO.FileShare]::Read)
    $proc = [Diagnostics.Process]::new()
    $proc.StartInfo = $psi
    $outTask = $null
    $errTask = $null
    $started = [DateTimeOffset]::UtcNow
    $deadline = $started.AddSeconds($TimeoutSeconds)
    $state = 'StartFailed'
    $termination = 'None'
    $exitCode = $null
    $pidValue = $null
    $gracefulRequested = $false
    $forced = $false
    try {
        if (-not $proc.Start()) { throw 'Process.Start returned false.' }
        $pidValue = $proc.Id
        $proc.StandardInput.Close()
        $state = 'Running'
        $outTask = $proc.StandardOutput.BaseStream.CopyToAsync($outStream)
        $errTask = $proc.StandardError.BaseStream.CopyToAsync($errStream)
        while (-not $proc.HasExited) {
            if ($CancelFilePath -and (Test-Path -LiteralPath $CancelFilePath -PathType Leaf)) {
                $state = 'Cancelled'; $termination = 'CancellationRequested'; break
            }
            if ([DateTimeOffset]::UtcNow -ge $deadline) {
                $state = 'TimedOut'; $termination = 'HardTimeout'; break
            }
            [void]$proc.WaitForExit(100)
        }
        if ($state -in @('TimedOut','Cancelled')) {
            try { $gracefulRequested = $proc.CloseMainWindow() } catch { $gracefulRequested = $false }
            if (-not $proc.WaitForExit($CancellationGraceSeconds * 1000)) {
                $proc.Kill($true); $forced = $true; $termination += '+ProcessTreeKill'
                if (-not $proc.WaitForExit(5000)) { throw "Owned process $pidValue did not exit after process-tree termination." }
            } else { $termination += '+GracefulExit' }
        } else {
            $proc.WaitForExit(); $state = 'Completed'; $termination = 'NaturalExit'
        }
        if ($proc.HasExited) { $exitCode = $proc.ExitCode }
        if ($outTask) { $null = $outTask.GetAwaiter().GetResult() }
        if ($errTask) { $null = $errTask.GetAwaiter().GetResult() }
    }
    finally {
        if ($pidValue -and -not $proc.HasExited) {
            try { [void]$proc.CloseMainWindow() } catch {}
            if (-not $proc.WaitForExit(([Math]::Max(1,$CancellationGraceSeconds) * 1000))) {
                try { $proc.Kill($true); $forced = $true } catch {}
                try { [void]$proc.WaitForExit(5000) } catch {}
            }
        }
        if ($outTask -and -not $outTask.IsCompleted) { try { $null = $outTask.GetAwaiter().GetResult() } catch {} }
        if ($errTask -and -not $errTask.IsCompleted) { try { $null = $errTask.GetAwaiter().GetResult() } catch {} }
        $outStream.Dispose(); $errStream.Dispose(); $proc.Dispose()
    }
    $finished = [DateTimeOffset]::UtcNow
    [pscustomobject]@{
        State=$state; ExitCode=$exitCode; ProcessId=$pidValue
        StartedAtUtc=$started.ToString('o'); DeadlineUtc=$deadline.ToString('o')
        FinishedAtUtc=$finished.ToString('o'); DurationSeconds=[Math]::Round(($finished-$started).TotalSeconds,3)
        TimeoutSeconds=$TimeoutSeconds; CancellationGraceSeconds=$CancellationGraceSeconds
        GracefulCloseAttempted=($state -in @('TimedOut','Cancelled')); GracefulCancellationRequested=$gracefulRequested; ForcedProcessTreeTermination=$forced
        Termination=$termination
        StdOutPath=$StdOutPath; StdOutBytes=(Get-Item -LiteralPath $StdOutPath).Length
        StdOutSha256=(Get-FileHash -LiteralPath $StdOutPath -Algorithm SHA256).Hash.ToLowerInvariant()
        StdErrPath=$StdErrPath; StdErrBytes=(Get-Item -LiteralPath $StdErrPath).Length
        StdErrSha256=(Get-FileHash -LiteralPath $StdErrPath -Algorithm SHA256).Hash.ToLowerInvariant()
    }
}

function New-OpenCodeRunArgumentList {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory=$true)][ValidateSet('BackgroundService','Standalone')][string]$Mode,
        [Parameter(Mandatory=$true)][ValidateNotNullOrEmpty()][string]$Prompt,
        [string]$Model,
        [string]$Agent
    )
    $arguments = [Collections.Generic.List[string]]::new()
    if ($Mode -eq 'Standalone') { $arguments.Add('--standalone') }
    $arguments.Add('run')
    if (-not [string]::IsNullOrWhiteSpace($Model)) {
        $arguments.Add('--model'); $arguments.Add($Model)
    }
    if (-not [string]::IsNullOrWhiteSpace($Agent)) {
        $arguments.Add('--agent'); $arguments.Add($Agent)
    }
    $arguments.Add($Prompt)
    return $arguments.ToArray()
}

function New-OpenCodePreflightAssessment {
    [CmdletBinding()]
    param(
        [string]$Model,
        [string]$Agent,
        [string[]]$AvailableModels = @(),
        [string[]]$AvailableAgents = @(),
        [string[]]$AuthProviderIds = @()
    )
    $modelStatus = 'MODEL_SELECTION_DEFERRED'
    $providerId = $null
    $authStatus = 'NOT_ASSESSED'
    if (-not [string]::IsNullOrWhiteSpace($Model)) {
        $parts = $Model.Split('/',2)
        if ($parts.Count -eq 2) { $providerId = $parts[0] }
        if ($AvailableModels -contains $Model) { $modelStatus = 'AVAILABLE_IN_CATALOGUE' }
        else { $modelStatus = 'NOT_IN_CATALOGUE' }
        if ($providerId) {
            if ($AuthProviderIds -contains $providerId) { $authStatus = 'DIRECT_AUTH_PROVIDER_ENTRY' }
            else { $authStatus = 'NO_DIRECT_AUTH_PROVIDER_MATCH' }
        } else { $authStatus = 'MODEL_PROVIDER_UNRESOLVED' }
    }
    $agentStatus = 'AGENT_SELECTION_DEFERRED'
    if (-not [string]::IsNullOrWhiteSpace($Agent)) {
        if ($AvailableAgents -contains $Agent) { $agentStatus = 'AVAILABLE' }
        else { $agentStatus = 'NOT_FOUND' }
    }
    $blockers = [Collections.Generic.List[string]]::new()
    if ($modelStatus -eq 'NOT_IN_CATALOGUE') { $blockers.Add('REQUESTED_MODEL_NOT_IN_CATALOGUE') }
    if ($agentStatus -eq 'NOT_FOUND') { $blockers.Add('REQUESTED_AGENT_NOT_FOUND') }
    $warnings = [Collections.Generic.List[string]]::new()
    if ($modelStatus -eq 'MODEL_SELECTION_DEFERRED') { $warnings.Add('OpenCode will select the model; exact selection cannot be preflight-verified.') }
    if ($agentStatus -eq 'AGENT_SELECTION_DEFERRED') { $warnings.Add('OpenCode will select the agent; exact selection cannot be preflight-verified.') }
    if ($authStatus -eq 'NO_DIRECT_AUTH_PROVIDER_MATCH') { $warnings.Add('No auth provider ID exactly matches the model provider ID; an auth alias or other credential source may apply.') }
    [pscustomobject]@{
        Schema='opencode-provider-preflight-1'
        CanProceed=($blockers.Count -eq 0)
        Model=$Model
        ModelStatus=$modelStatus
        ProviderId=$providerId
        Agent=$Agent
        AgentStatus=$agentStatus
        AuthProviderStatus=$authStatus
        AvailableModelCount=$AvailableModels.Count
        AvailableAgentIds=@($AvailableAgents)
        AuthProviderIds=@($AuthProviderIds)
        ProviderAcceptance='NOT_TESTED'
        GuardrailAcceptance='NOT_TESTED'
        CredentialValidity='NOT_TESTED'
        Blockers=@($blockers)
        Warnings=@($warnings)
    }
}

Export-ModuleMember -Function Invoke-BoundedProcess, New-OpenCodeRunArgumentList, New-OpenCodePreflightAssessment
