; Makes the installer from dist\Lyric Overlay (see build.bat) with Inno Setup 6.7 or newer:
;   ISCC /DVersion=1.2.3 installer.iss          Lyric-Overlay-Setup.exe
;   ISCC /DVersion=1.2.3 /DML installer.iss     Lyric-Overlay-Setup-Machine-Learning.exe
; Both install to the same place, so installing one over the other switches versions and keeps the settings.
#ifndef Version
  #define Version "0.0.0"
#endif

[Setup]
AppId={{6B0E5C1B-6B7E-4D0F-9C55-2D1D7A1C0E42}
AppName=Lyric Overlay
AppVersion={#Version}
AppVerName=Lyric Overlay {#Version}
AppPublisher=bigguydunk
AppPublisherURL=https://github.com/bigguydunk/lyric-overlay
; for the current user only: needs no administrator, and the program can save its settings next to itself
PrivilegesRequired=lowest
DefaultDirName={autopf}\Lyric Overlay
DisableProgramGroupPage=yes
DisableReadyPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
WizardStyle=modern dynamic
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\Lyric Overlay.exe
UninstallDisplayName=Lyric Overlay
OutputDir=dist
Compression=lzma2
SolidCompression=yes
#ifdef ML
OutputBaseFilename=Lyric-Overlay-Setup-Machine-Learning
#else
OutputBaseFilename=Lyric-Overlay-Setup
#endif

[Tasks]
Name: desktopicon; Description: "Add a desktop shortcut"; Flags: unchecked
Name: startup; Description: "Start with Windows"; Flags: unchecked

[InstallDelete]
; the previous version's files
Type: filesandordirs; Name: "{app}\_internal"
; speech models of 1.1.1 and older, which newer versions can't use
Type: filesandordirs; Name: "{app}\models\hub"
Type: filesandordirs; Name: "{app}\models\xet"

[Files]
Source: "dist\Lyric Overlay\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Lyric Overlay"; Filename: "{app}\Lyric Overlay.exe"
Name: "{autodesktop}\Lyric Overlay"; Filename: "{app}\Lyric Overlay.exe"; Tasks: desktopicon
Name: "{userstartup}\Lyric Overlay"; Filename: "{app}\Lyric Overlay.exe"; Tasks: startup

[Run]
Filename: "{app}\Lyric Overlay.exe"; Description: "Open Lyric Overlay"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: files; Name: "{app}\settings.json"
Type: files; Name: "{app}\overlay.log"
Type: filesandordirs; Name: "{app}\learned"
Type: filesandordirs; Name: "{app}\models"
Type: dirifempty; Name: "{app}"

[Code]
procedure CloseOverlay;
var
  Code: Integer;
begin
  // settings are saved as they change, so nothing is lost
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /t /im "Lyric Overlay.exe"', '', SW_HIDE, ewWaitUntilTerminated, Code);
  if Code = 0 then
    Sleep(500);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  CloseOverlay;
  Result := '';
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step = usUninstall then
    CloseOverlay;
end;
