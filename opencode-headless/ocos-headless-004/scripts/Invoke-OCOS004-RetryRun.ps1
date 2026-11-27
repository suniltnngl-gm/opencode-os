[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$runner = 'C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\Invoke-OpenCodeHeadless-v024.ps1'
$config = 'C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\ocos-headless-004\config.v0.2.4.json'
$prompt = @'
Perform exactly one directory-listing operation on the current working directory using the list tool. Use path ".". If the tool schema exposes a recursive parameter, set it to false; otherwise use the tool's default behavior. Do not invoke any other tool. If the list tool is unavailable or cannot guarantee a non-recursive listing, do not substitute another tool; report NOT_OBSERVED and explain. Return only a concise JSON object with directories (array), files (array), and git_root_visible (boolean or NOT_OBSERVED). Do not include nested entries. Do not read file contents, inspect secrets or environment values, execute shell commands, use glob/grep/read/browser/MCP/network/subagents, or modify any state. Stop after the one list operation.
'@
& $runner -ConfigPath $config -Prompt $prompt
exit $LASTEXITCODE
