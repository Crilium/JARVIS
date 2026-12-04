; Windows installer for JARVIS (Inno Setup 6).  Build:
;   python packaging\build_release.py
;   iscc /DAppVersion=0.2.0 packaging\jarvis.iss
;
; It installs for the current user only (no admin prompt) into
; %LOCALAPPDATA%\Programs\JARVIS, so JARVIS can write his engines there and the
; in-app updater can replace his code. Personal data lives in ~\.jarvis and is
; never removed by the uninstaller unless the user ticks the box.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{8C1D6E0A-5B1F-4C55-9E8B-4A7A3D2F1B90}
AppName=J.A.R.V.I.S
AppVersion={#AppVersion}
AppPublisher=Crilium
DefaultDirName={localappdata}\Programs\JARVIS
DefaultGroupName=JARVIS
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist
OutputBaseFilename=JARVIS-Setup-{#AppVersion}
SetupIconFile=..\app\jarvis.ico
UninstallDisplayIcon={app}\app\jarvis.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; Sign the installer here once there is a certificate (see packaging/README.md):
; SignTool=signtool

[Files]
Source: "dist\JARVIS-{#AppVersion}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autodesktop}\JARVIS"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: """{app}\app.py"""; WorkingDir: "{app}"; IconFilename: "{app}\app\jarvis.ico"
Name: "{autoprograms}\JARVIS"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: """{app}\app.py"""; WorkingDir: "{app}"; IconFilename: "{app}\app\jarvis.ico"

[Run]
; Sets up Python packages and the voice engine (needs internet, a few minutes)
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\install.ps1"" -Yes -NoShortcuts"; WorkingDir: "{app}"; StatusMsg: "Setting up JARVIS's voice and libraries (this takes a few minutes)..."; Flags: runhidden waituntilterminated
Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: """{app}\app.py"""; WorkingDir: "{app}"; Description: "Start JARVIS now"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; Things the setup step created inside the install folder
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\kokoro\env"
Type: filesandordirs; Name: "{app}\speaker"
Type: filesandordirs; Name: "{app}\whisper\models"
Type: filesandordirs; Name: "{app}\logs"

[Code]
procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step = usPostUninstall then
    if MsgBox('Also delete JARVIS''s memories, settings and logs (the .jarvis folder)?',
              mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(ExpandConstant('{%USERPROFILE}\.jarvis'), True, True, True);
end;
