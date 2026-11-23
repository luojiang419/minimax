#ifndef OperatorExe
  #define OperatorExe "..\..\cloud-operator\src-tauri\target\release\minimax-cloud-operator.exe"
#endif
#ifndef OutputPath
  #define OutputPath "..\..\release\cloud-operator-setup"
#endif
#ifndef SetupVersion
  #define SetupVersion "0.1.7"
#endif

[Setup]
AppId={{2C6D5B85-B31B-49C9-9B32-C13C5315BB97}
AppName=MiniMax Studio 运营客服端
AppVersion={#SetupVersion}
AppPublisher=MiniMax Studio
DefaultDirName={localappdata}\MiniMax Studio Cloud Operator
DefaultGroupName=MiniMax Studio 运营客服端
OutputDir={#OutputPath}
OutputBaseFilename=MiniMax-Studio-Cloud-Operator-Setup-{#SetupVersion}
SetupIconFile=..\..\cloud-operator\src-tauri\icons\icon.ico
UninstallDisplayIcon={app}\operator-users-amber.ico
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
PrivilegesRequired=lowest
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no

[Languages]
Name: "chinesesimp"; MessagesFile: "ChineseSimplified.isl"

[Files]
Source: "{#OperatorExe}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\cloud-operator\src-tauri\icons\icon.ico"; DestDir: "{app}"; DestName: "operator-users-amber.ico"; Flags: ignoreversion

[Icons]
Name: "{group}\MiniMax Studio 运营客服端"; Filename: "{app}\minimax-cloud-operator.exe"; IconFilename: "{app}\operator-users-amber.ico"
Name: "{autodesktop}\MiniMax Studio 运营客服端"; Filename: "{app}\minimax-cloud-operator.exe"; IconFilename: "{app}\operator-users-amber.ico"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加选项："

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "MiniMaxStudioCloudOperator"; ValueData: """{app}\minimax-cloud-operator.exe"" --autostart"; Flags: uninsdeletevalue; Check: HasOperatorAutostart

[Run]
Filename: "{app}\minimax-cloud-operator.exe"; Description: "启动运营客服端"; Flags: nowait postinstall skipifsilent

[Code]
function HasOperatorAutostart: Boolean;
begin
  Result := RegValueExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'MiniMaxStudioCloudOperator');
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  StartupCommand: String;
begin
  if CurUninstallStep = usPostUninstall then
    if RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'MiniMaxStudioCloudOperator', StartupCommand) then
      if CompareText(StartupCommand, ExpandConstant('"{app}\minimax-cloud-operator.exe" --autostart')) = 0 then
        RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'MiniMaxStudioCloudOperator');
end;
