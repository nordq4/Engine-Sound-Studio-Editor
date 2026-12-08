; Inno Setup script for TS-Sound-Studio Windows Installer
#define MyAppName "TS-Sound-Studio"
#define MyAppVersion "3.3.0"
#define MyAppPublisher "nordq4 (fork of ts-fmod-plugin by dariowouters)"
#define MyAppURL "https://github.com/nordq4/Engine-Sound-Studio-Editor"
#define MyAppExeName "TS-Sound-Studio.exe"

[Setup]
AppId={{8C4D5C1E-9B2B-4E11-A7E0-7D4C51C39A20}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
LicenseFile=LICENSE
OutputDir=dist
OutputBaseFilename=TS-Sound-Studio-v{#MyAppVersion}-Setup
SetupIconFile=manager\assets\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force
CloseApplicationsFilter=TS-Sound-Studio.exe

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "remote_data.json"; DestDir: "{app}"; Flags: ignoreversion
Source: "LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[Code]
function InitializeSetup(): Boolean;
var
  ResultCode: Integer;
begin
  // Cleanly terminate any running TS-Sound-Studio instance (including tray) so upgrade overwrites cleanly
  Exec('taskkill.exe', '/F /IM TS-Sound-Studio.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := True;
end;
