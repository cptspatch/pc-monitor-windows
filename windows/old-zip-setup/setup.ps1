# PC Monitor one-time setup (run through Setup.cmd, which asks for admin rights once).
#  1. Removes the "downloaded from the internet" mark from the extracted files.
#  2. Installs the PawnIO driver, which LibreHardwareMonitor needs to read CPU sensors.
#  3. Creates the "PC Monitor" scheduled task that runs the app with admin rights:
#     starting a task you own does not show a UAC prompt, so the shortcuts never ask.
#  4. Creates Desktop and Start menu shortcuts.
# Uninstall.cmd runs this with -Uninstall to undo 3 and 4 (and optionally 2).
param([switch]$Uninstall)

$ErrorActionPreference = 'Stop'
$Root      = Split-Path -Parent $PSScriptRoot
$AppDir    = Join-Path $Root 'app'
$Pythonw   = Join-Path $Root 'runtime\python\pythonw.exe'
$App       = Join-Path $AppDir 'app.py'
$Launch    = Join-Path $AppDir 'launch.pyw'
$Icon      = Join-Path $Root 'runtime\pcmonitor.ico'
$PawnSetup = Join-Path $Root 'runtime\pawnio\PawnIO_setup.exe'
$PawnKey   = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\PawnIO'
$Task      = 'PC Monitor'
$LoginTask = 'PC Monitor (at sign-in)'
$Links     = @((Join-Path $env:PUBLIC 'Desktop\PC Monitor.lnk'),
               (Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs\PC Monitor.lnk'))

function Say([string]$Text, [string]$Color = 'Gray') { Write-Host $Text -ForegroundColor $Color }
function Ask([string]$Question, [bool]$Default) {
    $hint = if ($Default) { '[Y/n]' } else { '[y/N]' }
    $a = Read-Host "$Question $hint"
    if ([string]::IsNullOrWhiteSpace($a)) { return $Default }
    return $a.Trim().ToLower().StartsWith('y')
}
function Stop-PcMonitor {
    Get-Process pythonw, python -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -and $_.Path.StartsWith((Join-Path $Root 'runtime'), 'OrdinalIgnoreCase') } |
        Stop-Process -Force -ErrorAction SilentlyContinue
}

# ------------------------------------------------------------------ uninstall
if ($Uninstall) {
    Say 'Removing PC Monitor...' Cyan
    Stop-PcMonitor
    foreach ($t in $Task, $LoginTask) {
        Unregister-ScheduledTask -TaskName $t -Confirm:$false -ErrorAction SilentlyContinue
    }
    foreach ($l in $Links) { Remove-Item -LiteralPath $l -ErrorAction SilentlyContinue }
    Remove-Item -LiteralPath (Join-Path $env:LOCALAPPDATA 'PCMonitor') -Recurse -Force -ErrorAction SilentlyContinue
    Say 'Removed the scheduled task, the shortcuts and the saved settings.' Green
    if ((Test-Path $PawnKey) -and (Ask 'Also remove the PawnIO driver? Keep it if you use LibreHardwareMonitor, FanControl or similar tools.' $false)) {
        $p = Start-Process -FilePath $PawnSetup -ArgumentList '-uninstall', '-silent' -Wait -PassThru
        if ($p.ExitCode -eq 0) { Say 'PawnIO removed.' Green } else { Say "PawnIO uninstall returned code $($p.ExitCode). You can remove it from Settings > Apps." Yellow }
    }
    Say ''
    Say "Done. You can now delete the folder: $Root" Green
    exit 0
}

# ------------------------------------------------------------------ install
Say 'PC Monitor setup' Cyan
Say "Folder: $Root"
if ($Root -match '\\(Temp|INetCache)\\' -or -not (Test-Path $Pythonw)) {
    Say ''
    Say 'It looks like this is running from inside the zip file.' Red
    Say 'Right-click the zip > Extract All..., pick a permanent folder (for example Documents),' Red
    Say 'then run Setup.cmd from the extracted folder.' Red
    exit 1
}
Say '(If you move this folder later, run Setup.cmd again.)'
Say ''

Say '1/4  Unblocking the downloaded files...'
Get-ChildItem -LiteralPath $Root -Recurse -File | Unblock-File

Say '2/4  PawnIO driver (lets PC Monitor read CPU temperature and power)...'
$want = [version](Get-Content (Join-Path $Root 'runtime\pawnio\version.txt') -Raw).Trim()
$have = $null
if (Test-Path $PawnKey) {
    try { $have = [version]((Get-ItemProperty $PawnKey).DisplayVersion) } catch { $have = [version]'0.0' }
}
if ($have -and $have -ge $want) {
    Say "     already installed (version $have)." Green
} else {
    if ($have) {
        Say "     updating PawnIO $have to $want..."
        Start-Process -FilePath $PawnSetup -ArgumentList '-uninstall', '-silent' -Wait | Out-Null
    }
    $p = Start-Process -FilePath $PawnSetup -ArgumentList '-install', '-silent' -Wait -PassThru
    if ($p.ExitCode -eq 0 -and (Test-Path $PawnKey)) {
        Say '     installed.' Green
    } else {
        Say "     PawnIO setup returned code $($p.ExitCode). PC Monitor will still work, but without" Yellow
        Say '     CPU temperature and power. You can retry by running Setup.cmd again.' Yellow
    }
}

Say '3/4  Creating the PC Monitor task (runs it as administrator without asking each time)...'
$user = (Get-CimInstance Win32_ComputerSystem).UserName   # the signed-in user, even if an admin account elevated this
if (-not $user) { $user = "$env:USERDOMAIN\$env:USERNAME" }
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
$action = New-ScheduledTaskAction -Execute $Pythonw -Argument "`"$App`"" -WorkingDirectory $AppDir
Register-ScheduledTask -TaskName $Task -Action $action -Principal $principal -Settings $settings `
    -Description 'Starts PC Monitor with admin rights (needed for CPU temperature and FPS capture).' -Force | Out-Null
Say "     done (for $user)." Green

if (Ask '     Start PC Monitor automatically, minimized, when you sign in?' $false) {
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
    $trigger.Delay = 'PT20S'
    $loginAction = New-ScheduledTaskAction -Execute $Pythonw -Argument "`"$App`" --minimized" -WorkingDirectory $AppDir
    Register-ScheduledTask -TaskName $LoginTask -Action $loginAction -Trigger $trigger -Principal $principal `
        -Settings $settings -Description 'Starts PC Monitor minimized at sign-in.' -Force | Out-Null
    Say '     it will start at sign-in.' Green
} else {
    Unregister-ScheduledTask -TaskName $LoginTask -Confirm:$false -ErrorAction SilentlyContinue
}

Say '4/4  Creating Desktop and Start menu shortcuts...'
$shell = New-Object -ComObject WScript.Shell
foreach ($l in $Links) {
    $s = $shell.CreateShortcut($l)
    $s.TargetPath = $Pythonw
    $s.Arguments = "`"$Launch`""
    $s.WorkingDirectory = $AppDir
    $s.IconLocation = "$Icon,0"
    $s.Description = 'PC Monitor: CPU, GPU and FPS while you play'
    $s.Save()
}
Say '     done.' Green

Say ''
Say 'Setup complete. Open PC Monitor from the Desktop or the Start menu.' Green
if (Ask 'Start PC Monitor now?' $true) {
    Stop-PcMonitor
    Start-ScheduledTask -TaskName $Task
}
