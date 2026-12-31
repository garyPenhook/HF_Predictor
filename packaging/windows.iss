; The Windows installer. Built by build_installers.py with Inno Setup 6.
; It installs for one user, so it needs no administrator.

[Setup]
AppId={{7C0E7F0B-3B0A-4E0C-9C55-6D1F3B1C9A42}
AppName=HF Predictor
AppVersion={#Version}
AppPublisher=garyPenhook
AppPublisherURL=https://github.com/garyPenhook/HF_Predictor
DefaultDirName={autopf}\HF Predictor
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
LicenseFile=..\LICENSE
; The program holds this while it is open. See __main__.py.
AppMutex=HFPredictorRunning
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\hf-predictor.exe
OutputDir=..\dist
OutputBaseFilename=hf-predictor-{#Version}-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[InstallDelete]
; Parts of an older version that this one no longer has.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\hf-predictor\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\HF Predictor"; Filename: "{app}\hf-predictor.exe"
Name: "{autodesktop}\HF Predictor"; Filename: "{app}\hf-predictor.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\hf-predictor.exe"; Description: "{cm:LaunchProgram,HF Predictor}"; Flags: nowait postinstall skipifsilent
