Set-StrictMode -Version Latest

function Get-OpenCodeRecoveryDatabase {
    [CmdletBinding()]
    param([string]$DataDirectory = (Join-Path $env:USERPROFILE '.local\share\opencode'))
    $database = Join-Path $DataDirectory 'opencode.db'
    if (-not (Test-Path -LiteralPath $database -PathType Leaf)) { throw "OpenCode database not found: $database" }
    return $database
}

function Invoke-OpenCodeRecoveryPython {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory=$true)][string]$PythonCommand,
        [Parameter(Mandatory=$true)][string]$ScriptPath,
        [Parameter(Mandatory=$true)][string[]]$Arguments
    )
    $python = Get-Command -Name $PythonCommand -CommandType Application -ErrorAction Stop | Select-Object -First 1
    $output = @(& $python.Source $ScriptPath @Arguments 2>&1)
    $code = $LASTEXITCODE
    $text = ($output | ForEach-Object { [string]$_ }) -join [Environment]::NewLine
    if ($code -ne 0) { throw "OpenCode recovery helper failed (exit=$code): $text" }
    try { return ($text | ConvertFrom-Json -ErrorAction Stop) }
    catch { throw "OpenCode recovery helper returned invalid JSON: $text" }
}

function New-OpenCodeSessionSnapshot {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory=$true)][string]$WorkingDirectory,
        [Parameter(Mandatory=$true)][string]$SnapshotPath,
        [string]$PythonCommand='python',
        [string]$DataDirectory=(Join-Path $env:USERPROFILE '.local\share\opencode')
    )
    $database = Get-OpenCodeRecoveryDatabase -DataDirectory $DataDirectory
    $scriptPath = Join-Path $PSScriptRoot 'opencode_recovery.py'
    if (-not (Test-Path -LiteralPath $scriptPath -PathType Leaf)) { throw "Recovery helper not found: $scriptPath" }
    $result = Invoke-OpenCodeRecoveryPython -PythonCommand $PythonCommand -ScriptPath $scriptPath -Arguments @('snapshot','--db',$database,'--cwd',$WorkingDirectory)
    $result | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $SnapshotPath -Encoding UTF8
    [pscustomobject]@{ Database=$database; SnapshotPath=$SnapshotPath; SessionCount=@($result.sessions).Count; CapturedAt=$result.captured_at }
}

function Resolve-OpenCodeSessionResponse {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory=$true)][string]$WorkingDirectory,
        [Parameter(Mandatory=$true)][string]$SnapshotPath,
        [Parameter(Mandatory=$true)][datetime]$StartedAt,
        [Parameter(Mandatory=$true)][datetime]$FinishedAt,
        [Parameter(Mandatory=$true)][string]$OutputPath,
        [Parameter(Mandatory=$true)][string]$PromptSha256,
        [Parameter(Mandatory=$true)][string]$DebugLogPath,
        [string]$PythonCommand='python',
        [string]$DataDirectory=(Join-Path $env:USERPROFILE '.local\share\opencode')
    )
    $database = Get-OpenCodeRecoveryDatabase -DataDirectory $DataDirectory
    $scriptPath = Join-Path $PSScriptRoot 'opencode_recovery.py'
    $result = Invoke-OpenCodeRecoveryPython -PythonCommand $PythonCommand -ScriptPath $scriptPath -Arguments @(
        'recover','--db',$database,'--cwd',$WorkingDirectory,'--snapshot',$SnapshotPath,
        '--started',$StartedAt.ToUniversalTime().ToString('o'),
        '--finished',$FinishedAt.ToUniversalTime().ToString('o'),
        '--output',$OutputPath,'--debug-log',$DebugLogPath,'--prompt-sha256',$PromptSha256
    )
    return $result
}

Export-ModuleMember -Function Get-OpenCodeRecoveryDatabase, New-OpenCodeSessionSnapshot, Resolve-OpenCodeSessionResponse
