; PC Monitor installer (Inno Setup 6). build.sh compiles it under Wine with:
;   ISCC /DAppVer=x.y.z /DPawnVer=x.y.z /DSrc=<dist\PC-Monitor> /O<dist> pcmonitor.iss
; One admin prompt, then:
;   - copies the app to Program Files (admin-only folder: the elevated task runs from it)
;   - installs or updates the PawnIO driver (CPU sensors)
;   - registers the "PC Monitor" scheduled task (runs elevated, so shortcuts never prompt)
;     and, if ticked, "PC Monitor (at sign-in)"
;   - if ticked (2.0+), lets phones on the home network view the dashboard: sets
;     HKLM\SOFTWARE\PC Monitor\PhoneAccess (read by phone.py) and adds a firewall rule
;   - creates Start menu / Desktop shortcuts (and a Read me) and an Apps & features entry
; Upgrades: same AppId, so a newer Setup.exe installs over an older one in place. Inno
; remembers the ticked tasks; a task new in this version starts at its default.
; No PowerShell and no script files: plain installer steps, which antivirus is fine with.

#ifndef AppVer
  #define AppVer "0.0.0"
#endif
#ifndef PawnVer
  #define PawnVer "0.0.0"
#endif
#ifndef Src
  #define Src "..\dist\PC-Monitor"
#endif

[Setup]
AppId={{6F2B9C41-8E7A-4D3B-A6C1-5B0E9F4D2A71}
AppName=PC Monitor
AppVersion={#AppVer}
AppVerName=PC Monitor {#AppVer}
VersionInfoVersion={#AppVer}
VersionInfoDescription=PC Monitor Setup
VersionInfoProductName=PC Monitor
DefaultDirName={autopf}\PC Monitor
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputBaseFilename=PC-Monitor-Setup
SetupIconFile=pcmonitor.ico
UninstallDisplayIcon={app}\runtime\pcmonitor.ico
UninstallDisplayName=PC Monitor
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
UsedUserAreasWarning=no

[Tasks]
Name: desktopicon; Description: "Put a PC Monitor shortcut on the desktop"
Name: phone; Description: "Let me view PC Monitor on my phone (same Wi-Fi)"
Name: autostart; Description: "Start PC Monitor automatically (minimized) when I sign in"; Flags: unchecked

[Registry]
; phone.py reads this. Written either way, so unticking it on a reinstall turns it off.
Root: HKLM; Subkey: "SOFTWARE\PC Monitor"; Flags: uninsdeletekey
Root: HKLM; Subkey: "SOFTWARE\PC Monitor"; ValueType: dword; ValueName: "PhoneAccess"; \
  ValueData: 1; Tasks: phone
Root: HKLM; Subkey: "SOFTWARE\PC Monitor"; ValueType: dword; ValueName: "PhoneAccess"; \
  ValueData: 0; Tasks: not phone

[InstallDelete]
; clean upgrade: no leftovers from an older version
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\licenses"

[Files]
Source: "{#Src}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\PC Monitor"; Filename: "{app}\runtime\python\pythonw.exe"; \
  Parameters: """{app}\app\launch.pyw"""; WorkingDir: "{app}\app"; \
  IconFilename: "{app}\runtime\pcmonitor.ico"; Comment: "PC Monitor: CPU, GPU and FPS while you play"
Name: "{autodesktop}\PC Monitor"; Filename: "{app}\runtime\python\pythonw.exe"; \
  Parameters: """{app}\app\launch.pyw"""; WorkingDir: "{app}\app"; \
  IconFilename: "{app}\runtime\pcmonitor.ico"; Comment: "PC Monitor: CPU, GPU and FPS while you play"; \
  Tasks: desktopicon
Name: "{autoprograms}\PC Monitor - Read me"; Filename: "{app}\README.txt"; \
  Comment: "How to use PC Monitor, view it on your phone, and get help"

[Run]
Filename: "{app}\runtime\python\pythonw.exe"; Parameters: """{app}\app\launch.pyw"""; \
  WorkingDir: "{app}\app"; Description: "Start PC Monitor now"; \
  Flags: postinstall nowait skipifsilent runasoriginaluser

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
const
  TaskMain = 'PC Monitor';
  TaskLogin = 'PC Monitor (at sign-in)';
  FirewallRule = 'PC Monitor (phone access)';
  PawnKey = 'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\PawnIO';

{ ---------------------------------------------------------------- helpers }

function XmlEsc(S: String): String;
begin
  StringChangeEx(S, '&', '&amp;', True);
  StringChangeEx(S, '<', '&lt;', True);
  StringChangeEx(S, '>', '&gt;', True);
  StringChangeEx(S, '"', '&quot;', True);
  Result := S;
end;

{ The signed-in user. If a standard user typed an admin's password at the UAC prompt,
  this installer runs as that admin, but the tasks must belong to the person at the PC. }
function SignedInUser: String;
var
  Wmi, Items, Item: Variant;
  I: Integer;
begin
  Result := '';
  try
    Wmi := CreateOleObject('WbemScripting.SWbemLocator');
    Items := Wmi.ConnectServer('.', 'root\CIMV2').ExecQuery('SELECT UserName FROM Win32_ComputerSystem');
    for I := 0 to Items.Count - 1 do begin
      Item := Items.ItemIndex(I);
      if not VarIsNull(Item.UserName) then Result := Item.UserName;
    end;
  except
    Log('WMI user lookup failed: ' + GetExceptionMessage);
  end;
  if Result = '' then Result := GetEnv('USERDOMAIN') + '\' + GetUserNameString;
  Log('Tasks will run as ' + Result);
end;

{ Stops PC Monitor if it's running from this install folder (needed to replace its files). }
procedure StopPcMonitor;
var
  Wmi, Items, Item: Variant;
  I: Integer;
  Dir, Path: String;
begin
  Dir := Lowercase(ExpandConstant('{app}') + '\');
  try
    Wmi := CreateOleObject('WbemScripting.SWbemLocator');
    Items := Wmi.ConnectServer('.', 'root\CIMV2').ExecQuery(
      'SELECT ProcessId, ExecutablePath FROM Win32_Process WHERE Name = ''pythonw.exe'' ' +
      'OR Name = ''python.exe'' OR Name = ''PresentMon.exe''');
    for I := 0 to Items.Count - 1 do begin
      Item := Items.ItemIndex(I);
      if VarIsNull(Item.ExecutablePath) then Continue;
      Path := Item.ExecutablePath;
      Path := Lowercase(Path);
      if Copy(Path, 1, Length(Dir)) = Dir then begin
        Log('Stopping ' + Path);
        Item.Terminate;
      end;
    end;
  except
    Log('Could not stop running PC Monitor: ' + GetExceptionMessage);
  end;
  Sleep(500);
end;

{ ---------------------------------------------------------------- scheduled tasks }

function TaskXml(User, Args, Description: String; AtLogon: Boolean): String;
var
  Triggers: String;
begin
  Triggers := '';
  if AtLogon then
    Triggers := '<Triggers><LogonTrigger><UserId>' + XmlEsc(User) + '</UserId>' +
                '<Delay>PT20S</Delay></LogonTrigger></Triggers>';
  Result :=
    '<?xml version="1.0" encoding="UTF-16"?>' +
    '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">' +
    '<RegistrationInfo><Description>' + XmlEsc(Description) + '</Description></RegistrationInfo>' +
    Triggers +
    '<Principals><Principal id="Author"><UserId>' + XmlEsc(User) + '</UserId>' +
    '<LogonType>InteractiveToken</LogonType><RunLevel>HighestAvailable</RunLevel></Principal></Principals>' +
    '<Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>' +
    '<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>' +
    '<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>' +
    '<ExecutionTimeLimit>PT0S</ExecutionTimeLimit></Settings>' +
    '<Actions Context="Author"><Exec>' +
    '<Command>' + XmlEsc(ExpandConstant('{app}\runtime\python\pythonw.exe')) + '</Command>' +
    '<Arguments>' + XmlEsc(Args) + '</Arguments>' +
    '<WorkingDirectory>' + XmlEsc(ExpandConstant('{app}\app')) + '</WorkingDirectory>' +
    '</Exec></Actions></Task>';
end;

function RunSchtasks(Params: String): Boolean;
var
  Code: Integer;
begin
  Result := Exec(ExpandConstant('{sys}\schtasks.exe'), Params, '', SW_HIDE, ewWaitUntilTerminated, Code)
            and (Code = 0);
  Log('schtasks ' + Params + ' -> ' + IntToStr(Code));
end;

{ Task Scheduler API with the full XML (no time limit, runs on battery). If that fails,
  schtasks.exe with the settings its command line allows. }
function RegisterTask(Name, User, Args, Description: String; AtLogon: Boolean): Boolean;
var
  Svc: Variant;
  Cmd, Sched: String;
begin
  Result := False;
  try
    Svc := CreateOleObject('Schedule.Service');
    Svc.Connect;
    { 6 = create or update, 3 = interactive token (no password stored) }
    Svc.GetFolder('\').RegisterTask(Name, TaskXml(User, Args, Description, AtLogon), 6, Null, Null, 3);
    Result := True;
    Log('Registered task ' + Name);
    Exit;
  except
    Log('Task Scheduler API failed for ' + Name + ': ' + GetExceptionMessage + '; trying schtasks');
  end;
  Cmd := '"' + ExpandConstant('{app}\runtime\python\pythonw.exe') + '" ' + Args;
  StringChangeEx(Cmd, '"', '\"', True);    { quotes inside /TR are written \" }
  if AtLogon then Sched := '/SC ONLOGON /DELAY 0000:20' else Sched := '/SC ONCE /ST 00:00';   { started by the shortcut, not by time }
  Result := RunSchtasks('/Create /F /TN "' + Name + '" /TR "' + Cmd + '" ' + Sched +
                        ' /RL HIGHEST /IT /RU "' + User + '"');
end;

procedure DeleteTask(Name: String);
var
  Svc: Variant;
begin
  try
    Svc := CreateOleObject('Schedule.Service');
    Svc.Connect;
    Svc.GetFolder('\').DeleteTask(Name, 0);
    Log('Deleted task ' + Name);
  except
    RunSchtasks('/Delete /F /TN "' + Name + '"');   { API unavailable, or no such task: fine }
  end;
end;

{ ---------------------------------------------------------------- PawnIO driver }

function PawnInstalledVersion: String;
begin
  if not RegQueryStringValue(HKLM, PawnKey, 'DisplayVersion', Result) then Result := '';
end;

function RunPawn(Params: String): Integer;
begin
  if not Exec(ExpandConstant('{app}\runtime\pawnio\PawnIO_setup.exe'), Params, '',
              SW_HIDE, ewWaitUntilTerminated, Result) then
    Result := -1;
  Log('PawnIO_setup ' + Params + ' -> ' + IntToStr(Result));
end;

{ Returns '' on success, or a message for the user. }
function InstallPawnIO: String;
var
  Have: String;
  HaveV, WantV: Int64;
  Code: Integer;
begin
  Result := '';
  Have := PawnInstalledVersion;
  if Have <> '' then begin
    if not StrToVersion(Have, HaveV) then HaveV := 0;
    if not StrToVersion('{#PawnVer}', WantV) then WantV := 0;
    if ComparePackedVersion(HaveV, WantV) >= 0 then begin
      Log('PawnIO ' + Have + ' already installed');
      Exit;
    end;
    RunPawn('-uninstall -silent');   { update: the PawnIO installer won't upgrade in place }
  end;
  Code := RunPawn('-install -silent');
  if (Code <> 0) or (PawnInstalledVersion = '') then
    Result := 'The PawnIO sensor driver could not be installed (code ' + IntToStr(Code) + ').' + #13#10 +
              'PC Monitor will still work, but without CPU temperature and power.' + #13#10 +
              'Running this installer again may fix it.';
end;

{ ---------------------------------------------------------------- phone access firewall rule }

function RunNetsh(Params: String): Boolean;
var
  Code: Integer;
begin
  Result := Exec(ExpandConstant('{sys}\netsh.exe'), 'advfirewall firewall ' + Params, '',
                 SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
  Log('netsh advfirewall firewall ' + Params + ' -> ' + IntToStr(Code));
end;

procedure RemoveFirewallRule;
begin
  RunNetsh('delete rule name="' + FirewallRule + '"');   { fails harmlessly if absent }
end;

{ Lets devices on the same local network (remoteip=localsubnet) reach PC Monitor's
  pythonw.exe, on any network profile: many home PCs have their network set to
  "Public", and a private-only rule would silently not work there. }
function AddFirewallRule: Boolean;
begin
  RemoveFirewallRule;   { no duplicates on reinstall }
  Result := RunNetsh('add rule name="' + FirewallRule + '" dir=in action=allow ' +
    'program="' + ExpandConstant('{app}\runtime\python\pythonw.exe') + '" protocol=TCP ' +
    'remoteip=localsubnet profile=any enable=yes ' +
    'description="Lets phones on your home network view the PC Monitor dashboard."');
end;

{ ---------------------------------------------------------------- install steps }

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopPcMonitor;
  Result := '';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  User, Problems, Msg: String;
begin
  if CurStep <> ssPostInstall then Exit;
  Problems := '';

  WizardForm.StatusLabel.Caption := 'Installing the PawnIO sensor driver...';
  Msg := InstallPawnIO;
  if Msg <> '' then Problems := Problems + Msg + #13#10#13#10;

  WizardForm.StatusLabel.Caption := 'Setting up PC Monitor to run without admin prompts...';
  User := SignedInUser;
  if not RegisterTask(TaskMain, User, '"' + ExpandConstant('{app}\app\app.py') + '"',
      'Starts PC Monitor with admin rights (needed for CPU temperature and FPS capture).', False) then
    Problems := Problems + 'Could not create the PC Monitor task: PC Monitor will ask for admin ' +
                'rights each time you open it.' + #13#10#13#10;
  if WizardIsTaskSelected('autostart') then
    RegisterTask(TaskLogin, User, '"' + ExpandConstant('{app}\app\app.py') + '" --minimized',
      'Starts PC Monitor minimized at sign-in.', True)
  else
    DeleteTask(TaskLogin);

  WizardForm.StatusLabel.Caption := 'Setting up phone viewing...';
  if WizardIsTaskSelected('phone') then begin
    if not AddFirewallRule then
      Problems := Problems + 'Could not add the firewall rule for phone viewing: your phone ' +
                  'may not be able to connect.' + #13#10#13#10;
  end else
    RemoveFirewallRule;

  if (Problems <> '') and not WizardSilent then
    MsgBox(Trim(Problems), mbInformation, MB_OK);
end;

{ ---------------------------------------------------------------- uninstall }

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep <> usUninstall then Exit;
  StopPcMonitor;
  DeleteTask(TaskMain);
  DeleteTask(TaskLogin);
  RemoveFirewallRule;
  DelTree(ExpandConstant('{localappdata}\PCMonitor'), True, True, True);
  if (PawnInstalledVersion <> '') and not UninstallSilent then
    if MsgBox('Also remove the PawnIO driver?' + #13#10#13#10 +
              'Keep it if you use LibreHardwareMonitor, FanControl or similar tools.',
              mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      RunPawn('-uninstall -silent');
end;
