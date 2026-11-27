$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
if($PSVersionTable.PSVersion.Major -lt 7){throw 'Tests require PowerShell 7.'}
$root=$PSScriptRoot
$entry=Join-Path $root 'Invoke-OpenCodeHeadless-v023.ps1'
$module=Join-Path $root 'OpenCodeSessionCoordinatorV023.psm1'
$tokens=$null;$errors=$null
[System.Management.Automation.Language.Parser]::ParseFile($entry,[ref]$tokens,[ref]$errors)|Out-Null
if($errors.Count){throw ('v0.2.3 runner parse failed: '+($errors -join '; '))}
Import-Module $module -Force
$config=Get-Content (Join-Path $root 'config.v0.2.3-runner.json') -Raw|ConvertFrom-Json
if($config.WarmingEnabled -or $config.AutomaticFallbackEnabled -or $config.AssumeProviderCacheRetention){throw 'Unsafe default policy configuration.'}
if($config.OutputRoot -ne 'runs-v0.2.3-runner'){throw 'Unexpected isolated output root.'}
$entryText=Get-Content $entry -Raw
if($entryText.Contains('OPEN-CODE-DEFAULT-UNRESOLVED')){throw 'Cooldown must not be attributed when model selection is deferred.'}
if(-not $entryText.Contains('MODEL_SELECTION_DEFERRED; cannot safely attribute cooldown to a model.')){throw 'Deferred-model cooldown guard is missing.'}
if(-not $entryText.Contains('RetryExecuted=$false')){throw 'Runner must not execute automatic retries.'}
$existing=New-OpenCodeRunArgumentListV023 -Mode BackgroundService -Prompt 'resume exact session' -SessionId 'ses_original'
if(($existing -join '|') -ne 'run|--session|ses_original|resume exact session'){throw 'Existing-session native assignment preservation failed.'}
$overrideBlocked=$false;try{$null=New-OpenCodeRunArgumentListV023 -Mode BackgroundService -Prompt 'resume exact session' -Model 'provider/model-b' -SessionId 'ses_original'}catch{$overrideBlocked=$true}
if(-not $overrideBlocked){throw 'Explicit model override must be blocked on existing sessions.'}
$fresh=New-OpenCodeRunArgumentListV023 -Mode Standalone -Prompt 'new independent work' -Model 'provider/model-b'
if(($fresh -join '|') -ne '--standalone|run|--model|provider/model-b|new independent work'){throw 'New-session argument integration failed.'}
$rate=Get-OpenCodeFailureAssessmentV023 -StdErr 'HTTP 429 Too Many Requests Retry-After: 23' -ExitCode 1
$plan=Get-OpenCodeRetryPlanV023 -Assessment $rate -Attempt 1
if($plan.AutomaticRetryAllowed -or -not $plan.RequiresReassessment){throw 'Runner must not automatically replay ambiguous 429 failures.'}
Write-Output 'PASS: v0.2.3 runner parse, isolated config, safe defaults, explicit session continuity, no blind 429 replay'
Write-Output 'ALL V0.2.3 INTEGRATION CONTRACT TESTS PASSED'
