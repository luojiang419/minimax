"""编译并运行真实安装架构钩子；隔离 AppId、不写卸载注册表或桌面快捷方式。"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess

import pytest

ROOT=Path(__file__).resolve().parents[1]
ISCC=shutil.which('ISCC.exe')


@pytest.mark.skipif(os.name!='nt' or not ISCC,reason='需要 Windows 与 Inno Setup 编译器')
@pytest.mark.parametrize('recipe',['workbench-upgrade.iss','minimax-h3.iss'])
def test_real_postinstall_hook_detects_host_and_keeps_existing_files(tmp_path,recipe):
    source=(ROOT/'scripts/installer'/recipe).read_text(encoding='utf-8-sig')
    start=source.index('procedure CurStepChanged(CurStep: TSetupStep);')
    end=source.find('\nfunction ',start)
    hook=source[start:] if end==-1 else source[start:end]
    install=tmp_path/'installed';(install/'runtime/python').mkdir(parents=True)
    raw=bytearray(128);struct.pack_into('<H',raw,0,0x5A4D);struct.pack_into('<I',raw,0x3c,64);struct.pack_into('<IH',raw,64,0x4550,0x8664)
    (install/'runtime/python/python.exe').write_bytes(raw)
    unchanged={}
    for relative,content in {'config/control-panel-settings.json':b'{"user":"preserve"}',
                             'input/user.png':b'user input','outputs/user.mp4':b'user output',
                             'vendor/ComfyUI/models/user.safetensors':b'user model'}.items():
        p=install/relative;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(content);unchanged[relative]=hashlib.sha256(content).hexdigest()
    helpers=''
    if recipe=='minimax-h3.iss':
        helpers='''var PrerequisiteRestart: Boolean;
function VCInstalled: Boolean; begin Result := True; end;
function WebViewInstalled: Boolean; begin Result := True; end;
'''
    script=tmp_path/'hook.iss'
    content=f'''[Setup]
AppId=H3-ARM-INTEGRATION-TEST-{recipe}
AppName=H3 hardware hook integration test
AppVersion=0.0.0
DefaultDirName={install}
PrivilegesRequired=lowest
Uninstallable=no
CreateUninstallRegKey=no
OutputDir={tmp_path}
OutputBaseFilename=hardware-hook-test
WizardStyle=modern
DisableDirPage=yes
DisableProgramGroupPage=yes
[Files]
Source: "{ROOT / 'scripts/configure_hardware.ps1'}"; DestDir: "{{app}}\\scripts"; Flags: ignoreversion
Source: "{ROOT / 'comfy_extensions/minimax_arm_compat/__init__.py'}"; DestDir: "{{app}}\\comfy_extensions\\minimax_arm_compat"; Flags: ignoreversion
[Code]
{helpers}
{hook}
'''
    script.write_text(content,encoding='utf-8-sig')
    subprocess.run([ISCC,'/Q',str(script)],capture_output=True,check=True,timeout=60)
    installer=tmp_path/'hardware-hook-test.exe'
    log=tmp_path/'install.log'
    result=subprocess.run([str(installer),'/VERYSILENT','/SUPPRESSMSGBOXES','/SP-','/NORESTART',f'/LOG={log}'],capture_output=True,timeout=60)
    assert result.returncode==0,log.read_text(encoding='utf-8-sig',errors='replace')
    profile=json.loads((install/'config/hardware-profile.json').read_text(encoding='utf-8'))
    assert profile['python_architecture']=='amd64'
    assert profile['host_architecture'] in {'amd64','arm64'}
    for relative,digest in unchanged.items():assert hashlib.sha256((install/relative).read_bytes()).hexdigest()==digest
    report=ROOT/'outputs/runtime/arm-integration320';report.mkdir(parents=True,exist_ok=True)
    (report/(recipe+'.json')).write_text(json.dumps({'recipe':recipe,'profile':profile,'exit_code':result.returncode,
        'installer_sha256':hashlib.sha256(installer.read_bytes()).hexdigest(),'files_preserved':list(unchanged)},ensure_ascii=False,indent=2),encoding='utf-8')
