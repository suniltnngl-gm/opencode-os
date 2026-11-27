@{
    RootModule = 'OpenCodeHeadless.psm1'
    ModuleVersion = '0.2.0'
    GUID = 'a8a8d6df-35a2-4c76-9c79-3e6b2c6d8f10'
    Author = 'OpenCode OS'
    CompanyName = 'OpenCode OS'
    Description = 'Reusable headless OpenCode runner with direct capture and prompt-correlated, read-only SQLite response recovery.'
    PowerShellVersion = '7.0'
    FunctionsToExport = @('Get-OpenCodeHeadlessConfig', 'Invoke-OpenCodeHeadless')
    CmdletsToExport = @()
    VariablesToExport = @()
    AliasesToExport = @()
    PrivateData = @{ PSData = @{ Tags = @('OpenCode','Headless','Recovery','SQLite','Automation'); ReleaseNotes = '0.2.0: isolated Python recovery helper; exact prompt hash matched to CLI debug log; pre-run session snapshot; read-only SQLite extraction; final-response verification; ambiguity fail-closed; exclusive runner lock; process and recovery states separated.' } }
}
