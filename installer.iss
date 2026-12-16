; Inno Setup script for HamSDR (needs Inno Setup 6.3 or later).
; Build with:  .\build_installer.ps1
; It packages the PyInstaller one-folder build in dist\HamSDR.

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
; Never change AppId: it is how upgrades find the previous install.
AppId={{7C1E5B0A-3F4D-4E8B-9A62-D5A1C8F0B347}
AppName=HamSDR
AppVersion={#AppVersion}
AppVerName=HamSDR {#AppVersion}
DefaultDirName={autopf}\HamSDR
DisableProgramGroupPage=yes
; Installs for all users by default; the user can choose "just me" (no admin needed).
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=assets\hamsdr.ico
UninstallDisplayIcon={app}\HamSDR.exe
OutputDir=dist\installer
OutputBaseFilename=HamSDR-{#AppVersion}-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
; Only offered when OmniRig is not already installed. Downloaded from the author's site at install time.
Name: "omnirig"; Description: "Download and install OmniRig (CAT rig control for Yaesu, Icom, Kenwood radios)"; GroupDescription: "Optional components:"; Check: not OmniRigInstalled

[InstallDelete]
; Clear the previous version's libraries so stale files do not survive an upgrade.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\HamSDR\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; AppUserModelID matches the one set in run_hamsdr.py, so pinned taskbar icons group correctly.
Name: "{autoprograms}\HamSDR"; Filename: "{app}\HamSDR.exe"; AppUserModelID: "HamSDR.App"
Name: "{autodesktop}\HamSDR"; Filename: "{app}\HamSDR.exe"; AppUserModelID: "HamSDR.App"; Tasks: desktopicon

[Run]
Filename: "{app}\HamSDR.exe"; Description: "{cm:LaunchProgram,HamSDR}"; Flags: nowait postinstall skipifsilent

; Settings, memories and recordings live in %USERPROFILE%\.hamsdr and are
; deliberately left in place on uninstall.

[Code]
const
  OmniRigUrl = 'http://www.dxatlas.com/OmniRig/Files/OmniRig.zip';
  OmniRigSha256 = '46654ec3ba2fe9ff23a21edaa657c46e0e9867b62b254968a3c4436dd81531a8';
  OmniRigPage = 'http://www.dxatlas.com/omnirig/';
  SdrplayPage = 'https://www.sdrplay.com/api/';

var
  DownloadPage: TDownloadWizardPage;

function OmniRigInstalled: Boolean;
begin
  Result := RegKeyExists(HKEY_CLASSES_ROOT, 'OmniRig.OmniRigX');
end;

procedure InitializeWizard;
begin
  DownloadPage := CreateDownloadPage('Downloading OmniRig', 'Please wait...', nil);
end;

procedure OpenUrl(const Url: String);
var
  ErrorCode: Integer;
begin
  ShellExec('open', Url, '', '', SW_SHOWNORMAL, ewNoWait, ErrorCode);
end;

{ Downloads OmniRig.zip, unpacks it and runs OmniRig's own installer (it shows its own wizard). }
procedure InstallOmniRig;
var
  Zip, Dir, Cmd: String;
  ResultCode: Integer;
  Ok: Boolean;
begin
  Ok := False;
  Zip := ExpandConstant('{tmp}\OmniRig.zip');
  Dir := ExpandConstant('{tmp}\OmniRig');
  Cmd := '-NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath ''' + Zip +
         ''' -DestinationPath ''' + Dir + ''' -Force"';
  DownloadPage.Clear;
  DownloadPage.Add(OmniRigUrl, 'OmniRig.zip', OmniRigSha256);
  DownloadPage.Show;
  try
    try
      DownloadPage.Download;
      Exec('powershell.exe', Cmd, '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
      if (ResultCode = 0) and FileExists(Dir + '\OmniRigSetup.exe') then
        Ok := Exec(Dir + '\OmniRigSetup.exe', '', Dir, SW_SHOWNORMAL, ewWaitUntilTerminated, ResultCode);
    except
      Ok := False;
    end;
  finally
    DownloadPage.Hide;
  end;
  if not Ok then
    if SuppressibleMsgBox('OmniRig could not be downloaded or installed.' + #13#10#13#10 +
         'Open the OmniRig download page to install it manually?',
         mbError, MB_YESNO, IDNO) = IDYES then
      OpenUrl(OmniRigPage);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep <> ssPostInstall then Exit;

  if WizardIsTaskSelected('omnirig') then
    InstallOmniRig;

  { The SDRplay API is SDRplay's proprietary driver, so it is neither bundled nor downloaded
    here. Send the user to SDRplay's own download page, where they accept its licence. }
  if not FileExists(ExpandConstant('{commonpf}\SDRplay\API\x64\sdrplay_api.dll')) then
    if SuppressibleMsgBox('The SDRplay API was not found.' + #13#10#13#10 +
         'It is required for SDRplay RSP receivers (install API 3.x). HamSDR still runs ' +
         'with the simulator and IQ file playback without it.' + #13#10#13#10 +
         'Open the SDRplay download page now?',
         mbInformation, MB_YESNO, IDNO) = IDYES then
      OpenUrl(SdrplayPage);
end;
