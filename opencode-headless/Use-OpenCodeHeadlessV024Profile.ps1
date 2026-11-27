# Dot-source this script in PowerShell 7 to enter the isolated OCOS v0.2.4 profile.
# It changes environment variables in the current PowerShell process only.
if($PSVersionTable.PSVersion.Major -lt 7){throw 'PowerShell 7+ is required.'}
$configPath=Join-Path $PSScriptRoot 'config.v0.2.4.json'
$config=Get-Content -LiteralPath $configPath -Raw -Encoding UTF8|ConvertFrom-Json
$profileRoot=[string]$config.ProfileRoot
if(-not [IO.Path]::IsPathRooted($profileRoot)){$profileRoot=Join-Path $PSScriptRoot $profileRoot}
$profileRoot=[IO.Path]::GetFullPath($profileRoot)
$env:XDG_CONFIG_HOME=Join-Path $profileRoot 'config'
$env:XDG_DATA_HOME=Join-Path $profileRoot 'data'
$env:XDG_CACHE_HOME=Join-Path $profileRoot 'cache'
$env:XDG_STATE_HOME=Join-Path $profileRoot 'state'
$env:OPENCODE_CONFIG=[string]$config.OpenCodeConfigPath
$env:OPENCODE_CONFIG_DIR=Join-Path $env:XDG_CONFIG_HOME 'opencode'
$env:OPENCODE_DB=Join-Path $env:XDG_DATA_HOME 'opencode\opencode.db'
New-Item -ItemType Directory -Path $env:XDG_CONFIG_HOME,$env:XDG_DATA_HOME,$env:XDG_CACHE_HOME,$env:XDG_STATE_HOME,$env:OPENCODE_CONFIG_DIR,(Split-Path -Parent $env:OPENCODE_DB) -Force|Out-Null
Write-Output 'OCOS v0.2.4 isolated profile is active in this PowerShell process.'
Write-Output ('Database: '+$env:OPENCODE_DB)
Write-Output 'Next: run opencode auth login interactively, then opencode models.'
Write-Output 'Do not export credentials or copy the global OpenCode database.'
opencode debug paths
