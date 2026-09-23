#ifndef WorkbenchExe
  #define WorkbenchExe "..\..\desktop-workbench\src-tauri\target\release\minimax-h3-workbench.exe"
#endif
#ifndef OutputPath
  #define OutputPath "..\..\release\workbench-upgrade"
#endif
#ifndef ProjectRoot
  #define ProjectRoot "..\.."
#endif
#ifndef SetupVersion
  #define SetupVersion "0.4.19"
#endif

[Setup]
AppId={{64B94350-4AC3-4E03-B024-544AACBEEA31}
AppName=MiniMax H3 Workbench
AppVersion={#SetupVersion}
DefaultDirName={code:LegacyInstallDir}
DisableDirPage=no
DirExistsWarning=no
DefaultGroupName=MiniMax H3 Workbench
DisableProgramGroupPage=yes
OutputDir={#OutputPath}
OutputBaseFilename=MiniMax-H3-Workbench-Setup-{#SetupVersion}
SetupIconFile=..\..\desktop-workbench\src-tauri\icons\icon.ico
UninstallDisplayIcon={app}\MiniMax-H3-Workbench.exe
ArchitecturesAllowed=x64compatible
MinVersion=10.0
PrivilegesRequired=admin
WizardStyle=modern
CloseApplications=yes

[Languages]
Name: "chinesesimp"; MessagesFile: "ChineseSimplified.isl"

[Dirs]
Name: "{app}\config"; Permissions: users-modify
Name: "{app}\outputs"; Permissions: users-modify
Name: "{app}\logs"; Permissions: users-modify

[INI]
Filename: "{app}\config\installer-source.ini"; Section: "AuxRuntime"; Key: "SourceDir"; String: "{src}"

[Files]
Source: "{#WorkbenchExe}"; DestDir: "{app}"; DestName: "MiniMax-H3-Workbench.exe"; Flags: ignoreversion
Source: "{#ProjectRoot}\app\*.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\web\*"; DestDir: "{app}\web"; Excludes: "__pycache__\*,*.pyc,reference-assets-demo.html"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
Source: "{#ProjectRoot}\tools\clone_depth\*"; DestDir: "{app}\tools\clone_depth"; Excludes: "__pycache__\*,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
Source: "{#ProjectRoot}\third_party\video-depth-anything\*"; DestDir: "{app}\third_party\video-depth-anything"; Excludes: "__pycache__\*,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
Source: "{#ProjectRoot}\scripts\setup_clone_runtime.py"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\clone_model_download.py"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\download_clone_reference_model.py"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\clone-models.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\clone-depth-runtime.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\requirements-clone.txt"; DestDir: "{app}"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\installer\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion uninsneveruninstall
[Icons]
Name: "{autodesktop}\MiniMax H3 工作台"; Filename: "{app}\MiniMax-H3-Workbench.exe"; WorkingDir: "{app}"
Name: "{group}\MiniMax H3 工作台"; Filename: "{app}\MiniMax-H3-Workbench.exe"; WorkingDir: "{app}"

[Run]
Filename: "{app}\MiniMax-H3-Workbench.exe"; Description: "打开 MiniMax H3 工作台"; Flags: nowait postinstall skipifsilent

[Code]
var
  UpdateProgressFile: String;

function WorkbenchRunning(): Boolean;
var
  ExitCode: Integer;
begin
  if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -NonInteractive -WindowStyle Hidden -Command "if (Get-Process -Name MiniMax-H3-Workbench -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }"',
    '', SW_HIDE, ewWaitUntilTerminated, ExitCode) then
    RaiseException('无法检查工作台是否仍在运行。');
  Result := ExitCode = 0;
end;

function InitializeSetup(): Boolean;
begin
  UpdateProgressFile := ExpandConstant('{param:UPDATEPROGRESS|}');
  Result := True;
  if WorkbenchRunning() then begin
    MsgBox('检测到旧版 MiniMax H3 工作台仍在运行。请从托盘退出工作台后重新安装，否则新版本启动时会立即切回旧实例。', mbError, MB_OK);
    Result := False;
  end;
end;

procedure CurInstallProgressChanged(CurProgress, MaxProgress: Integer);
begin
  if (UpdateProgressFile <> '') and (MaxProgress > 0) then
    SaveStringToFile(UpdateProgressFile,
      IntToStr(CurProgress) + '|' + IntToStr(MaxProgress), False);
end;

function UsableRoot(Dir: String): Boolean;
begin
  Result := FileExists(Dir + '\app\server.py') and
    (FileExists(Dir + '\MiniMax-H3-Workbench.exe') or
     (FileExists(Dir + '\scripts\start_web.ps1') and
      (FileExists(Dir + '\runtime\python\python.exe') or
       FileExists(Dir + '\.venv\Scripts\python.exe'))));
end;

function LegacyInstallDir(Param: String): String;
var
  Key, Dir: String;
begin
  Key := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{A6522A82-D14F-4844-B805-E61F8C423E69}_is1';
  if (RegQueryStringValue(HKLM64, Key, 'InstallLocation', Dir) or
      RegQueryStringValue(HKCU, Key, 'InstallLocation', Dir)) and UsableRoot(Dir) then begin
    Result := Dir;
    Exit;
  end;
  Dir := ExpandConstant('{src}');
  while Dir <> ExtractFileDir(Dir) do begin
    if UsableRoot(Dir) then begin
      Result := Dir;
      Exit;
    end;
    Dir := ExtractFileDir(Dir);
  end;
  Result := ExpandConstant('{autopf}\MiniMax H3');
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Dir: String;
begin
  Result := True;
  if CurPageID = wpSelectDir then begin
    Dir := WizardDirValue;
    Log(Format('Validating install root: %s (server=%s, bundled_python=%s, venv_python=%s)', [
      Dir,
      IntToStr(Ord(FileExists(Dir + '\app\server.py'))),
      IntToStr(Ord(FileExists(Dir + '\runtime\python\python.exe'))),
      IntToStr(Ord(FileExists(Dir + '\.venv\Scripts\python.exe')))
    ]));
    if not UsableRoot(Dir) then begin
      Result := MsgBox('所选目录没有本地 H3 部署。继续安装将仅使用云端生成功能；深度、Qwen 和超分需要随后安装可选辅助运行时。是否继续？', mbConfirmation, MB_YESNO) = IDYES;
    end;
  end;
end;
