[CmdletBinding()]
param(
    [Parameter(Mandatory=$true,Position=0)]
    [ValidateSet('orchestrate','retrieve','feedback')]
    [string]$Action,
    [Parameter(ValueFromRemainingArguments=$true)]
    [string[]]$EngineArguments
)
$ErrorActionPreference='Stop'
$python=Get-Command -Name 'python' -CommandType Application -ErrorAction Stop | Select-Object -First 1
$script=Join-Path $PSScriptRoot 'memory_engine.py'
& $python.Source $script $Action @EngineArguments
exit $LASTEXITCODE
