; Makes the installer from dist\Show Your Lyrics (see build.bat) with Inno Setup 6.7 or newer:
;   ISCC /DVersion=1.2.3 installer.iss          Show-Your-Lyrics-Setup.exe
;   ISCC /DVersion=1.2.3 /DML installer.iss     Show-Your-Lyrics-Setup-Machine-Learning.exe
; Both install to the same place, so installing one over the other switches versions and keeps the settings.
#ifndef Version
  #define Version "0.0.0"
#endif

[Setup]
AppId={{6B0E5C1B-6B7E-4D0F-9C55-2D1D7A1C0E42}
AppName=Show Your Lyrics
AppVersion={#Version}
AppVerName=Show Your Lyrics {#Version}
AppPublisher=bigguydunk
AppPublisherURL=https://github.com/bigguydunk/show-your-lyrics
; for the current user only: needs no administrator, and the program can save its settings next to itself
PrivilegesRequired=lowest
DefaultDirName={autopf}\Show Your Lyrics
DisableProgramGroupPage=yes
DisableReadyPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
WizardStyle=modern dynamic
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\Show Your Lyrics.exe
UninstallDisplayName=Show Your Lyrics
OutputDir=dist
Compression=lzma2
SolidCompression=yes
#ifdef ML
OutputBaseFilename=Show-Your-Lyrics-Setup-Machine-Learning
#else
OutputBaseFilename=Show-Your-Lyrics-Setup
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

; up to 1.2.1 the program was called Lyric Overlay. An update stays in its folder, where the settings are
Type: files; Name: "{app}\Lyric Overlay.exe"
Type: files; Name: "{autoprograms}\Lyric Overlay.lnk"
Type: files; Name: "{autodesktop}\Lyric Overlay.lnk"
Type: files; Name: "{userstartup}\Lyric Overlay.lnk"

[Files]
Source: "dist\Show Your Lyrics\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Show Your Lyrics"; Filename: "{app}\Show Your Lyrics.exe"
Name: "{autodesktop}\Show Your Lyrics"; Filename: "{app}\Show Your Lyrics.exe"; Tasks: desktopicon
Name: "{userstartup}\Show Your Lyrics"; Filename: "{app}\Show Your Lyrics.exe"; Tasks: startup

[Run]
Filename: "{app}\Show Your Lyrics.exe"; Description: "Open Show Your Lyrics"; Flags: nowait postinstall skipifsilent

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
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /t /im "Show Your Lyrics.exe" /im "Lyric Overlay.exe"', '', SW_HIDE, ewWaitUntilTerminated, Code);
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
