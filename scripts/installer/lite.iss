#ifndef WorkbenchExe
  #error WorkbenchExe is required
#endif
#ifndef OutputPath
  #define OutputPath "..\..\release\lite"
#endif
#ifndef SetupVersion
  #define SetupVersion "0.4.200"
#endif
[Setup]
AppId={{A279BB20-482B-43FA-97CC-AC59E38883C9}
AppName=MiniMax Studio Lite
AppVersion={#SetupVersion}
AppPublisher=MiniMax Studio
DefaultDirName={localappdata}\Programs\MiniMax Studio Lite
DefaultGroupName=MiniMax Studio Lite
OutputDir={#OutputPath}
OutputBaseFilename=MiniMax-Studio-Lite-Setup-{#SetupVersion}
SetupIconFile=..\..\desktop-workbench\src-tauri\icons\icon.ico
UninstallDisplayIcon={app}\MiniMax-Studio-Lite.exe
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
PrivilegesRequired=lowest
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
[Languages]
Name: "chinesesimp"; MessagesFile: "ChineseSimplified.isl"
[Files]
Source: "{#WorkbenchExe}"; DestDir: "{app}"; DestName: "MiniMax-Studio-Lite.exe"; Flags: ignoreversion
Source: "..\..\desktop-workbench\lite\使用说明.txt"; DestDir: "{app}"; Flags: ignoreversion
[Icons]
Name: "{group}\MiniMax Studio Lite"; Filename: "{app}\MiniMax-Studio-Lite.exe"
Name: "{autodesktop}\MiniMax Studio Lite"; Filename: "{app}\MiniMax-Studio-Lite.exe"; Tasks: desktopicon
[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加选项："
[Run]
Filename: "{app}\MiniMax-Studio-Lite.exe"; Description: "启动 MiniMax Studio Lite"; Flags: nowait postinstall skipifsilent
