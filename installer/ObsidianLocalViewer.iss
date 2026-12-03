#define MyAppName "Obsidian Local Viewer"
#define MyAppVersion "2.4.0"
#define MyAppPublisher "Putra Kamulyan"
#define MyAppExeName "ObsidianViewer.exe"

[Setup]
AppId={{8B8C4B9D-2E7A-4D42-9D6C-123456789ABC}}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\ObsidianLocalViewer
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=ObsidianLocalViewer-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\{#MyAppExeName}

[Files]
; Widget desktop mandiri: Python sudah dibundel, tidak perlu install Python.
Source: "..\dist\ObsidianViewer.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userdesktop}\Obsidian Local Viewer"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{group}\Obsidian Local Viewer"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Jalankan widget Obsidian Local Viewer"; Flags: postinstall nowait skipifsilent
