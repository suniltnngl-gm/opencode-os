[CmdletBinding()]
param(
    [Parameter(Position=0)][string]$Prompt,
    [string]$WorkingDirectory,
    [string]$ConfigPath,
    [string]$SessionId,
    [string]$Model,
    [string]$Agent,
    [switch]$PreflightOnly,
    [ValidateRange(1,86400)][int]$HardTimeoutSeconds=0
)
if($PSVersionTable.PSVersion.Major -lt 7){[Console]::Error.WriteLine('OpenCode Headless v0.2.4 requires PowerShell 7+.');exit 2}
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
Import-Module (Join-Path $PSScriptRoot 'OpenCodeHeadlessV022.psm1') -Force
Import-Module (Join-Path $PSScriptRoot 'OpenCodeSessionCoordinatorV023.psm1') -Force
Import-Module (Join-Path $PSScriptRoot 'OpenCodeHeadlessV024.psm1') -Force
if(-not $ConfigPath){$ConfigPath=Join-Path $PSScriptRoot 'config.v0.2.4.json'}
$config=Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8|ConvertFrom-Json
if(-not $WorkingDirectory){$WorkingDirectory=[string]$config.WorkingDirectory}
if(-not [IO.Path]::IsPathRooted($WorkingDirectory)){$WorkingDirectory=Join-Path $PSScriptRoot $WorkingDirectory}
$workingPath=(Resolve-Path -LiteralPath $WorkingDirectory -ErrorAction Stop).Path
if(-not $Model){$Model=[string]$config.Model}
if(-not $Agent){$Agent=[string]$config.Agent}
if($SessionId){
    if($PSBoundParameters.ContainsKey('Model') -and -not [string]::IsNullOrWhiteSpace([string]$PSBoundParameters['Model'])){throw 'Do not override Model while continuing an existing native session.'}
    if($PSBoundParameters.ContainsKey('Agent') -and -not [string]::IsNullOrWhiteSpace([string]$PSBoundParameters['Agent'])){throw 'Do not override Agent while continuing an existing native session.'}
    $Model=$null;$Agent=$null
}
$mode='Standalone'
$timeout=if($HardTimeoutSeconds -gt 0){$HardTimeoutSeconds}else{[int]$config.HardTimeoutSeconds}
$preflightTimeout=[int]$config.PreflightTimeoutSeconds
$grace=[int]$config.CancellationGraceSeconds
$profileRoot=[string]$config.ProfileRoot
if(-not [IO.Path]::IsPathRooted($profileRoot)){$profileRoot=Join-Path $PSScriptRoot $profileRoot}
$profileRoot=[IO.Path]::GetFullPath($profileRoot)
$outputRoot=[string]$config.OutputRoot
if(-not [IO.Path]::IsPathRooted($outputRoot)){$outputRoot=Join-Path $PSScriptRoot $outputRoot}
New-Item -ItemType Directory -Path $profileRoot,$outputRoot -Force|Out-Null
$dirs=@{
    Config=(Join-Path $profileRoot 'config')
    Data=(Join-Path $profileRoot 'data')
    Cache=(Join-Path $profileRoot 'cache')
    State=(Join-Path $profileRoot 'state')
}
foreach($v in $dirs.Values){New-Item -ItemType Directory -Path $v -Force|Out-Null}
$configDir=Join-Path $dirs.Config 'opencode'
$dataDir=Join-Path $dirs.Data 'opencode'
New-Item -ItemType Directory -Path $configDir,$dataDir -Force|Out-Null
$dbPath=Join-Path $dataDir 'opencode.db'
$sourceConfig=[string]$config.OpenCodeConfigPath
if(-not (Test-Path -LiteralPath $sourceConfig -PathType Leaf)){throw "OpenCodeConfigPath missing: $sourceConfig"}
$envNames=@('XDG_CONFIG_HOME','XDG_DATA_HOME','XDG_CACHE_HOME','XDG_STATE_HOME','OPENCODE_CONFIG','OPENCODE_CONFIG_DIR','OPENCODE_DB')
$oldEnv=@{}
foreach($name in $envNames){$oldEnv[$name]=[Environment]::GetEnvironmentVariable($name,'Process')}
$lockPath=Join-Path $outputRoot '.opencode-headless-v024.lock'
$lock=$null
try{$lock=[IO.File]::Open($lockPath,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)}catch{throw "v0.2.4 runner lock exists; reconcile before retry: $lockPath"}
$runId=Get-Date -Format 'yyyyMMdd-HHmmss-fff'
$runDir=Join-Path $outputRoot $runId
New-Item -ItemType Directory -Path $runDir -Force|Out-Null
$stdoutPath=Join-Path $runDir 'stdout.jsonl'
$stderrPath=Join-Path $runDir 'stderr.log'
$metadataPath=Join-Path $runDir 'run-metadata.json'
$started=[DateTimeOffset]::UtcNow
$promptText=if($null -eq $Prompt){''}else{[string]$Prompt}
$metadata=[ordered]@{
    SchemaVersion=1;RunnerVersion='0.2.4';RunId=$runId;State='Initializing'
    StartedAtUtc=$started.ToString('o');WorkingDirectory=$workingPath
    ExecutionMode=$mode;Model=$Model;Agent=$Agent
    SessionMode=$(if($SessionId){'ExistingSession'}else{'NewSession'})
    NativeSessionId=$SessionId;SessionIdentityStatus=$(if($SessionId){'CALLER_SUPPLIED'}else{'PENDING_CAPTURE'})
    PromptStored=$false;PromptLength=$promptText.Length
    PromptSha256=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($promptText))).ToLowerInvariant()
    IsolationRoot=$profileRoot;DatabasePath=$dbPath;ConfigPath=$sourceConfig
    StdOutPath=$stdoutPath;StdErrPath=$stderrPath
    HardTimeoutSeconds=$timeout;CancellationGraceSeconds=$grace
}
try{
    $env:XDG_CONFIG_HOME=$dirs.Config
    $env:XDG_DATA_HOME=$dirs.Data
    $env:XDG_CACHE_HOME=$dirs.Cache
    $env:XDG_STATE_HOME=$dirs.State
    $env:OPENCODE_CONFIG=$sourceConfig
    $env:OPENCODE_CONFIG_DIR=$configDir
    $env:OPENCODE_DB=$dbPath

    $command=Get-Command -Name ([string]$config.OpenCodeCommand) -CommandType Application -ErrorAction Stop|Select-Object -First 1
    $exe=$command.Source
    if([IO.Path]::GetExtension($exe) -ieq '.cmd'){
        $shim=Get-Content -LiteralPath $exe -Raw
        $match=[regex]::Match($shim,'@"(?<target>[^"]+\.exe)"')
        if(-not $match.Success){throw "Cannot resolve native executable from command shim: $exe"}
        $target=$match.Groups['target'].Value.Replace('%~dp0',((Split-Path -Parent $exe)+'\'))
        $exe=[IO.Path]::GetFullPath([Environment]::ExpandEnvironmentVariables($target))
    }
    if(-not(Test-Path -LiteralPath $exe -PathType Leaf)){throw "OpenCode executable missing: $exe"}
    $metadata.Executable=$exe
    $metadata.Invocation='opencode --standalone run --format json [--session|--model/--agent] <prompt>'
    $metadata|ConvertTo-Json -Depth 8|Set-Content -LiteralPath $metadataPath -Encoding UTF8

    $preflightDir=Join-Path $runDir 'preflight';New-Item -ItemType Directory -Path $preflightDir -Force|Out-Null
    $debugOut=Join-Path $preflightDir 'debug-paths.stdout.log';$debugErr=Join-Path $preflightDir 'debug-paths.stderr.log'
    $modelsOut=Join-Path $preflightDir 'models.stdout.log';$modelsErr=Join-Path $preflightDir 'models.stderr.log'
    $agentsOut=Join-Path $preflightDir 'agents.stdout.log';$agentsErr=Join-Path $preflightDir 'agents.stderr.log'
    $authRaw=Join-Path $preflightDir 'auth.raw.tmp';$authErrRaw=Join-Path $preflightDir 'auth.stderr.tmp'
    $authOut=Join-Path $preflightDir 'auth.sanitized.json'
    $debug=Invoke-BoundedProcess -FilePath $exe -ArgumentList @('debug','paths') -WorkingDirectory $workingPath -StdOutPath $debugOut -StdErrPath $debugErr -TimeoutSeconds $preflightTimeout -CancellationGraceSeconds 2
    $models=Invoke-BoundedProcess -FilePath $exe -ArgumentList @('--standalone','models') -WorkingDirectory $workingPath -StdOutPath $modelsOut -StdErrPath $modelsErr -TimeoutSeconds $preflightTimeout -CancellationGraceSeconds 2
    $agents=Invoke-BoundedProcess -FilePath $exe -ArgumentList @('--standalone','debug','agents') -WorkingDirectory $workingPath -StdOutPath $agentsOut -StdErrPath $agentsErr -TimeoutSeconds $preflightTimeout -CancellationGraceSeconds 2
    $auth=Invoke-BoundedProcess -FilePath $exe -ArgumentList @('--standalone','auth','list','--format','json') -WorkingDirectory $workingPath -StdOutPath $authRaw -StdErrPath $authErrRaw -TimeoutSeconds $preflightTimeout -CancellationGraceSeconds 2
    $sessionCheck=$null;$sessionRecord=$null
    if($SessionId){
        $sessionsOut=Join-Path $preflightDir 'sessions.stdout.json';$sessionsErr=Join-Path $preflightDir 'sessions.stderr.log'
        $sessionCheck=Invoke-BoundedProcess -FilePath $exe -ArgumentList @('--standalone','session','list','--format','json') -WorkingDirectory $workingPath -StdOutPath $sessionsOut -StdErrPath $sessionsErr -TimeoutSeconds $preflightTimeout -CancellationGraceSeconds 2
        if($sessionCheck.State -eq 'Completed' -and $sessionCheck.ExitCode -eq 0){
            $sessionRows=@(Get-Content -LiteralPath $sessionsOut -Raw|ConvertFrom-Json)
            $found=@($sessionRows|Where-Object{[string]$_.id -ceq $SessionId})|Select-Object -First 1
            if($null -ne $found){
                $sessionRecord=[ordered]@{Id=[string]$found.id;Directory=[string]$found.directory;Created=$found.created;Updated=$found.updated}
                $metadata.SessionIdentityStatus='EXISTING_SESSION_CONFIRMED'
            }
        }
    }
    $checks=@(@{Name='debug paths';Result=$debug},@{Name='models';Result=$models},@{Name='agents';Result=$agents},@{Name='auth list';Result=$auth})
    if($sessionCheck){$checks+=@{Name='session list';Result=$sessionCheck}}
    foreach($check in $checks){
        if($check.Result.State -ne 'Completed' -or $check.Result.ExitCode -ne 0){throw "Isolated preflight command failed: $($check.Name), state=$($check.Result.State), exit=$($check.Result.ExitCode)"}
    }
    if($SessionId -and $null -eq $sessionRecord){
        $metadata.State='ExistingSessionNotFound';$metadata.SessionIdentityStatus='NOT_FOUND_IN_ISOLATED_DATABASE';$metadata.FinishedAtUtc=[DateTimeOffset]::UtcNow.ToString('o')
        $metadata|ConvertTo-Json -Depth 12|Set-Content -LiteralPath $metadataPath -Encoding UTF8
        [pscustomobject]@{RunId=$runId;State='ExistingSessionNotFound';NativeSessionId=$SessionId;DatabasePath=$dbPath}|Format-List
        exit 6
    }
    if($sessionRecord){$metadata.ExistingSessionRecord=$sessionRecord}
    $isolation=Test-OpenCodeIsolationPathsV024 -IsolationRoot $profileRoot -DebugPathsText (Get-Content -LiteralPath $debugOut -Raw) -ExpectedDatabasePath $dbPath
    $metadata.IsolationAssessment=$isolation
    if(-not $isolation.Verified){$metadata.State='IsolationBlocked';$metadata.FinishedAtUtc=[DateTimeOffset]::UtcNow.ToString('o');$metadata|ConvertTo-Json -Depth 12|Set-Content -LiteralPath $metadataPath -Encoding UTF8;throw 'OpenCode reported one or more storage paths outside the isolated profile.'}

    $availableModels=@(Get-Content -LiteralPath $modelsOut|ForEach-Object{([string]$_).Trim()}|Where-Object{$_ -match '^[A-Za-z0-9_.-]+/.+$'})
    $agentData=Get-Content -LiteralPath $agentsOut -Raw|ConvertFrom-Json
    $availableAgents=@($agentData|ForEach-Object{[string]$_.id}|Where-Object{-not [string]::IsNullOrWhiteSpace($_)})
    $authData=Get-Content -LiteralPath $authRaw -Raw|ConvertFrom-Json
    $authInventory=@($authData|ForEach-Object{[pscustomobject]@{ProviderId=[string]$_.id;ProviderName=[string]$_.name;ConnectionTypes=@($_.connections|ForEach-Object{[string]$_.type}|Select-Object -Unique);EnvironmentVariableNames=@($_.connections|Where-Object{$_.type -eq 'env'}|ForEach-Object{[string]$_.name})}})
    $authInventory|ConvertTo-Json -Depth 6|Set-Content -LiteralPath $authOut -Encoding UTF8
    Remove-Item -LiteralPath $authRaw,$authErrRaw -Force -ErrorAction SilentlyContinue
    $authIds=@($authInventory|ForEach-Object{$_.ProviderId})
    $assessment=New-OpenCodePreflightAssessment -Model $Model -Agent $Agent -AvailableModels $availableModels -AvailableAgents $availableAgents -AuthProviderIds $authIds
    $preflight=[ordered]@{
        Schema='opencode-headless-preflight-v024';RecordedAtUtc=[DateTimeOffset]::UtcNow.ToString('o')
        Isolation=$isolation;Assessment=$assessment;AvailableModels=$availableModels;AvailableAgents=$availableAgents
        SanitizedAuthInventory=$authInventory
        ProviderAcceptance='NOT_TESTED';CredentialValidity='NOT_TESTED';GuardrailAcceptance='NOT_TESTED'
    }
    $preflightPath=Join-Path $preflightDir 'preflight-assessment.json'
    $preflight|ConvertTo-Json -Depth 12|Set-Content -LiteralPath $preflightPath -Encoding UTF8
    $metadata.PreflightPath=$preflightPath;$metadata.PreflightCanProceed=$assessment.CanProceed
    $metadata.PreflightModelStatus=$assessment.ModelStatus;$metadata.PreflightAgentStatus=$assessment.AgentStatus
    if(-not $assessment.CanProceed){
        $metadata.State='PreflightBlocked';$metadata.FinishedAtUtc=[DateTimeOffset]::UtcNow.ToString('o')
        $metadata|ConvertTo-Json -Depth 12|Set-Content -LiteralPath $metadataPath -Encoding UTF8
        [pscustomobject]@{RunId=$runId;State='PreflightBlocked';ModelStatus=$assessment.ModelStatus;AgentStatus=$assessment.AgentStatus;DatabasePath=$dbPath}|Format-List
        exit 4
    }
    if($PreflightOnly){
        $metadata.State='PreflightCompleted';$metadata.FinishedAtUtc=[DateTimeOffset]::UtcNow.ToString('o')
        $metadata|ConvertTo-Json -Depth 12|Set-Content -LiteralPath $metadataPath -Encoding UTF8
        [pscustomobject]@{RunId=$runId;State='PreflightCompleted';IsolationVerified=$true;DatabasePath=$dbPath;ModelStatus=$assessment.ModelStatus;AgentStatus=$assessment.AgentStatus}|Format-List
        exit 0
    }
    if([string]::IsNullOrWhiteSpace($Prompt)){throw 'Prompt is required unless -PreflightOnly is specified.'}
    $argsList=New-OpenCodeRunArgumentListV024 -Mode $mode -Prompt $promptText -Model $Model -Agent $Agent -SessionId $SessionId
    $result=Invoke-BoundedProcess -FilePath $exe -ArgumentList $argsList -WorkingDirectory $workingPath -StdOutPath $stdoutPath -StdErrPath $stderrPath -TimeoutSeconds $timeout -CancellationGraceSeconds $grace
    $identity=Get-OpenCodeSessionIdentityV024 -JsonlPath $stdoutPath
    if($SessionId){
        if($identity.Found -and $identity.SessionId -ne $SessionId){$identity.Status='SESSION_ID_MISMATCH';$identity.Found=$false}
        if($identity.Status -eq 'NOT_CAPTURED'){$identity.Status='CALLER_SUPPLIED_NOT_ECHOED';$identity.SessionId=$SessionId;$identity.Found=$true}
    }
    $metadata.NativeSessionId=$identity.SessionId;$metadata.SessionIdentityStatus=$identity.Status
    $metadata.JsonEventCount=$identity.JsonEventCount;$metadata.ObservedSessionIds=$identity.ObservedSessionIds
    $metadata.State=$result.State;$metadata.Process=$result;$metadata.ExitCode=$result.ExitCode
    $metadata.FinishedAtUtc=$result.FinishedAtUtc;$metadata.DurationSeconds=$result.DurationSeconds
    $metadata.StdOutSha256=$result.StdOutSha256;$metadata.StdErrSha256=$result.StdErrSha256
    if($identity.Found){
        $link=[ordered]@{
            Schema='opencode-run-session-link-v024';RunId=$runId;NativeSessionId=$identity.SessionId
            SessionMode=$metadata.SessionMode;DatabasePath=$dbPath;IsolationRoot=$profileRoot
            Model=$Model;Agent=$Agent;WorkingDirectory=$workingPath;IdentitySource=$identity.Source
            LinkedAtUtc=[DateTimeOffset]::UtcNow.ToString('o')
        }
        $link|ConvertTo-Json -Depth 8|Set-Content -LiteralPath (Join-Path $runDir 'session-link.json') -Encoding UTF8
    }
    $combined='=== JSONL STDOUT ==='+[Environment]::NewLine+(Get-Content -LiteralPath $stdoutPath -Raw)+[Environment]::NewLine+'=== STDERR ==='+[Environment]::NewLine+(Get-Content -LiteralPath $stderrPath -Raw)
    $combinedPath=Join-Path $runDir 'combined-output.log';Set-Content -LiteralPath $combinedPath -Value $combined -Encoding UTF8
    $metadata.CombinedOutputSha256=(Get-FileHash -LiteralPath $combinedPath -Algorithm SHA256).Hash.ToLowerInvariant()
    $metadata|ConvertTo-Json -Depth 14|Set-Content -LiteralPath $metadataPath -Encoding UTF8
    [pscustomobject]@{RunId=$runId;State=$result.State;ExitCode=$result.ExitCode;NativeSessionId=$identity.SessionId;SessionIdentityStatus=$identity.Status;DatabasePath=$dbPath;MetadataPath=$metadataPath}|Format-List
    if($result.State -ne 'Completed' -or $result.ExitCode -ne 0){exit 3}
    if(-not $identity.Found){exit 5}
}
catch{
    if($metadata.State -notin @('IsolationBlocked','PreflightBlocked')){
        $metadata.State='RunnerError';$metadata.Error=$_.Exception.Message;$metadata.FinishedAtUtc=[DateTimeOffset]::UtcNow.ToString('o')
        $metadata|ConvertTo-Json -Depth 14|Set-Content -LiteralPath $metadataPath -Encoding UTF8
    }
    throw
}
finally{
    foreach($name in $envNames){[Environment]::SetEnvironmentVariable($name,$oldEnv[$name],'Process')}
    if($null -ne $lock){$lock.Dispose()}
    if(Test-Path -LiteralPath $lockPath){Remove-Item -LiteralPath $lockPath -Force -ErrorAction SilentlyContinue}
}
