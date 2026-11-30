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
Name: "{app}\vendor\ComfyUI"; Permissions: users-modify; Check: HasLocalComfy

Name: "{app}\runtime\dlss5-v3.0"; Permissions: users-modify; Check: HasLocalComfy

[INI]
Filename: "{app}\config\installer-source.ini"; Section: "AuxRuntime"; Key: "SourceDir"; String: "{src}"

[Files]
Source: "{#ProjectRoot}\scripts\installer\close-workbench.ps1"; Flags: dontcopy noencryption
Source: "{#ProjectRoot}\app\service_process.py"; Flags: dontcopy noencryption
Source: "{#WorkbenchExe}"; DestDir: "{app}"; DestName: "MiniMax-H3-Workbench.exe"; Flags: ignoreversion
Source: "{#ProjectRoot}\scripts\start_compute_node.ps1"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\configure_hardware.ps1"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
#include "h3-bootstrap-files.iss"
Source: "{#ProjectRoot}\app\*.py"; DestDir: "{app}\app"; Excludes: "h3_models.py,h3_dependencies.py,clone_depth_runtime.py,process_lock.py"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\atlas_upstream\*"; DestDir: "{app}\app\atlas_upstream"; Excludes: "__pycache__\*,*.pyc,*.pyo"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
Source: "{#ProjectRoot}\app\dlss5_vendor\*"; DestDir: "{app}\app\dlss5_vendor"; Excludes: "*.pyc"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\install_dlss5_runtime.py"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\dlss5-runtime.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\desktop-workbench\src-tauri\prompts\*.txt"; DestDir: "{app}\desktop-workbench\src-tauri\prompts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\comfy_extensions\*"; DestDir: "{app}\comfy_extensions"; Excludes: "minimax_image_compat\*,__pycache__\*,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
Source: "{#ProjectRoot}\web\*"; DestDir: "{app}\web"; Excludes: "__pycache__\*,*.pyc,reference-assets-demo.html"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
Source: "{#ProjectRoot}\tools\clone_depth\*"; DestDir: "{app}\tools\clone_depth"; Excludes: "__pycache__\*,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
Source: "{#ProjectRoot}\third_party\video-depth-anything\*"; DestDir: "{app}\third_party\video-depth-anything"; Excludes: "__pycache__\*,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
Source: "{#ProjectRoot}\third_party\h3-fun-control\*"; DestDir: "{app}\third_party\h3-fun-control"; Excludes: "__pycache__\*,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
Source: "{#ProjectRoot}\scripts\setup_clone_control.py"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\setup_clone_runtime.py"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\lite_scene_worker.py"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\setup_lite_render.py"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\clone_model_download.py"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\download_clone_reference_model.py"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\clone-models.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\clone-depth-runtime.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\requirements-clone.txt"; DestDir: "{app}"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\requirements-lite-server.txt"; DestDir: "{app}"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\installer\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion uninsneveruninstall
[Icons]
Name: "{autodesktop}\MiniMax H3 工作台"; Filename: "{app}\MiniMax-H3-Workbench.exe"; WorkingDir: "{app}"
Name: "{group}\MiniMax H3 工作台"; Filename: "{app}\MiniMax-H3-Workbench.exe"; WorkingDir: "{app}"

[Run]
Filename: "{app}\MiniMax-H3-Workbench.exe"; Description: "打开 MiniMax H3 工作台"; Flags: nowait postinstall skipifsilent

[Code]
var
  UpdateProgressFile: String;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ExitCode: Integer;
begin
  if CurStep = ssPostInstall then begin
    WizardForm.StatusLabel.Caption := '正在检测系统架构并配置兼容运行方案...';
    if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
      '-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "' +
      ExpandConstant('{app}\scripts\configure_hardware.ps1') + '" -Root "' + ExpandConstant('{app}') + '"',
      '', SW_HIDE, ewWaitUntilTerminated, ExitCode) then
      RaiseException('无法启动系统架构检测，安装配置未完成。');
    if ExitCode <> 0 then
      RaiseException(Format('系统架构适配失败（错误码 %d），请查看安装日志并重新安装。', [ExitCode]));
  end;
end;

function HasLocalComfy(): Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\vendor\ComfyUI\main.py'));
end;

function InitializeSetup(): Boolean;
begin
  UpdateProgressFile := ExpandConstant('{param:UPDATEPROGRESS|}');
  Result := True;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ExitCode: Integer;
begin
  Result := '';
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
