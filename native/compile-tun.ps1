# Build the standalone watchdog against Windows .NET Framework using PowerShell 7's Roslyn.
param([Parameter(Mandatory)][string]$Output)
$ErrorActionPreference = 'Stop'
$fx = Join-Path ([Environment]::SystemDirectory) '..\Microsoft.NET\Framework64\v4.0.30319'
$refs = foreach ($dll in 'mscorlib','System','System.Core') {
    [Microsoft.CodeAnalysis.MetadataReference]::CreateFromFile((Resolve-Path (Join-Path $fx "$dll.dll")).Path)
}
$source = Get-Content -Raw -Encoding UTF8 -LiteralPath "$PSScriptRoot\TunGuard.cs"
$tree = [Microsoft.CodeAnalysis.CSharp.CSharpSyntaxTree]::ParseText($source)
$options = [Microsoft.CodeAnalysis.CSharp.CSharpCompilationOptions]::new(
    [Microsoft.CodeAnalysis.OutputKind]::WindowsApplication).WithPlatform(
    [Microsoft.CodeAnalysis.Platform]::X64).WithOptimizationLevel(
    [Microsoft.CodeAnalysis.OptimizationLevel]::Release).WithDeterministic($true)
$assembly = [Microsoft.CodeAnalysis.CSharp.CSharpCompilation]::Create('DareTun',
    [Microsoft.CodeAnalysis.SyntaxTree[]]@($tree), [Microsoft.CodeAnalysis.MetadataReference[]]$refs, $options)
$file = [IO.File]::Open($Output,'CreateNew','Write')
try {
    $result = $assembly.Emit($file)
    if (!$result.Success) { throw ($result.Diagnostics -join [Environment]::NewLine) }
} finally { $file.Dispose() }
