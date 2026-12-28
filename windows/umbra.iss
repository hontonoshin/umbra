; Installer of Umbra (Inno Setup)
[Setup]
AppId=io.github.hontonoshin.Umbra
AppName=Umbra
AppVersion={#Version}
AppPublisher=hontonoshin
AppPublisherURL=https://github.com/hontonoshin/umbra
DefaultDirName={autopf}\Umbra
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=..\dist\umbra.ico
UninstallDisplayIcon={app}\bin\Umbra.exe
LicenseFile=..\LICENSE
Compression=lzma2/max
SolidCompression=yes
OutputDir=..\dist
OutputBaseFilename=Umbra-{#Version}-setup
ChangesAssociations=yes
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
Source: ..\dist\Umbra\*; DestDir: {app}; Flags: recursesubdirs ignoreversion

[Icons]
Name: {autoprograms}\Umbra; Filename: {app}\bin\Umbra.exe
Name: {autodesktop}\Umbra; Filename: {app}\bin\Umbra.exe; Tasks: desktopicon

; Offer Umbra under "Open with" without changing the default program
[Registry]
Root: HKA; Subkey: Software\Classes\Umbra.tex; ValueType: string; ValueData: LaTeX source; Flags: uninsdeletekey
Root: HKA; Subkey: Software\Classes\Umbra.tex\shell\open\command; ValueType: string; ValueData: """{app}\bin\Umbra.exe"" ""%1"""
Root: HKA; Subkey: Software\Classes\.tex\OpenWithProgids; ValueType: string; ValueName: Umbra.tex; ValueData: ""; Flags: uninsdeletevalue

[Run]
Filename: {app}\bin\Umbra.exe; Description: "{cm:LaunchProgram,Umbra}"; Flags: postinstall nowait skipifsilent
Filename: {app}\bin\Umbra.exe; Flags: nowait; Check: IsUpdate

[Code]
function IsUpdate: Boolean;
begin
  Result := WizardSilent and (Pos('/VERYSILENT', Uppercase(GetCmdTail)) = 0);
end;
