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
AppName=MiniMax Lite
AppVersion={#SetupVersion}
AppPublisher=MiniMax
DefaultDirName={localappdata}\Programs\MiniMax Lite
DefaultGroupName=MiniMax Lite
UsePreviousGroup=no
OutputDir={#OutputPath}
OutputBaseFilename=MiniMax-Lite-Setup-{#SetupVersion}
SetupIconFile=..\..\desktop-workbench\src-tauri\icons\icon.ico
UninstallDisplayIcon={app}\MiniMax-Lite.exe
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
Source: "{#WorkbenchExe}"; DestDir: "{app}"; DestName: "MiniMax-Lite.exe"; Flags: ignoreversion
Source: "..\..\desktop-workbench\lite\使用说明.txt"; DestDir: "{app}"; Flags: ignoreversion
[InstallDelete]
Type: files; Name: "{app}\MiniMax-Studio-Lite.exe"
Type: files; Name: "{autodesktop}\MiniMax Studio Lite.lnk"
Type: files; Name: "{userprograms}\MiniMax Studio Lite\MiniMax Studio Lite.lnk"
Type: dirifempty; Name: "{userprograms}\MiniMax Studio Lite"
[Icons]
Name: "{group}\MiniMax Lite"; Filename: "{app}\MiniMax-Lite.exe"
Name: "{autodesktop}\MiniMax Lite"; Filename: "{app}\MiniMax-Lite.exe"; Tasks: desktopicon
[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加选项："
[Run]
Filename: "{app}\MiniMax-Lite.exe"; Description: "启动 MiniMax Lite"; Flags: nowait postinstall skipifsilent
