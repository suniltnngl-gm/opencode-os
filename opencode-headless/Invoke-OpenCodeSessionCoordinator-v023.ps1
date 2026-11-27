[CmdletBinding()]
param(
 [Parameter(Mandatory=$true)][string]$Model,
 [string]$SessionId,
 [string]$StdOutPath,
 [string]$StdErrPath,
 [int]$ExitCode=1,
 [string]$ConfigPath,
 [string]$EvidenceRoot
)
if($PSVersionTable.PSVersion.Major -lt 7){[Console]::Error.WriteLine('v0.2.3 requires PowerShell 7.');exit 2}
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
Import-Module (Join-Path $PSScriptRoot 'OpenCodeSessionCoordinatorV023.psm1') -Force
if(-not $ConfigPath){$ConfigPath=Join-Path $PSScriptRoot 'config.v0.2.3.json'}
$config=Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8|ConvertFrom-Json
if(-not $EvidenceRoot){$EvidenceRoot=Join-Path $PSScriptRoot 'runs-v0.2.3'}
New-Item -ItemType Directory -Path $EvidenceRoot -Force|Out-Null
$stdout=if($StdOutPath -and (Test-Path -LiteralPath $StdOutPath)){Get-Content -LiteralPath $StdOutPath -Raw}else{''}
$stderr=if($StdErrPath -and (Test-Path -LiteralPath $StdErrPath)){Get-Content -LiteralPath $StdErrPath -Raw}else{''}
$assessment=Get-OpenCodeFailureAssessmentV023 -StdOut $stdout -StdErr $stderr -ExitCode $ExitCode
$plan=Get-OpenCodeRetryPlanV023 -Assessment $assessment -Attempt 1 -MaxRetries ([int]$config.MaxRetries) -BaseDelaySeconds ([int]$config.BaseDelaySeconds) -MaxDelaySeconds ([int]$config.MaxDelaySeconds) -JitterFraction ([double]$config.JitterFraction)
$cooldown=$null
if($assessment.Kind -in @('DAILY_ALLOWANCE_EXHAUSTED','TRANSIENT_RATE_LIMIT')){
 $registryPath=[string]$config.CooldownRegistryPath
 if(-not [IO.Path]::IsPathRooted($registryPath)){$registryPath=Join-Path $PSScriptRoot $registryPath}
 $cooldown=Set-OpenCodeModelCooldownV023 -Path $registryPath -Model $Model -Assessment $assessment -SessionId $SessionId
}
$record=[ordered]@{
 Schema='opencode-session-recovery-decision-v023'
 RecordedAtUtc=[DateTimeOffset]::UtcNow.ToString('o')
 Model=$Model;OriginalSessionId=$SessionId
 Assessment=$assessment;RetryPlan=$plan
 CooldownRegistryUpdated=($null -ne $cooldown)
 OriginalSessionDisposition='PRESERVE'
 OriginalModelDisposition='PRESERVE'
 AlternateSessionPolicy='NEW_WORK_ONLY'
 ProviderCacheRetention='NOT_ASSUMED'
 ExecutionPerformed=$false
}
$stamp=Get-Date -Format 'yyyyMMdd-HHmmss-fff'
$out=Join-Path $EvidenceRoot ($stamp+'-recovery-decision.json')
$record|ConvertTo-Json -Depth 12|Set-Content -LiteralPath $out -Encoding UTF8
[pscustomobject]@{State='DecisionRecorded';Kind=$assessment.Kind;SuggestedAction=$assessment.SuggestedAction;AutomaticRetryAllowed=$plan.AutomaticRetryAllowed;RequiresReassessment=$plan.RequiresReassessment;EvidencePath=$out;ExecutionPerformed=$false}|Format-List
