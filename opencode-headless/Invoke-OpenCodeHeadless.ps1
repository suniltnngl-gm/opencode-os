[CmdletBinding()]
param(
    [Parameter(Mandatory=$true, Position=0)][ValidateNotNullOrEmpty()][string]$Prompt,
    [string]$WorkingDirectory,
    [string]$ConfigPath = (Join-Path $PSScriptRoot 'config.json')
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'OpenCodeHeadless.psd1') -Force
$invokeParameters = @{ Prompt=$Prompt; ConfigPath=$ConfigPath }
if (-not [string]::IsNullOrWhiteSpace($WorkingDirectory)) { $invokeParameters.WorkingDirectory=$WorkingDirectory }
$result = Invoke-OpenCodeHeadless @invokeParameters
$result | Format-List
if ($null -ne $result.ExitCode -and $result.ExitCode -ne 0) { exit [int]$result.ExitCode }
