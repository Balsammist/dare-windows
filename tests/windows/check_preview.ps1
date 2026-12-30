# Windows PowerShell 5.1 or PowerShell 7. Portable mode has no external QtTest dependency.
param(
    [Parameter(Mandatory)][string]$Preview,
    [Parameter(Mandatory,ParameterSetName='QtTest')][string]$QtTestDir,
    [Parameter(Mandatory,ParameterSetName='Portable')][switch]$Portable
)
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) -or
    (Get-Process -Id $PID).SessionId -eq 0) {
    throw 'Run in a non-elevated interactive session'
}
$runtime = (Resolve-Path -LiteralPath (Join-Path $Preview 'runtime')).Path
$python = (Resolve-Path -LiteralPath (Join-Path $runtime 'bin/python.exe')).Path
if ($Portable) {
    Write-Output 'Portable: empty PATH, skipping exercise_qml.py (requires QtTest)'
} else {
    $qt = (Resolve-Path -LiteralPath $QtTestDir).Path
    foreach ($file in 'QtTest.pyd', 'Qt6Test.dll') {
        if (!(Test-Path -LiteralPath (Join-Path $qt $file))) { throw "Missing $file" }
    }
}
$root = Join-Path $PSScriptRoot "../../evidence/preview-$([guid]::NewGuid())"
$root = (New-Item -ItemType Directory -Path $root -Force).FullName
Write-Output $root
$failed = @()
foreach ($test in 'build_inputs.py', 'player_package.py', 'profile_quick.py', 'discord_binding.py', 'diagnostics.py', '../route-parity.py', '../v050.py', '../tor-rescue.py',
                  '../standalone-policy.py', 'bridge_switch.py', 'offline_quick.py', 'supervise_quick.py', 'tun_guard.py', 'exercise_qml.py',
                  'atomic_settings.py', 'queue_quick.py', 'port_conflict.py', 'qr_quick.py', 'shell_quick.py', 'login_matrix.py', 'render_quick.py') {
    if ($Portable -and $test -eq 'exercise_qml.py') { continue }
    $name = [IO.Path]::GetFileNameWithoutExtension($test)
    $dir = (New-Item -ItemType Directory -Path (Join-Path $root $name)).FullName
    $start = [Diagnostics.ProcessStartInfo]::new($python)
    $start.WorkingDirectory = $runtime
    $start.UseShellExecute = $false
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $start.StandardOutputEncoding = $start.StandardErrorEncoding = [Text.Encoding]::UTF8
    foreach ($key in 'TEMP','TMP','LOCALAPPDATA','DARE_SNAPSHOT') {
        $start.EnvironmentVariables[$key] = $dir
    }
    if ($Portable) {
        $start.EnvironmentVariables['PATH'] = ''
        $start.EnvironmentVariables.Remove('DARE_QT_TEST_DIR')
    } else {
        $start.EnvironmentVariables['DARE_QT_TEST_DIR'] = $qt
    }
    $start.Arguments = '-B -X utf8 "' + (Join-Path $PSScriptRoot $test) + '"'
    $process = [Diagnostics.Process]::Start($start)
    try {
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        $finished = $process.WaitForExit(150000)
    } finally {
        if (!$process.HasExited) {
            if ($PSVersionTable.PSVersion.Major -ge 7) {
                $process.Kill($true)
            } else {
                & "$env:SystemRoot/System32/taskkill.exe" /PID $process.Id /T /F
            }
            $process.WaitForExit()
        }
        if ($stdout) { Set-Content "$dir/run.log" $stdout.Result -Encoding UTF8 }
        if ($stderr) { Set-Content "$dir/errors.log" $stderr.Result -Encoding UTF8 }
        $code = $process.ExitCode
        $process.Dispose()
    }
    # Python can return success even if a background thread raised an exception.
    $traceback = $stderr.Result -match '(?m)^(Exception in thread |Traceback \(most recent call last\):)'
    Write-Output "$name exit=$code finished=$finished traceback=$traceback"
    if (!$finished -or $code -ne 0 -or $traceback) { $failed += $name }
}
if ($failed.Count) { throw "Failed tests: $failed" }
