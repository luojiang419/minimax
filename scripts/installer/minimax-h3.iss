#ifndef StageDir
  #define StageDir "..\..\.tmp\installer-stage"
#endif
#ifndef ModelDir
  #define ModelDir "..\..\vendor\ComfyUI\models"
#endif
#ifndef OutputPath
  #define OutputPath "E:\MinimaxH3"
#endif
#ifndef SetupVersion
  #define SetupVersion "0.4.48"
#endif

[Setup]
AppId={{A6522A82-D14F-4844-B805-E61F8C423E69}
#ifdef RuntimeOnly
AppName=MiniMax H3 运行时
#else
AppName=MiniMax H3
#endif
AppVersion={#SetupVersion}
AppPublisher=MiniMax H3 Local
DefaultDirName={autopf}\MiniMax H3
DisableDirPage=no
DirExistsWarning=no
DefaultGroupName=MiniMax H3
DisableProgramGroupPage=yes
OutputDir={#OutputPath}
#ifdef RuntimeOnly
OutputBaseFilename=MiniMax-H3-{#SetupVersion}-Runtime-Setup
#else
OutputBaseFilename=MiniMax-H3-{#SetupVersion}-Setup
#endif
SetupIconFile=..\..\desktop-workbench\src-tauri\icons\icon.ico
UninstallDisplayIcon={app}\MiniMax-H3-Workbench.exe
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
PrivilegesRequired=admin
Compression=zip/1
SolidCompression=no
DiskSpanning=yes
DiskSliceSize=2000000000
SlicesPerDisk=1
WizardStyle=modern
#ifdef RuntimeOnly
#ifdef AuxiliaryOnly
InfoBeforeFile=辅助运行时使用说明.txt
#else
InfoBeforeFile=运行时包使用说明.txt
#endif
#else
InfoBeforeFile=使用说明.txt
#endif
LicenseFile=model-notices\MiniMax-H3-LICENSE.txt
#ifdef AuxiliaryOnly
CloseApplications=no
#else
CloseApplications=yes
#endif
RestartApplications=no
#ifdef RuntimeOnly
UninstallDisplayName=MiniMax H3 运行时 {#SetupVersion}
#else
UninstallDisplayName=MiniMax H3 {#SetupVersion}
#endif

[Languages]
Name: "chinesesimp"; MessagesFile: "ChineseSimplified.isl"

[Types]
#ifdef RuntimeOnly
#ifdef AuxiliaryOnly
Name: "runtime"; Description: "深度、Qwen 与超分可选运行环境（不含本地 H3 权重）"
#else
Name: "runtime"; Description: "工作台、独立运行环境与克隆辅助资源"
#endif
#else
Name: "full"; Description: "完整安装（程序与全部模型）"
Name: "standard"; Description: "标准安装（程序、基础模型与 Turbo）"
Name: "custom"; Description: "自定义安装"; Flags: iscustom
#endif

[Components]
#ifdef RuntimeOnly
#ifdef AuxiliaryOnly
Name: "core"; Description: "深度、Qwen 与超分辅助环境"; Types: runtime; Flags: fixed
#else
Name: "core"; Description: "工作台、服务、独立运行环境与克隆辅助资源"; Types: runtime; Flags: fixed
#endif
#else
Name: "core"; Description: "工作台、服务与独立运行环境"; Types: full standard custom; Flags: fixed
Name: "models"; Description: "基础模型与 Turbo（约 52 GiB）"; Types: full standard
Name: "extras"; Description: "可选 LoRA 与 Heretic 实验编码器（约 16 GiB）"; Types: full
#endif

[Dirs]
Name: "{app}\config"; Permissions: users-modify
Name: "{app}\logs"; Permissions: users-modify
Name: "{app}\outputs"; Permissions: users-modify
Name: "{app}\models\image-background"; Permissions: users-modify
Name: "{app}\generated-images"; Permissions: users-modify
Name: "{app}\vendor\ComfyUI\input"; Permissions: users-modify
Name: "{app}\vendor\ComfyUI\output"; Permissions: users-modify
Name: "{app}\vendor\ComfyUI\user"; Permissions: users-modify
Name: "{app}\vendor\ComfyUI\temp"; Permissions: users-modify

[Files]
#ifdef AuxiliaryOnly
Source: "{#StageDir}\*"; DestDir: "{app}"; Excludes: "prereqs\*,config\*,MiniMax-H3-Workbench.exe"; Flags: ignoreversion recursesubdirs createallsubdirs; Components: core
#else
Source: "{#StageDir}\*"; DestDir: "{app}"; Excludes: "prereqs\*,config\*"; Flags: ignoreversion recursesubdirs createallsubdirs; Components: core
#endif
Source: "{#StageDir}\config\control-panel-settings.json"; DestDir: "{app}\config"; Flags: onlyifdoesntexist uninsneveruninstall; Components: core
Source: "{#StageDir}\prereqs\vc_redist.x64.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall
Source: "{#StageDir}\prereqs\MicrosoftEdgeWebView2RuntimeInstallerX64.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall
#ifndef NoModels
Source: "{#ModelDir}\diffusion_models\*.safetensors"; DestDir: "{app}\vendor\ComfyUI\models\diffusion_models"; Flags: ignoreversion nocompression; Components: models
Source: "{#ModelDir}\text_encoders\qwen3vl_32b_minimax_h3_int8_convrot.safetensors"; DestDir: "{app}\vendor\ComfyUI\models\text_encoders"; Flags: ignoreversion nocompression; Components: models
Source: "{#ModelDir}\vae\*.safetensors"; DestDir: "{app}\vendor\ComfyUI\models\vae"; Flags: ignoreversion nocompression; Components: models
Source: "{#ModelDir}\loras\minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors"; DestDir: "{app}\vendor\ComfyUI\models\loras"; Flags: ignoreversion nocompression; Components: models
Source: "{#ModelDir}\loras\AfterMidnight*.safetensors"; DestDir: "{app}\vendor\ComfyUI\models\loras"; Flags: ignoreversion nocompression; Components: extras
Source: "{#ModelDir}\loras\SexGod*.safetensors"; DestDir: "{app}\vendor\ComfyUI\models\loras"; Flags: ignoreversion nocompression; Components: extras
Source: "{#ModelDir}\text_encoders\*heretic*.safetensors"; DestDir: "{app}\vendor\ComfyUI\models\text_encoders"; Flags: ignoreversion nocompression; Components: extras
#endif

[InstallDelete]
Type: files; Name: "{app}\MiniMax-H3-Control.exe"
Type: files; Name: "{commondesktop}\MiniMax H3 控制面板.lnk"
Type: files; Name: "{group}\MiniMax H3 控制面板.lnk"

[Icons]
Name: "{commondesktop}\MiniMax H3 工作台"; Filename: "{app}\MiniMax-H3-Workbench.exe"; WorkingDir: "{app}"
Name: "{group}\MiniMax H3 工作台"; Filename: "{app}\MiniMax-H3-Workbench.exe"; WorkingDir: "{app}"
Name: "{group}\使用说明"; Filename: "{app}\使用说明.txt"

[Run]
#ifndef AuxiliaryOnly
Filename: "{app}\MiniMax-H3-Workbench.exe"; Description: "打开 MiniMax H3 工作台"; Flags: nowait postinstall skipifsilent runasoriginaluser
#endif

[Code]
var
  DiskHint: TNewStaticText;
  PrerequisiteRestart: Boolean;

procedure InitializeWizard;
begin
  DiskHint := TNewStaticText.Create(WizardForm);
  DiskHint.Parent := WizardForm.SelectDirPage;
  DiskHint.Left := WizardForm.DirEdit.Left;
  DiskHint.Top := WizardForm.DirEdit.Top + WizardForm.DirEdit.Height + ScaleY(20);
  DiskHint.Width := WizardForm.DirEdit.Width;
  DiskHint.Height := ScaleY(65);
  DiskHint.AutoSize := False;
  DiskHint.WordWrap := True;
#ifdef RuntimeOnly
  DiskHint.Caption := '运行时与克隆辅助资源安装后约需 11 GiB。' + #13#10 +
    '大型 H3 模型权重需另行提供，安装包自身占用另计。';
#else
  DiskHint.Caption := '模型文件很大，建议安装在容量足够的固态硬盘' + #13#10 +
    '完整安装建议预留至少 100 GiB，安装包自身占用另计。';
#endif
end;

function WebViewInstalled: Boolean;
var
  Version: String;
  Key: String;
begin
  Key := 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  Result := (RegQueryStringValue(HKLM32, Key, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0'));
  if not Result then
    Result := (RegQueryStringValue(HKLM64, Key, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0'));
  if not Result then
    Result := (RegQueryStringValue(HKCU, Key, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0'));
end;

function VCInstalled: Boolean;
var
  Installed, Major, Minor: Cardinal;
  Key: String;
begin
  Key := 'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64';
  Result := RegQueryDWordValue(HKLM64, Key, 'Installed', Installed) and (Installed = 1)
    and RegQueryDWordValue(HKLM64, Key, 'Major', Major)
    and RegQueryDWordValue(HKLM64, Key, 'Minor', Minor)
    and ((Major > 14) or ((Major = 14) and (Minor >= 44)));
end;

function NeedRestart: Boolean;
begin
  Result := PrerequisiteRestart;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
begin
  if CurStep = ssPostInstall then begin
    WizardForm.StatusLabel.Caption := '正在检测系统架构并配置兼容运行方案...';
    if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
      '-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "' +
      ExpandConstant('{app}\scripts\configure_hardware.ps1') + '" -Root "' + ExpandConstant('{app}') + '"',
      '', SW_HIDE, ewWaitUntilTerminated, Code) then
      RaiseException('无法启动系统架构检测，安装配置未完成。');
    if Code <> 0 then
      RaiseException(Format('系统架构适配失败（错误码 %d），请重新安装完整程序。', [Code]));
    if not VCInstalled then begin
      WizardForm.StatusLabel.Caption := '正在安装 Microsoft Visual C++ 运行库...';
      if not Exec(ExpandConstant('{tmp}\vc_redist.x64.exe'), '/install /quiet /norestart', '', SW_HIDE, ewWaitUntilTerminated, Code) then
        RaiseException('无法启动 Visual C++ 运行库安装程序。');
      Log(Format('Visual C++ installer exit code: %d', [Code]));
      if (Code <> 0) and (Code <> 1638) and (Code <> 3010) then
        RaiseException(Format('Visual C++ 运行库安装失败，错误码 %d。', [Code]));
      PrerequisiteRestart := Code = 3010;
    end else
      Log('Compatible Visual C++ runtime already installed; skipped.');
    if not WebViewInstalled then begin
      WizardForm.StatusLabel.Caption := '正在安装 Microsoft WebView2 运行库...';
      if not Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebView2RuntimeInstallerX64.exe'), '/silent /install', '', SW_HIDE, ewWaitUntilTerminated, Code) then
        RaiseException('无法启动 WebView2 安装程序。');
      if (Code <> 0) or not WebViewInstalled then
        RaiseException(Format('WebView2 安装未完成，错误码 %d。', [Code]));
    end;
  end;
end;
