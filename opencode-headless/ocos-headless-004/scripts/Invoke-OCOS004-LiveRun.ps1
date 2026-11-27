[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$runner = 'C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\Invoke-OpenCodeHeadless-v024.ps1'
$config = 'C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\ocos-headless-004\config.v0.2.4.json'
$prompt = @'
Inventory only the immediate children of the current working directory. Return a concise JSON object with three fields: directories (array of directory names), files (array of file names), and git_root_visible (boolean indicating whether a .git entry is visible at this directory root). Do not recurse into subdirectories. Do not read file contents. Do not inspect secrets or environment values. Do not execute shell commands. Do not call MCP, network, browser, or external tools. Do not create, modify, delete, move, or copy anything. If any requested observation is unavailable, report NOT_OBSERVED for that field.
'@
& $runner -ConfigPath $config -Prompt $prompt
exit $LASTEXITCODE
