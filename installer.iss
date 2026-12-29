; Inno Setup Script for Hexvert
; Packages standalone Windows executable distribution into a single Setup.exe

#define MyAppName "Hexvert"
#define MyAppVersion "1.2.0"
#define MyAppPublisher "helperXpl"
#define MyAppExeName "Hexvert.exe"
#define MyAppIcon "config\hexvert.ico"

[Setup]
AppId={{C8E28135-6FD9-4B52-87F1-38A73E477F92}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL=https://github.com/helperxpl-prog/hexvert
AppSupportURL=https://github.com/helperxpl-prog/hexvert
AppUpdatesURL=https://github.com/helperxpl-prog/hexvert
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
; Written by the build: legal/settings.ini says which licence it is
LicenseFile=dist\Hexvert\LICENSE.txt
InfoBeforeFile=dist\Hexvert\PRIVACY.txt
OutputDir=Output
OutputBaseFilename=Hexvert-Setup
SetupIconFile={#MyAppIcon}
UninstallDisplayIcon={app}\config\hexvert.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; Standalone compiled distribution (per-user config lives in %APPDATA%\Hexvert)
Source: "dist\Hexvert\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Up to version 1.1 the app was called BT-7274 and may sit in this same folder
Type: files; Name: "{app}\BT-7274.exe"
Type: files; Name: "{app}\config\bt-7274.*"
Type: files; Name: "{group}\BT-7274.lnk"
Type: files; Name: "{group}\Uninstall BT-7274.lnk"
Type: files; Name: "{autodesktop}\BT-7274.lnk"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\config\hexvert.ico"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\config\hexvert.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Clean up temporary files, logs, and empty directories on uninstall
Type: files; Name: "{app}\*.log"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: dirifempty; Name: "{app}\plugins"
Type: dirifempty; Name: "{app}\actions"
Type: dirifempty; Name: "{app}\config\certs"
Type: dirifempty; Name: "{app}\config\sounds"
Type: dirifempty; Name: "{app}\config"
Type: dirifempty; Name: "{app}\dashboard\static"
Type: dirifempty; Name: "{app}\dashboard"
Type: dirifempty; Name: "{app}\memory"
Type: dirifempty; Name: "{app}\core"
Type: dirifempty; Name: "{app}"
