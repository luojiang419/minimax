#ifndef WorkbenchExe
  #error WorkbenchExe is required
#endif
#ifndef OutputPath
  #define OutputPath "..\..\release\compute-node-client"
#endif
#ifndef SetupVersion
  #define SetupVersion "0.4.90"
#endif

[Setup]
AppId={{9DA40308-638F-4DB5-967B-EE47D7AC92F9}
AppName=MiniMax H3 算力节点客户端
AppVersion={#SetupVersion}
AppPublisher=MiniMax H3 Local
DefaultDirName={localappdata}\MiniMax H3 Node Client
DefaultGroupName=MiniMax H3 算力节点客户端
OutputDir={#OutputPath}
OutputBaseFilename=MiniMax-H3-Node-Client-Setup-{#SetupVersion}
SetupIconFile=..\..\desktop-workbench\src-tauri\icons\icon.ico
UninstallDisplayIcon={app}\MiniMax-H3-Workbench.exe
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
Source: "{#WorkbenchExe}"; DestDir: "{app}"; DestName: "MiniMax-H3-Workbench.exe"; Flags: ignoreversion
Source: "compute-node-client-readme.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\MiniMax H3 算力节点客户端"; Filename: "{app}\MiniMax-H3-Workbench.exe"
Name: "{autodesktop}\MiniMax H3 算力节点客户端"; Filename: "{app}\MiniMax-H3-Workbench.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加选项："

[Run]
Filename: "{app}\MiniMax-H3-Workbench.exe"; Description: "启动工作台"; Flags: nowait postinstall skipifsilent
