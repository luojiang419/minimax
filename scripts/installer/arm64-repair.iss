#ifndef ProjectRoot
  #error ProjectRoot is required
#endif
#ifndef ApplicationInstaller
  #error ApplicationInstaller is required
#endif
#ifndef OutputPath
  #error OutputPath is required
#endif

[Setup]
AppId={{1729605C-843E-4071-BC38-7222F89581D5}
AppName=MiniMax H3 创14 ARM64 修复
AppVersion=2026.11.20.1
DefaultDirName={code:ExistingRoot}
DisableDirPage=no
DirExistsWarning=no
DisableProgramGroupPage=yes
DefaultGroupName=MiniMax H3 Workbench
Uninstallable=no
CreateUninstallRegKey=no
OutputDir={#OutputPath}
OutputBaseFilename=MiniMax-H3-Creator14-ARM64-Repair-20261120
SetupIconFile={#ProjectRoot}\desktop-workbench\src-tauri\icons\icon.ico
ArchitecturesAllowed=arm64
ArchitecturesInstallIn64BitMode=arm64
MinVersion=10.0.22000
PrivilegesRequired=admin
WizardStyle=modern
CloseApplications=no
RestartApplications=no
Compression=lzma2
SolidCompression=yes

[Languages]
Name: "chinesesimp"; MessagesFile: "ChineseSimplified.isl"

[Files]
Source: "{#ApplicationInstaller}"; Flags: dontcopy; DestName: "arm64-application-update.exe"
Source: "{#ProjectRoot}\scripts\repair_arm64.py"; Flags: dontcopy
Source: "{#ProjectRoot}\app\arm64_runtime.py"; Flags: dontcopy
Source: "{#ProjectRoot}\app\process_lock.py"; Flags: dontcopy
Source: "{#ProjectRoot}\scripts\h3-arm64-dependencies.json"; Flags: dontcopy
Source: "C:\Program Files\7-Zip\7z.exe"; DestDir: "{app}\scripts\arm64-tools"; Flags: ignoreversion
Source: "C:\Program Files\7-Zip\7z.dll"; DestDir: "{app}\scripts\arm64-tools"; Flags: ignoreversion
Source: "C:\Program Files\7-Zip\License.txt"; DestDir: "{app}\scripts\arm64-tools"; DestName: "7zip-License.txt"; Flags: ignoreversion

[Icons]
Name: "{group}\MiniMax H3 创14修复前恢复"; Filename: "{app}\runtime\python\python.exe"; Parameters: "-X utf8 ""{app}\scripts\repair_arm64.py"" --root ""{app}"" --rollback"; WorkingDir: "{app}"

[Run]
Filename: "{app}\MiniMax-H3-Workbench.exe"; Description: "打开工作台（首次生成请完成 H3 实机验收）"; Flags: nowait postinstall skipifsilent

[Code]
function ExistingRoot(Param: String): String;
var Dir, Key: String;
begin
  Key := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{64B94350-4AC3-4E03-B024-544AACBEEA31}_is1';
  if RegQueryStringValue(HKLM64, Key, 'InstallLocation', Dir) then
    Result := Dir
  else
    Result := ExpandConstant('{autopf}\MiniMax H3');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var Code: Integer; Parameters: String;
begin
  Result := '';
  if not FileExists(ExpandConstant('{app}\runtime\python\python.exe')) then begin
    Result := '请选择已有完整工作台的安装目录。此包保留现有模型和作品，不包含初装模型。';
    Exit;
  end;
  ExtractTemporaryFile('repair_arm64.py');
  ExtractTemporaryFile('arm64_runtime.py');
  ExtractTemporaryFile('process_lock.py');
  ExtractTemporaryFile('h3-arm64-dependencies.json');
  Parameters := '-X utf8 "' + ExpandConstant('{tmp}\repair_arm64.py') + '" --root "' +
    ExpandConstant('{app}') + '" --preflight --manifest "' + ExpandConstant('{tmp}\h3-arm64-dependencies.json') +
    '" --offline "' + ExpandConstant('{src}\offline') + '"';
  WizardForm.StatusLabel.Caption := '检查硬件、后台任务及全部离线分卷 SHA256…';
  if not Exec(ExpandConstant('{app}\runtime\python\python.exe'), Parameters, ExpandConstant('{tmp}'),
    SW_SHOW, ewWaitUntilTerminated, Code) then
    Result := '无法启动安装前检查。请确认原工作台 Python 可运行。'
  else if Code <> 0 then
    Result := '安装前检查未通过。请退出工作台和后台任务，确认是 Windows ARM64 NVIDIA 机型，并将完整 offline 目录放在修复包旁。检查窗口会显示具体错误；本次尚未修改工作台。';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var Code: Integer; Parameters: String;
begin
  if CurStep = ssPostInstall then begin
    ExtractTemporaryFile('arm64-application-update.exe');
    WizardForm.StatusLabel.Caption := '安装累计工作台应用文件…';
    Parameters := '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR="' + ExpandConstant('{app}') +
      '" /LOG="' + ExpandConstant('{app}\logs\arm64-application-update.log') + '"';
    if not Exec(ExpandConstant('{tmp}\arm64-application-update.exe'), Parameters, '', SW_HIDE, ewWaitUntilTerminated, Code) then
      RaiseException('无法启动累计应用更新。');
    if (Code <> 0) and (Code <> 3010) then
      RaiseException('累计应用更新失败，请查看 logs\arm64-application-update.log。');
    WizardForm.StatusLabel.Caption := '修复原生 ARM64 环境并执行 CUDA / H3 节点检查，可能需要数分钟…';
    Parameters := '-X utf8 "' + ExpandConstant('{app}\scripts\repair_arm64.py') + '" --root "' +
      ExpandConstant('{app}') + '" --offline "' + ExpandConstant('{src}\offline') +
      '" --extractor "' + ExpandConstant('{app}\scripts\arm64-tools\7z.exe') + '"';
    if not Exec(ExpandConstant('{app}\runtime\python\python.exe'), Parameters, ExpandConstant('{app}'),
      SW_SHOW, ewWaitUntilTerminated, Code) then
      RaiseException('无法启动 ARM64 修复程序。');
    if Code <> 0 then
      RaiseException('ARM64 修复检查失败，新环境未激活，后端和设置已恢复。详情见 logs\arm64-repair。');
  end;
end;
