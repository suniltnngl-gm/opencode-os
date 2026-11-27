[CmdletBinding()]
param(
    [Parameter(Mandatory=$true,Position=0)]
    [ValidateSet('pack','session')]
    [string]$Action,
    [Parameter(ValueFromRemainingArguments=$true)]
    [string[]]$OrchestratorArguments
)
$ErrorActionPreference='Stop'
$python=Get-Command -Name 'python' -CommandType Application -ErrorAction Stop | Select-Object -First 1
$script=Join-Path $PSScriptRoot 'context_orchestrator.py'
& $python.Source $script $Action @OrchestratorArguments
exit $LASTEXITCODE
