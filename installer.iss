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

; Settings, memories, logbook and recordings live in %USERPROFILE%\.hamsdr and are
; deliberately left in place on uninstall.

[Code]
procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and
     not FileExists(ExpandConstant('{commonpf}\SDRplay\API\x64\sdrplay_api.dll')) then
    SuppressibleMsgBox('The SDRplay API was not found.' + #13#10#13#10 +
      'To use an SDRplay RSP receiver, install API 3.x from sdrplay.com. ' +
      'HamSDR will still run with the simulator and IQ file playback.',
      mbInformation, MB_OK, IDOK);
end;
