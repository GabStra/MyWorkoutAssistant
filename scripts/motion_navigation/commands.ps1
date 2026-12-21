using namespace System.Management.Automation.Language
$ErrorActionPreference = 'Stop'
$rows = foreach ($file in $args) {
    $errors = $null
    $ast = [Parser]::ParseFile((Resolve-Path -LiteralPath $file).Path, [ref]$null, [ref]$errors)
    if ($errors.Count) { throw "$file failed to parse: $errors" }
    foreach ($node in $ast.FindAll({
        param($item)
        $item -is [FunctionDefinitionAst] -or $item -is [CommandAst]
    }, $true)) {
        $owner = $node.Parent
        while ($owner -and $owner -isnot [FunctionDefinitionAst]) { $owner = $owner.Parent }
        $definition = $node -is [FunctionDefinitionAst]
        [pscustomobject]@{
            file = $file
            line = $node.Extent.StartLineNumber
            caller = if ($owner) { $owner.Name } else { '<script>' }
            command = if ($definition) { $node.Name } else { $node.GetCommandName() }
            definition = $definition
        }
    }
}
ConvertTo-Json -InputObject @($rows) -Compress
