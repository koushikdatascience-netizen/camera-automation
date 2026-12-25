#define MyAppName "Evergreen"
#ifndef MyAppVersion
#define MyAppVersion "1.0.1"
#endif
#define MyAppPublisher "Evergreen"
#define MyAppExeName "Evergreen.exe"

[Setup]
AppId={{9C45FCA7-21AA-426F-8D63-62B61586191C}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\Evergreen
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=..\..\dist\installer
OutputBaseFilename=EvergreenSetup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
PrivilegesRequired=admin
UninstallDisplayIcon={app}\{#MyAppExeName}
CloseApplications=yes
CloseApplicationsFilter=Evergreen.exe
RestartApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Dirs]
Name: "{commonappdata}\Evergreen"; Permissions: users-modify
Name: "{commonappdata}\Evergreen\data"; Permissions: users-modify
Name: "{commonappdata}\Evergreen\data\evidence"; Permissions: users-modify
Name: "{commonappdata}\Evergreen\updates"; Permissions: users-modify

[Files]
Source: "..\..\dist\Evergreen.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Evergreen"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{autodesktop}\Evergreen"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: checkedonce
Name: "launchafterinstall"; Description: "Launch Evergreen after installation"; GroupDescription: "After install:"; Flags: checkedonce

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch Evergreen"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent; Tasks: launchafterinstall
