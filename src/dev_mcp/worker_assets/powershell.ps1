# Parse indexed PowerShell text and run trusted built-in analyzer rules only.
$ErrorActionPreference = 'Stop'
$inputData = [Console]::In.ReadToEnd() | ConvertFrom-Json
Import-Module PSScriptAnalyzer -ErrorAction Stop
$tokens = $null
$errors = $null
$tree = [System.Management.Automation.Language.Parser]::ParseInput([string]$inputData.text, [ref]$tokens, [ref]$errors)
$symbols = @($tree.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -or $n -is [System.Management.Automation.Language.TypeDefinitionAst] }, $true) | ForEach-Object {
    $kind = if ($_ -is [System.Management.Automation.Language.FunctionDefinitionAst]) { 'function' } else { 'class' }
    @{ name = $_.Name; qualified_name = $_.Name; kind = $kind; line = $_.Extent.StartLineNumber; end_line = $_.Extent.EndLineNumber; method = 'ast' }
})
$references = @($tree.FindAll({ param($n) $n -is [System.Management.Automation.Language.VariableExpressionAst] -or $n -is [System.Management.Automation.Language.CommandAst] }, $true) | ForEach-Object {
    $name = if ($_ -is [System.Management.Automation.Language.CommandAst]) { $_.GetCommandName() } else { $_.VariablePath.UserPath }
    if ($name) { @{ name = $name; line = $_.Extent.StartLineNumber; kind = 'identifier' } }
})
$diagnostics = @(Invoke-ScriptAnalyzer -ScriptDefinition ([string]$inputData.text) | ForEach-Object {
    @{ rule = $_.RuleName; severity = [string]$_.Severity; line = $_.Line; message = $_.Message }
})
@{ engine = 'powershell-ast+PSScriptAnalyzer'; symbols = $symbols; references = $references; diagnostics = $diagnostics; imports = @() } | ConvertTo-Json -Depth 8 -Compress
