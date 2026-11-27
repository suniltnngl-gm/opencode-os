[CmdletBinding()]
param(
    [Parameter(Mandatory=$true,Position=0)]
    [ValidateSet('file','log','sqlite','session-save','session-resume')]
    [string]$Action,
    [Parameter(ValueFromRemainingArguments=$true)]
    [string[]]$GatewayArguments
)
$ErrorActionPreference='Stop'
$python=Get-Command -Name 'python' -CommandType Application -ErrorAction Stop | Select-Object -First 1
$script=Join-Path $PSScriptRoot 'ai_context.py'
& $python.Source $script $Action @GatewayArguments
exit $LASTEXITCODE
