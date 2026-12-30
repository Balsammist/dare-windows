#requires -Version 7.0
# A03/Z01. Run each real launcher with the same disposable settings, offline.
param(
    [Parameter(Mandatory)][string]$Previous,
    [Parameter(Mandatory)][string]$Candidate
)
$ErrorActionPreference = 'Stop'
$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) -or
    (Get-Process -Id $PID).SessionId -eq 0) {
    throw 'Run from a non-elevated interactive session'
}
$old = (Resolve-Path -LiteralPath $Previous).Path
$new = (Resolve-Path -LiteralPath $Candidate).Path
if ($old -eq $new) { throw 'Choose two different portable installations' }
foreach ($root in $old, $new) {
    foreach ($name in 'Dare.exe', 'runtime/bin/python.exe', 'runtime/bin/pythonw.exe') {
        if (!(Test-Path -LiteralPath (Join-Path $root $name) -PathType Leaf)) { throw "Missing $name" }
    }
}
$scratch = (New-Item -ItemType Directory -Path (Join-Path $PSScriptRoot "../../evidence/upgrade-$([guid]::NewGuid())") -Force).FullName
Write-Output $scratch

function New-DareTestStart([string]$Path) {
    $info = [Diagnostics.ProcessStartInfo]::new($Path)
    $info.WorkingDirectory = $scratch
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    foreach ($key in 'LOCALAPPDATA','APPDATA','TEMP','TMP','USERPROFILE') {
        $info.Environment[$key] = $scratch
    }
    $info.Environment['PATH'] = ''
    return $info
}

function Test-DareSettings([string]$Root, [string]$Mode) {
    $info = New-DareTestStart (Join-Path $Root 'runtime/bin/python.exe')
    $code = @'
import os, sys
from pathlib import Path
scratch = Path(os.environ['LOCALAPPDATA'])
os.environ['LOCALAPPDATA'] = str(scratch / 'Dare Quick')
from model import STATE, load, save, validate
assert STATE.is_relative_to(scratch)
if sys.argv[1] == 'seed':
    assert not (STATE / 'settings.json').exists()
    config = dict(load(), close_action='quit', tray=False, zones=False,
                  history=True, probes=False, tor=False, warp=False, tun=False)
    validate(config)
    save(STATE / 'settings.json', config)
config = load()
assert config['close_action'] == 'quit' and config['history']
assert not any(config[key] for key in ('tray', 'zones', 'probes', 'tor', 'warp', 'tun'))
assert not config['profiles'] and not config['bridges']
'@
    foreach ($arg in '-I','-B','-X','utf8','-c',$code,$Mode) { $info.ArgumentList.Add($arg) }
    $process = [Diagnostics.Process]::Start($info)
    try {
        if (!$process.WaitForExit(15000) -or $process.ExitCode) { throw "Profile check failed: $Mode" }
    } finally {
        if (!$process.HasExited) { $process.Kill($true); $process.WaitForExit(5000) | Out-Null }
        $process.Dispose()
    }
}

function Test-DareLauncher([string]$Root, [string]$Label) {
    $info = New-DareTestStart (Join-Path $Root 'Dare.exe')
    $python = Join-Path $Root 'runtime\bin\pythonw.exe'
    $watch = [Diagnostics.Stopwatch]::StartNew()
    $launchers = @()
    $gui = $null
    try {
        foreach ($attempt in 1,2) {
            $launcher = [Diagnostics.Process]::Start($info)
            $launchers += $launcher
            if (!$launcher.WaitForExit(8000) -or $launcher.ExitCode) { throw 'Launcher failed' }
            if ($attempt -eq 1) {
                while ($watch.Elapsed.TotalSeconds -lt 25) {
                    if (!$gui) {
                        $child = Get-CimInstance Win32_Process -Filter "ParentProcessId=$($launcher.Id) AND Name='pythonw.exe'" |
                            Where-Object ExecutablePath -eq $python | Select-Object -First 1
                        if ($child) { $gui = Get-Process -Id $child.ProcessId }
                    }
                    if ($gui) {
                        $gui.Refresh()
                        if ($gui.HasExited) { throw 'Unexpected GUI exit' }
                        if ($gui.MainWindowHandle -and $gui.MainWindowTitle -eq 'Dare' -and $gui.Responding) { break }
                    }
                    Start-Sleep -Milliseconds 200
                }
                if (!$gui -or !$gui.MainWindowHandle -or !$gui.Responding -or $gui.MainWindowTitle -ne 'Dare') {
                    throw 'Window unavailable'
                }
                Write-Output "$Label window ready in $($watch.ElapsedMilliseconds) ms, PID $($gui.Id)"
            }
        }
        Start-Sleep -Milliseconds 2000
        $gui.Refresh()
        $remaining = @(Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
            Where-Object { $_.ParentProcessId -in $launchers.Id -and $_.ExecutablePath -eq $python })
        if ($remaining.Count -ne 1 -or $remaining[0].ProcessId -ne $gui.Id -or !$gui.Responding) {
            throw 'Second launch did not leave one responsive window'
        }
        if (!$gui.CloseMainWindow() -or !$gui.WaitForExit(10000) -or $gui.ExitCode) { throw 'Unclean GUI exit' }
        Write-Output "$Label single instance and clean shutdown OK"
    } finally {
        foreach ($owner in $launchers) {
            if (!$owner.HasExited) { $owner.Kill($true); $owner.WaitForExit(5000) | Out-Null }
            Get-CimInstance Win32_Process -Filter "ParentProcessId=$($owner.Id) AND Name='pythonw.exe'" |
                Where-Object { $_.ExecutablePath -eq $python -and $_.CreationDate -ge $owner.StartTime } |
                ForEach-Object {
                    $left = Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue
                    if ($left -and $left.Path -eq $python) {
                        $left.Kill($true)
                        if (!$left.WaitForExit(5000)) { throw 'Test GUI cleanup timed out' }
                    }
                }
            $owner.Dispose()
        }
        if ($gui) { $gui.Dispose() }
    }
}

Test-DareSettings $old 'seed'
foreach ($step in 'previous','candidate','rollback') {
    $root = if ($step -eq 'candidate') { $new } else { $old }
    Test-DareLauncher $root $step
    Test-DareSettings $root 'check'
}
Write-Output 'Offline side-by-side upgrade and rollback preserved the test settings'
