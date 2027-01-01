# Run only in the interactive user's session. No password or elevated token.
param([Parameter(Mandatory)][string]$Launcher, [ValidateSet('Enable','Disable')][string]$Mode)
$ErrorActionPreference = 'Stop'
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$name = "Dare Quick Start $sid"
$service = New-Object -ComObject Schedule.Service
$service.Connect()
$root = $service.GetFolder('\')
$tag = 'Dare Windows user logon v1'
$existing = $null
try { $existing = $root.GetTask($name) } catch {
    if ($_.Exception.HResult -ne -2147024894) { throw }
}
if ($existing) {
    $old = $existing.Definition
    if ($old.RegistrationInfo.Description -ne $tag -or $old.Actions.Count -ne 1 -or
        $old.Actions.Item(1).Arguments -ne '--login' -or $old.Principal.RunLevel -ne 0) { throw 'Unexpected task' }
}
if ($Mode -eq 'Disable') {
    if ($existing -and $old.Actions.Item(1).Path -eq $Launcher) { $root.DeleteTask($name, 0) }
    exit 0
}
if (!(Test-Path -LiteralPath $Launcher -PathType Leaf)) { throw 'Missing launcher' }
$def = $service.NewTask(0)
$def.RegistrationInfo.Description = $tag
$def.Principal.UserId = $sid
$def.Principal.LogonType = 3
$def.Principal.RunLevel = 0
$def.Settings.DisallowStartIfOnBatteries = $false
$def.Settings.StopIfGoingOnBatteries = $false
$def.Settings.ExecutionTimeLimit = 'PT0S'
$def.Settings.Priority = 5
$trigger = $def.Triggers.Create(9)
$trigger.UserId = $sid
$action = $def.Actions.Create(0)
$action.Path = $Launcher
$action.Arguments = '--login'
$action.WorkingDirectory = Split-Path -Parent $Launcher
$modeFlag = if ($existing) {4} else {2}
$null = $root.RegisterTaskDefinition($name,$def,$modeFlag,$sid,$null,3,$null)
