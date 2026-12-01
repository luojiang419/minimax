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
CloseApplications=force
RestartApplications=no

[Languages]
Name: "chinesesimp"; MessagesFile: "ChineseSimplified.isl"

[Dirs]
Name: "{app}\config"; Permissions: users-modify
Name: "{app}\outputs"; Permissions: users-modify
Name: "{app}\models\image-background"; Permissions: users-modify
Name: "{app}\generated-images"; Permissions: users-modify
Name: "{app}\logs"; Permissions: users-modify
; 本地依赖管理器需要更新项目自带的后端；云端轻量客户端不创建此目录。
Name: "{app}\vendor\ComfyUI"; Permissions: users-modify; Check: HasLocalComfy or IsArm64Local
Name: "{app}\runtime\ffmpeg"; Permissions: users-modify; Check: IsArm64Local
Name: "{app}\runtime\service-python"; Permissions: users-modify; Check: IsArm64Local

[INI]
Filename: "{app}\config\installer-source.ini"; Section: "AuxRuntime"; Key: "SourceDir"; String: "{src}"

[Files]
Source: "{#ProjectRoot}\scripts\installer\close-workbench.ps1"; Flags: dontcopy noencryption
Source: "{#ProjectRoot}\app\service_process.py"; Flags: dontcopy noencryption
Source: "{#ProjectRoot}\scripts\bootstrap_service_python.ps1"; Flags: dontcopy noencryption
Source: "{#ProjectRoot}\scripts\service-python.json"; Flags: dontcopy noencryption
Source: "{#WorkbenchExe}"; DestDir: "{app}"; DestName: "MiniMax-H3-Workbench.exe"; Flags: ignoreversion
Source: "{#ProjectRoot}\scripts\start_compute_node.ps1"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
#include "h3-bootstrap-files.iss"
Source: "{#ProjectRoot}\app\*.py"; DestDir: "{app}\app"; Excludes: "h3_models.py,h3_dependencies.py,clone_depth_runtime.py,process_lock.py"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\desktop-workbench\src-tauri\prompts\*.txt"; DestDir: "{app}\desktop-workbench\src-tauri\prompts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\comfy_extensions\*"; DestDir: "{app}\comfy_extensions"; Excludes: "minimax_image_compat\*,__pycache__\*,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
Source: "{#ProjectRoot}\web\*"; DestDir: "{app}\web"; Excludes: "__pycache__\*,*.pyc,reference-assets-demo.html"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
Source: "{#ProjectRoot}\tools\clone_depth\*"; DestDir: "{app}\tools\clone_depth"; Excludes: "__pycache__\*,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
Source: "{#ProjectRoot}\third_party\video-depth-anything\*"; DestDir: "{app}\third_party\video-depth-anything"; Excludes: "__pycache__\*,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
Source: "{#ProjectRoot}\third_party\h3-fun-control\*"; DestDir: "{app}\third_party\h3-fun-control"; Excludes: "__pycache__\*,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
Source: "{#ProjectRoot}\scripts\setup_clone_control.py"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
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

function HasLocalComfy(): Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\vendor\ComfyUI\main.py'));
end;

function InitializeSetup(): Boolean;
begin
  UpdateProgressFile := ExpandConstant('{param:UPDATEPROGRESS|}');
  Result := True;
end;

function IsArm64Local(): Boolean;
begin
  Result := (CompareText(GetEnv('PROCESSOR_ARCHITECTURE'), 'ARM64') = 0) or
            (CompareText(GetEnv('PROCESSOR_ARCHITEW6432'), 'ARM64') = 0);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ExitCode: Integer;
begin
  Result := '';
  if IsArm64Local() then begin
    ExtractTemporaryFile('bootstrap_service_python.ps1');
    ExtractTemporaryFile('service-python.json');
    WizardForm.StatusLabel.Caption := '正在准备独立服务Python；无需系统Python或旧运行时…';
    if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
      '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + ExpandConstant('{tmp}\bootstrap_service_python.ps1') +
      '" -InstallRoot "' + ExpandConstant('{app}') + '" -ManifestPath "' + ExpandConstant('{tmp}\service-python.json') + '" -PrepareOnly',
      '', SW_SHOW, ewWaitUntilTerminated, ExitCode) then begin
      Result := '无法启动独立服务Python引导程序。'; Exit;
    end;
    if ExitCode <> 0 then begin
      Result := '独立服务Python准备失败，尚未覆盖应用；请查看 logs\service-python-bootstrap-error.txt。'; Exit;
    end;
  end;
  ExtractTemporaryFile('close-workbench.ps1');
  ExtractTemporaryFile('service_process.py');
  Log('Closing old MiniMax H3 Workbench processes before installation');
  if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "' +
    ExpandConstant('{tmp}\close-workbench.ps1') + '" -InstallRoot "' +
    ExpandConstant('{app}') + '" -ServiceInspector "' + ExpandConstant('{tmp}\service_process.py') + '"',
    '', SW_HIDE, ewWaitUntilTerminated, ExitCode) then
    Result := '无法启动旧工作台关闭程序，安装已停止。'
  else if ExitCode <> 0 then
    Result := Format('旧工作台或后台服务无法退出（错误码 %d），安装已停止，避免混用新旧代码。', [ExitCode]);
end;

procedure CurInstallProgressChanged(CurProgress, MaxProgress: Integer);
begin
  if (UpdateProgressFile <> '') and (MaxProgress > 0) then
    SaveStringToFile(UpdateProgressFile,
      IntToStr(CurProgress) + '|' + IntToStr(MaxProgress), False);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var ExitCode: Integer; Parameters: String;
begin
  if (CurStep = ssPostInstall) and IsArm64Local() then begin
    WizardForm.StatusLabel.Caption := '正在为 ARM64 自动下载资源并执行 H3 生成验收；首次补齐可能较久…';
    Parameters := '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\scripts\bootstrap_service_python.ps1') +
      '" -InstallRoot "' + ExpandConstant('{app}') + '"';
    if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), Parameters,
      ExpandConstant('{app}'), SW_SHOW, ewWaitUntilTerminated, ExitCode) then
      RaiseException('无法启动 ARM64 自动补齐程序，请检查工作台基础运行时。');
    if ExitCode <> 0 then
      RaiseException('ARM64 资源补齐或实际生成未通过。已保留断点和诊断，请检查磁盘、网络及驱动后重跑本更新包；不会标记生成就绪。');
  end;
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
