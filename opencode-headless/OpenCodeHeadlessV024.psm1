Set-StrictMode -Version Latest

function New-OpenCodeRunArgumentListV024 {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory=$true)][ValidateSet('BackgroundService','Standalone')][string]$Mode,
        [Parameter(Mandatory=$true)][ValidateNotNullOrEmpty()][string]$Prompt,
        [string]$Model,
        [string]$Agent,
        [string]$SessionId
    )
    $argsList=[Collections.Generic.List[string]]::new()
    if($Mode -eq 'Standalone'){$argsList.Add('--standalone')}
    $argsList.Add('run')
    $argsList.Add('--format');$argsList.Add('json')
    if($SessionId){
        if($Model -or $Agent){throw 'Existing session continuation must preserve its native model and agent assignment.'}
        $argsList.Add('--session');$argsList.Add($SessionId)
    } else {
        if($Model){$argsList.Add('--model');$argsList.Add($Model)}
        if($Agent){$argsList.Add('--agent');$argsList.Add($Agent)}
    }
    $argsList.Add($Prompt)
    return $argsList.ToArray()
}

function Get-OpenCodeSessionIdentityV024 {
    [CmdletBinding()]
    param([Parameter(Mandatory=$true)][string]$JsonlPath)
    $ids=[Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
    $events=0;$malformed=0
    if(Test-Path -LiteralPath $JsonlPath -PathType Leaf){
        foreach($line in [IO.File]::ReadLines($JsonlPath)){
            if([string]::IsNullOrWhiteSpace($line)){continue}
            try{
                $event=$line|ConvertFrom-Json -ErrorAction Stop
                $events++
                if($event.sessionID -is [string] -and $event.sessionID.StartsWith('ses_')){[void]$ids.Add($event.sessionID)}
                if($event.part.sessionID -is [string] -and $event.part.sessionID.StartsWith('ses_')){[void]$ids.Add($event.part.sessionID)}
            } catch {$malformed++}
        }
    }
    $observed=@($ids|Sort-Object)
    [pscustomobject]@{
        Schema='opencode-session-identity-v024'
        Found=($observed.Count -eq 1)
        SessionId=$(if($observed.Count -eq 1){$observed[0]}else{$null})
        ObservedSessionIds=$observed
        DistinctSessionCount=$observed.Count
        JsonEventCount=$events
        MalformedLineCount=$malformed
        Source='OpenCode run --format json JSONL'
        Status=$(if($observed.Count -eq 1){'CAPTURED'}elseif($observed.Count -eq 0){'NOT_CAPTURED'}else{'AMBIGUOUS_MULTIPLE_IDS'})
    }
}

function Test-OpenCodeIsolationPathsV024 {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory=$true)][string]$IsolationRoot,
        [Parameter(Mandatory=$true)][string]$DebugPathsText,
        [Parameter(Mandatory=$true)][string]$ExpectedDatabasePath
    )
    $root=[IO.Path]::GetFullPath($IsolationRoot).TrimEnd('\')+'\'
    $expected=[IO.Path]::GetFullPath($ExpectedDatabasePath)
    $observed=@{}
    foreach($line in ($DebugPathsText -split '[\r\n]+')){
        if($line -match '^\s*(data|cache|config|state|db)\s+(.+?)\s*$'){$observed[$Matches[1]]=$Matches[2].Trim()}
    }
    $checks=[ordered]@{}
    foreach($key in @('data','cache','config','state')){
        $value=[string]$observed[$key]
        $inside=$false
        if($value){$inside=[IO.Path]::GetFullPath($value).StartsWith($root,[StringComparison]::OrdinalIgnoreCase)}
        $checks[$key]=[pscustomobject]@{Observed=$value;InsideIsolation=$inside}
    }
    $db=[string]$observed['db']
    $dbMatch=$false
    if($db){$dbMatch=([IO.Path]::GetFullPath($db) -eq $expected)}
    $all=$dbMatch
    foreach($v in $checks.Values){if(-not $v.InsideIsolation){$all=$false}}
    [pscustomobject]@{
        Schema='opencode-storage-isolation-assessment-v024'
        Verified=$all
        IsolationRoot=[IO.Path]::GetFullPath($IsolationRoot)
        ExpectedDatabasePath=$expected
        ObservedDatabasePath=$db
        DatabasePathMatches=$dbMatch
        Paths=$checks
    }
}

Export-ModuleMember -Function New-OpenCodeRunArgumentListV024,Get-OpenCodeSessionIdentityV024,Test-OpenCodeIsolationPathsV024
