$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
if($PSVersionTable.PSVersion.Major -lt 7){throw 'Tests require PowerShell 7.'}
$root=$PSScriptRoot
$entry=Join-Path $root 'Invoke-OpenCodeHeadless-v024.ps1'
$module=Join-Path $root 'OpenCodeHeadlessV024.psm1'
$profileHelper=Join-Path $root 'Use-OpenCodeHeadlessV024Profile.ps1'
$configPath=Join-Path $root 'config.v0.2.4.json'
$tokens=$null;$errors=$null
[System.Management.Automation.Language.Parser]::ParseFile($entry,[ref]$tokens,[ref]$errors)|Out-Null
if($errors.Count){throw ('Runner parse failed: '+($errors -join '; '))}
[System.Management.Automation.Language.Parser]::ParseFile($module,[ref]$tokens,[ref]$errors)|Out-Null
if($errors.Count){throw ('Module parse failed: '+($errors -join '; '))}
[System.Management.Automation.Language.Parser]::ParseFile($profileHelper,[ref]$tokens,[ref]$errors)|Out-Null
if($errors.Count){throw ('Profile helper parse failed: '+($errors -join '; '))}
Import-Module $module -Force
$config=Get-Content -LiteralPath $configPath -Raw|ConvertFrom-Json
if($config.Model -ne 'console-openrouter/openrouter/free'){throw 'Default route changed unexpectedly.'}
if($config.OutputRoot -ne 'runs-v0.2.4'){throw 'Unexpected output root.'}
$run=New-OpenCodeRunArgumentListV024 -Mode Standalone -Prompt 'marker' -Model 'console-openrouter/openrouter/free' -Agent 'ocos-readonly-audit'
if(($run -join '|') -ne '--standalone|run|--format|json|--model|console-openrouter/openrouter/free|--agent|ocos-readonly-audit|marker'){throw 'JSONL new-session argument contract failed.'}
$continue=New-OpenCodeRunArgumentListV024 -Mode Standalone -Prompt 'continue' -SessionId 'ses_known'
if(($continue -join '|') -ne '--standalone|run|--format|json|--session|ses_known|continue'){throw 'Existing-session argument contract failed.'}
$blocked=$false
try{$null=New-OpenCodeRunArgumentListV024 -Mode Standalone -Prompt 'continue' -SessionId 'ses_known' -Model 'provider/model'}catch{$blocked=$true}
if(-not $blocked){throw 'Existing-session model override must be blocked.'}
$blocked=$false
try{$null=New-OpenCodeRunArgumentListV024 -Mode Standalone -Prompt 'continue' -SessionId 'ses_known' -Agent 'build'}catch{$blocked=$true}
if(-not $blocked){throw 'Existing-session agent override must be blocked.'}
$testRoot=Join-Path $root 'runs-v0.2.4-test'
New-Item -ItemType Directory -Path $testRoot -Force|Out-Null
$one=Join-Path $testRoot 'one.jsonl'
@(
'{"type":"step_start","sessionID":"ses_alpha","part":{"sessionID":"ses_alpha"}}',
'{"type":"text","sessionID":"ses_alpha","part":{"type":"text","text":"OK"}}'
)|Set-Content -LiteralPath $one -Encoding UTF8
$id=Get-OpenCodeSessionIdentityV024 -JsonlPath $one
if(-not $id.Found -or $id.SessionId -ne 'ses_alpha' -or $id.JsonEventCount -ne 2){throw 'Single native session identity capture failed.'}
$none=Join-Path $testRoot 'none.jsonl'
'{"type":"text","part":{"text":"no id"}}'|Set-Content -LiteralPath $none -Encoding UTF8
$idNone=Get-OpenCodeSessionIdentityV024 -JsonlPath $none
if($idNone.Found -or $idNone.Status -ne 'NOT_CAPTURED'){throw 'Missing identity must fail closed.'}
$many=Join-Path $testRoot 'many.jsonl'
@('{"type":"step_start","sessionID":"ses_alpha"}','{"type":"step_start","sessionID":"ses_beta"}')|Set-Content -LiteralPath $many -Encoding UTF8
$idMany=Get-OpenCodeSessionIdentityV024 -JsonlPath $many
if($idMany.Found -or $idMany.Status -ne 'AMBIGUOUS_MULTIPLE_IDS'){throw 'Multiple session identities must be marked ambiguous.'}
$debug=@'
home       C:\Users\tester
data       C:\work\profile\data\opencode
cache      C:\work\profile\cache\opencode
config     C:\work\profile\config\opencode
state      C:\work\profile\state\opencode
db         C:\work\profile\data\opencode\opencode.db
'@
$iso=Test-OpenCodeIsolationPathsV024 -IsolationRoot 'C:\work\profile' -DebugPathsText $debug -ExpectedDatabasePath 'C:\work\profile\data\opencode\opencode.db'
if(-not $iso.Verified){throw 'Positive isolation-path assessment failed.'}
$bad=$debug.Replace('C:\work\profile\data\opencode\opencode.db','C:\Users\tester\.local\share\opencode\opencode.db')
$isoBad=Test-OpenCodeIsolationPathsV024 -IsolationRoot 'C:\work\profile' -DebugPathsText $bad -ExpectedDatabasePath 'C:\work\profile\data\opencode\opencode.db'
if($isoBad.Verified){throw 'Global database path must fail isolation verification.'}
$runnerText=Get-Content -LiteralPath $entry -Raw
if($runnerText -match '(?i)--auto|--continue'){throw 'Approval bypass or implicit continuation detected.'}
if(-not $runnerText.Contains('OPENCODE_DB')){throw 'Database override missing.'}
if(-not $runnerText.Contains('session-link.json')){throw 'Session link artifact missing.'}
if(-not $runnerText.Contains("'session','list','--format','json'")){throw 'Existing-session database presence check missing.'}
if(-not $runnerText.Contains('ExistingSessionNotFound')){throw 'Missing existing sessions must fail closed.'}
$helperText=Get-Content -LiteralPath $profileHelper -Raw
if($helperText -match '(?i)auth\s+export|credentials\.json|Copy-Item'){throw 'Profile helper must not export or copy credentials.'}
Write-Output 'PASS: PowerShell parse, config, JSONL args, existing-session safety, identity capture, missing/ambiguous identity, isolation path positive/negative, auth non-export, no approval bypass'
Write-Output 'ALL V0.2.4 SYNTHETIC TESTS PASSED'
