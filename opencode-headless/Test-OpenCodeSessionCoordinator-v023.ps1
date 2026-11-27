$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
if($PSVersionTable.PSVersion.Major -lt 7){throw 'Tests require PowerShell 7.'}
Import-Module (Join-Path $PSScriptRoot 'OpenCodeSessionCoordinatorV023.psm1') -Force
$now=[DateTimeOffset]::Parse('2026-11-03T04:00:00Z')
$a=Get-OpenCodeFailureAssessmentV023 -StdErr 'HTTP 429 Too Many Requests. Retry-After: 17' -NowUtc $now
if($a.Kind -ne 'TRANSIENT_RATE_LIMIT' -or $a.RetryAfterSeconds -ne 17){throw 'Transient 429 classification failed.'}
$dateA=Get-OpenCodeFailureAssessmentV023 -StdErr 'HTTP 429 Too Many Requests Retry-After: Tue, 03 Nov 2026 04:00:30 GMT' -NowUtc $now
if($dateA.RetryAfterSeconds -ne 30){throw 'HTTP-date Retry-After parsing failed.'}
$randomPlan=Get-OpenCodeRetryPlanV023 -Assessment (Get-OpenCodeFailureAssessmentV023 -StdErr 'connect ECONNRESET' -NowUtc $now)
if($randomPlan.DelaySeconds -lt 2 -or $randomPlan.DelaySeconds -gt 3){throw 'Randomized exponential backoff bound failed.'}
$p=Get-OpenCodeRetryPlanV023 -Assessment $a -Attempt 1 -JitterSample 0.5
if($p.AutomaticRetryAllowed -or -not $p.RequiresReassessment -or $p.DelaySeconds -ne 17){throw '429 replay safety contract failed.'}
$d=Get-OpenCodeFailureAssessmentV023 -StdErr 'HTTP 429 daily quota exhausted x-ratelimit-reset: 1793680000' -NowUtc $now
if($d.Kind -ne 'DAILY_ALLOWANCE_EXHAUSTED'){throw 'Daily quota classification failed.'}
$auth=Get-OpenCodeFailureAssessmentV023 -StdErr 'HTTP 401 Unauthorized: invalid API key' -NowUtc $now
if($auth.Kind -ne 'AUTHENTICATION_FAILURE'){throw 'Authentication failure classification failed.'}
$n=Get-OpenCodeFailureAssessmentV023 -StdErr 'connect ECONNREFUSED 127.0.0.1:4096' -NowUtc $now
if(-not (Get-OpenCodeRetryPlanV023 -Assessment $n -Attempt 1 -JitterSample 0.5).AutomaticRetryAllowed){throw 'Pre-dispatch network retry should be allowed.'}
$amb=Get-OpenCodeFailureAssessmentV023 -StdErr 'socket hang up after request' -NowUtc $now
if((Get-OpenCodeRetryPlanV023 -Assessment $amb).AutomaticRetryAllowed){throw 'Ambiguous network failure must not replay automatically.'}
$u=Get-OpenCodeFailureAssessmentV023 -StdErr 'unexpected provider failure' -NowUtc $now
if((Get-OpenCodeRetryPlanV023 -Assessment $u).Eligible){throw 'Unknown failure must not retry.'}
$testRoot=Join-Path $PSScriptRoot 'runs-v0.2.3-test';New-Item -ItemType Directory -Path $testRoot -Force|Out-Null
$rp=Join-Path $testRoot 'model-cooldowns.json'
$null=Set-OpenCodeModelCooldownV023 -Path $rp -Model 'provider/model-a' -Assessment $d -SessionId 'ses_original'
$e=Get-OpenCodeModelEligibilityV023 -Path $rp -Model 'provider/model-a' -NowUtc $now
if($e.Status -ne 'COOLDOWN_ACTIVE' -or $e.Eligible){throw 'Cooldown eligibility guard failed.'}
if(-not(Get-OpenCodeModelEligibilityV023 -Path $rp -Model 'provider/model-b' -NowUtc $now).Eligible){throw 'Untracked model should remain eligible.'}
$argv=New-OpenCodeRunArgumentListV023 -Mode BackgroundService -Prompt 'continue task' -SessionId 'ses_original'
if(($argv -join '|') -ne 'run|--session|ses_original|continue task'){throw 'Native-session argument construction failed.'}
$overrideBlocked=$false;try{$null=New-OpenCodeRunArgumentListV023 -Mode BackgroundService -Prompt 'continue task' -Model 'provider/model-b' -SessionId 'ses_original'}catch{$overrideBlocked=$true}
if(-not $overrideBlocked){throw 'Model override must be blocked for an existing session.'}
$standalone=New-OpenCodeRunArgumentListV023 -Mode Standalone -Prompt 'new work' -Model 'provider/model-b'
if(($standalone -join '|') -ne '--standalone|run|--model|provider/model-b|new work'){throw 'Standalone argument contract failed.'}
Write-Output 'PASS: classification, retry safety, backoff, cooldown registry, recheck gate, session continuity args'
Write-Output 'ALL V0.2.3 POLICY TESTS PASSED'
