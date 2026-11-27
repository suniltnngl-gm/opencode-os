Set-StrictMode -Version Latest
function Get-StringSha256V023 { param([string]$Value) $sha=[Security.Cryptography.SHA256]::Create(); try { return ([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($Value)))).Replace('-','').ToLowerInvariant() } finally { $sha.Dispose() } }
function Get-OpenCodeFailureAssessmentV023 {
 [CmdletBinding()] param([string]$StdOut='',[string]$StdErr='',[int]$ExitCode=1,[DateTimeOffset]$NowUtc=[DateTimeOffset]::UtcNow)
 $text=$StdOut + [Environment]::NewLine + $StdErr; $status=$null
 if($text -match '(?i)(?:HTTP(?:\s+status)?\s*[:=]?\s*|status\s*[:=]\s*)?(401|403)\b'){$status=[int]$Matches[1]} elseif($text -match '(?i)(?:HTTP(?:\s+status)?\s*[:=]?\s*|status\s*[:=]\s*)?(429)\b'){$status=429}
 $retry=$null
 if($text -match '(?im)Retry-After\s*:\s*(?<v>[^\r\n]+)'){
  $retryValue=$Matches['v'].Trim()
  if($retryValue -match '^\d+$'){$retry=[int]$retryValue}
  else{$retryDate=[DateTimeOffset]::MinValue;if([DateTimeOffset]::TryParse($retryValue,[Globalization.CultureInfo]::InvariantCulture,[Globalization.DateTimeStyles]::AssumeUniversal,[ref]$retryDate)){$retry=[Math]::Max(0,[int][Math]::Ceiling(($retryDate-$NowUtc).TotalSeconds))}}
 }
 $reset=$null
 if($text -match '(?im)(?:x-ratelimit-reset|ratelimit-reset|reset_at)\s*[:=]\s*(?<v>\d{10,13})'){$raw=[int64]$Matches['v'];if($raw -gt 999999999999){$raw=[int64][Math]::Floor($raw/1000)};try{$reset=[DateTimeOffset]::FromUnixTimeSeconds($raw).ToString('o')}catch{}}
 $kind='UNKNOWN_FAILURE';$action='STOP_AND_INSPECT';$safe=$false
 if($status -in @(401,403) -or $text -match '(?i)(unauthorized|invalid api key|authentication failed|permission denied.*provider)'){$kind='AUTHENTICATION_FAILURE';$action='STOP_FOR_AUTH_REMEDIATION'}
 elseif($status -eq 429 -and $text -match '(?i)(daily|per.?day|quota.*(exceed|exhaust)|limit.*reset|credits.*exhaust)'){$kind='DAILY_ALLOWANCE_EXHAUSTED';$action='COOLDOWN_OR_ROUTE_NEW_WORK_TO_SEPARATE_SESSION'}
 elseif($status -eq 429){$kind='TRANSIENT_RATE_LIMIT';$action='WAIT_RETRY_AFTER_THEN_REASSESS'}
 elseif($text -match '(?i)(ECONNRESET|ECONNREFUSED|ENOTFOUND|EAI_AGAIN|network.*(timeout|unreachable)|socket hang up|TLS handshake timeout)'){$kind='NETWORK_TRANSIENT';$action='REASSESS_BEFORE_RETRY';if($text -match '(?i)(ECONNREFUSED|ENOTFOUND|EAI_AGAIN)'){$safe=$true}}
 [pscustomobject]@{Schema='opencode-failure-assessment-v023';Kind=$kind;SuggestedAction=$action;HttpStatus=$status;RetryAfterSeconds=$retry;ResetAtUtc=$reset;AutomaticRetrySafe=$safe;ExitCode=$ExitCode;AssessedAtUtc=$NowUtc.ToString('o');EvidenceSha256=(Get-StringSha256V023 $text)}
}
function Get-OpenCodeRetryPlanV023 {
 [CmdletBinding()] param([Parameter(Mandatory=$true)]$Assessment,[ValidateRange(1,20)][int]$Attempt=1,[ValidateRange(0,10)][int]$MaxRetries=3,[ValidateRange(1,3600)][int]$BaseDelaySeconds=2,[ValidateRange(1,86400)][int]$MaxDelaySeconds=300,[ValidateRange(0,0.5)][double]$JitterFraction=0.2,[double]$JitterSample=-1)
 if($JitterSample -lt 0){$JitterSample=[System.Random]::Shared.NextDouble()};if($JitterSample -gt 1){throw 'JitterSample must be between 0 and 1.'}
 $eligible=$Assessment.Kind -in @('TRANSIENT_RATE_LIMIT','NETWORK_TRANSIENT');$within=$Attempt -le $MaxRetries;$safe=[bool]$Assessment.AutomaticRetrySafe
 $exp=[Math]::Min(20,[Math]::Max(0,$Attempt-1));$base=[Math]::Min($MaxDelaySeconds,($BaseDelaySeconds*[Math]::Pow(2,$exp)))
 $delay=if($null -ne $Assessment.RetryAfterSeconds){[Math]::Min($MaxDelaySeconds,[Math]::Max(0,[int]$Assessment.RetryAfterSeconds))}else{[Math]::Min($MaxDelaySeconds,[int][Math]::Ceiling($base*(1+(($JitterSample*2-1)*$JitterFraction))))}
 [pscustomobject]@{Schema='opencode-retry-plan-v023';Eligible=$eligible;WithinRetryBudget=$within;AutomaticRetryAllowed=($eligible -and $within -and $safe);RequiresReassessment=($eligible -and $within -and -not $safe);DelaySeconds=$delay;Attempt=$Attempt;MaxRetries=$MaxRetries;PreserveOriginalSession=$true;PreserveOriginalModelAssignment=$true;CreateAlternateSessionOnlyForNewWork=($Assessment.Kind -eq 'DAILY_ALLOWANCE_EXHAUSTED');CacheRetentionAssumption='NONE';Reason=if(-not $eligible){'Failure is not retry-eligible.'}elseif(-not $within){'Retry budget exhausted.'}elseif($safe){'Transport failure appears pre-dispatch; bounded retry may proceed.'}else{'Request may have reached provider or session history; do not replay without reconciliation.'}}
}
function Get-OpenCodeCooldownRegistryV023 {
 [CmdletBinding()] param([Parameter(Mandatory=$true)][string]$Path)
 if(-not(Test-Path -LiteralPath $Path -PathType Leaf)){return [pscustomobject]@{Schema='opencode-model-cooldowns-v023';UpdatedAtUtc=[DateTimeOffset]::UtcNow.ToString('o');Models=@()}}
 $data=Get-Content -LiteralPath $Path -Raw -Encoding UTF8|ConvertFrom-Json
 if($data.Schema -ne 'opencode-model-cooldowns-v023' -or $null -eq $data.Models){throw 'Cooldown registry schema is invalid; refusing to overwrite.'};return $data
}
function Set-OpenCodeModelCooldownV023 {
 [CmdletBinding()] param([Parameter(Mandatory=$true)][string]$Path,[Parameter(Mandatory=$true)][ValidateNotNullOrEmpty()][string]$Model,[Parameter(Mandatory=$true)]$Assessment,[string]$SessionId)
 if($Assessment.Kind -notin @('DAILY_ALLOWANCE_EXHAUSTED','TRANSIENT_RATE_LIMIT')){throw 'Only rate-limit assessments can create a model cooldown.'}
 $reg=Get-OpenCodeCooldownRegistryV023 -Path $Path;$until=$null
 if($Assessment.ResetAtUtc){$until=[DateTimeOffset]::Parse([string]$Assessment.ResetAtUtc).ToString('o')}elseif($null -ne $Assessment.RetryAfterSeconds){$until=[DateTimeOffset]::UtcNow.AddSeconds([int]$Assessment.RetryAfterSeconds).ToString('o')}
 $entries=@($reg.Models|Where-Object{$_.Model -ne $Model});$entries += [pscustomobject]@{Model=$Model;FailureKind=$Assessment.Kind;CooldownUntilUtc=$until;OriginalSessionId=$SessionId;RecordedAtUtc=[DateTimeOffset]::UtcNow.ToString('o');RecheckRequired=$true;CacheRetentionAssumption='NONE'}
 $next=[ordered]@{Schema='opencode-model-cooldowns-v023';UpdatedAtUtc=[DateTimeOffset]::UtcNow.ToString('o');Models=@($entries)}
 $parent=Split-Path -Parent $Path;if(-not(Test-Path -LiteralPath $parent -PathType Container)){New-Item -ItemType Directory -Path $parent -Force|Out-Null}
 $tmp=$Path+'.tmp';$next|ConvertTo-Json -Depth 8|Set-Content -LiteralPath $tmp -Encoding UTF8;Move-Item -LiteralPath $tmp -Destination $Path -Force
 return (Get-OpenCodeCooldownRegistryV023 -Path $Path)
}
function Get-OpenCodeModelEligibilityV023 {
 [CmdletBinding()] param([Parameter(Mandatory=$true)][string]$Path,[Parameter(Mandatory=$true)][string]$Model,[DateTimeOffset]$NowUtc=[DateTimeOffset]::UtcNow)
 $reg=Get-OpenCodeCooldownRegistryV023 -Path $Path;$entry=@($reg.Models|Where-Object{$_.Model -eq $Model})|Select-Object -First 1
 if($null -eq $entry){return [pscustomobject]@{Model=$Model;Status='NO_COOLDOWN';Eligible=$true;RecheckRequired=$false}}
 if(-not $entry.CooldownUntilUtc){return [pscustomobject]@{Model=$Model;Status='COOLDOWN_UNDATED';Eligible=$false;RecheckRequired=$true}}
 $until=[DateTimeOffset]$entry.CooldownUntilUtc
 if($NowUtc -lt $until){return [pscustomobject]@{Model=$Model;Status='COOLDOWN_ACTIVE';Eligible=$false;CooldownUntilUtc=$until.ToString('o');RecheckRequired=$true}}
 return [pscustomobject]@{Model=$Model;Status='RECHECK_REQUIRED';Eligible=$false;CooldownUntilUtc=$until.ToString('o');RecheckRequired=$true}
}
function New-OpenCodeRunArgumentListV023 {
 [CmdletBinding()] param([Parameter(Mandatory=$true)][ValidateSet('BackgroundService','Standalone')][string]$Mode,[Parameter(Mandatory=$true)][ValidateNotNullOrEmpty()][string]$Prompt,[string]$Model,[string]$Agent,[string]$SessionId)
 $list=[Collections.Generic.List[string]]::new();if($Mode -eq 'Standalone'){$list.Add('--standalone')};$list.Add('run')
 if($SessionId){
  if($Model -or $Agent){throw 'When continuing an existing session, omit Model and Agent overrides; preserve the native session assignment.'}
  $list.Add('--session');$list.Add($SessionId)
 }else{
  if($Model){$list.Add('--model');$list.Add($Model)}
  if($Agent){$list.Add('--agent');$list.Add($Agent)}
 }
 $list.Add($Prompt);return $list.ToArray()
}
Export-ModuleMember -Function Get-OpenCodeFailureAssessmentV023,Get-OpenCodeRetryPlanV023,Get-OpenCodeCooldownRegistryV023,Set-OpenCodeModelCooldownV023,Get-OpenCodeModelEligibilityV023,New-OpenCodeRunArgumentListV023
