; Inno Setup script: builds NOVA-Setup.exe from dist\NOVA (run packaging\build.py first)
#define AppVersion GetEnv("NOVA_VERSION")
#if AppVersion == ""
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{5B7E2C64-0F7A-4C1B-9D0E-6A1F3E2B9C11}
AppName=NOVA Mod Hub
AppVersion={#AppVersion}
AppPublisher=NOVA community
DefaultDirName={autopf}\NOVA Mod Hub
DefaultGroupName=NOVA Mod Hub
OutputDir=..\dist
OutputBaseFilename=NOVA-Setup-{#AppVersion}
SetupIconFile=assets\nova.ico
UninstallDisplayIcon={app}\NOVA.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\NOVA\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\NOVA Mod Hub"; Filename: "{app}\NOVA.exe"
Name: "{group}\Uninstall NOVA Mod Hub"; Filename: "{uninstallexe}"
Name: "{autodesktop}\NOVA Mod Hub"; Filename: "{app}\NOVA.exe"; Tasks: desktopicon

[Registry]
; nova://pack/... links open NOVA's pack importer
Root: HKCU; Subkey: "Software\Classes\nova"; ValueType: string; ValueName: ""; ValueData: "URL:NOVA mod pack"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\nova"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""
Root: HKCU; Subkey: "Software\Classes\nova\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\NOVA.exe,0"
Root: HKCU; Subkey: "Software\Classes\nova\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\NOVA.exe"" ""%1"""

[Run]
Filename: "{app}\NOVA.exe"; Description: "Launch NOVA"; Flags: nowait postinstall skipifsilent
; in-app updates run the installer silently; reopen NOVA when they finish
Filename: "{app}\NOVA.exe"; Flags: nowait; Check: WizardSilent
