$ErrorActionPreference = 'Stop'
$root = 'C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless'
$profile = Join-Path $root 'runs-v0.2.4-profile'
$env:XDG_CONFIG_HOME = Join-Path $profile 'config'
$env:XDG_DATA_HOME = Join-Path $profile 'data'
$env:XDG_CACHE_HOME = Join-Path $profile 'cache'
$env:XDG_STATE_HOME = Join-Path $profile 'state'
$env:OPENCODE_CONFIG = Join-Path $root 'ocos-headless-004\opencode.readonly-list-only.json'
$env:OPENCODE_CONFIG_DIR = Join-Path $env:XDG_CONFIG_HOME 'opencode'
$env:OPENCODE_DB = Join-Path $env:XDG_DATA_HOME 'opencode\opencode.db'
$raw = & opencode --standalone debug agents
if ($LASTEXITCODE -ne 0) { throw "DEBUG_AGENTS_FAILED:$LASTEXITCODE" }
$agents = ($raw -join [Environment]::NewLine) | ConvertFrom-Json
$agent = @($agents | Where-Object { $_.id -ceq 'ocos-readonly-audit' }) | Select-Object -First 1
if ($null -eq $agent) { throw 'CUSTOM_AGENT_NOT_FOUND' }
$permissions = @($agent.permissions | ForEach-Object {
    [pscustomobject]@{ action=$_.action; resource=$_.resource; effect=$_.effect }
})
$listAllow = @($permissions | Where-Object { $_.action -eq 'list' -and $_.effect -eq 'allow' }).Count -gt 0
$globDeny = @($permissions | Where-Object { $_.action -eq 'glob' -and $_.effect -eq 'deny' }).Count -gt 0
$globAllow = @($permissions | Where-Object { $_.action -eq 'glob' -and $_.effect -eq 'allow' }).Count -gt 0
$wildcardDeny = @($permissions | Where-Object { $_.action -eq '*' -and $_.resource -eq '*' -and $_.effect -eq 'deny' }).Count -gt 0
$result = [ordered]@{
    agent_id = $agent.id
    list_allow = $listAllow
    glob_deny = $globDeny
    glob_allow = $globAllow
    wildcard_deny = $wildcardDeny
    permissions = $permissions
    policy_pass = ($listAllow -and $globDeny -and -not $globAllow -and $wildcardDeny)
}
$result | ConvertTo-Json -Depth 8
if (-not $result.policy_pass) { exit 1 }
