"""Windows 原生自启与更新器集成测试，不覆盖用户安装。

先用 Tauri --debug --config 指定 identifier=local.minimax.h3.cloud.operator.test219
构建隔离测试程序，再执行本脚本。仅接受含此标识的二进制；安装器为本地测试桩。
"""
from pathlib import Path
import ctypes,hashlib,json,os,shutil,socket,subprocess,tempfile,time,unittest
if os.name != "nt":
    raise unittest.SkipTest("原生运营端集成测试仅在 Windows 运行")
import winreg
import httpx,psutil
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
IDENTIFIER='local.minimax.h3.cloud.operator.test219'
RUN_KEY=r'Software\Microsoft\Windows\CurrentVersion\Run'
RUN_VALUE='MiniMaxStudioCloudOperator'


def processes(exe):
    result=[]
    for process in psutil.process_iter(['exe']):
        try:
            if process.info['exe'] and Path(process.info['exe']).resolve()==exe.resolve():result.append(process)
        except (psutil.Error,OSError):pass
    return result


def has_visible_window(pid):
    found=[]
    callback_type=ctypes.WINFUNCTYPE(ctypes.c_bool,ctypes.c_void_p,ctypes.c_void_p)
    @callback_type
    def collect(handle,_):
        owner=ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(handle),ctypes.byref(owner))
        if owner.value==pid and ctypes.windll.user32.IsWindowVisible(ctypes.c_void_p(handle)):
            title=ctypes.create_unicode_buffer(512);ctypes.windll.user32.GetWindowTextW(ctypes.c_void_p(handle),title,512)
            if title.value=='运营端隔离测试':found.append(handle)
        return True
    ctypes.windll.user32.EnumWindows(collect,0)
    return bool(found)


def main():
    source=ROOT/'.tmp/workbench-release-target/debug/minimax-cloud-operator.exe'
    assert IDENTIFIER.encode() in source.read_bytes(),'Native test requires the isolated application identifier'
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER,RUN_KEY) as key:
        try:original=winreg.QueryValueEx(key,RUN_VALUE)
        except FileNotFoundError:original=None
    with tempfile.TemporaryDirectory(prefix='operator-native219-',ignore_cleanup_errors=True) as temp:
        directory=Path(temp);exe=directory/'minimax-cloud-operator.exe';shutil.copyfile(source,exe)
        profile=Path(os.environ['LOCALAPPDATA'])/IDENTIFIER
        assert profile.name==IDENTIFIER
        profile.mkdir(parents=True,exist_ok=True)
        config=json.loads((ROOT/'.private/operator219/test.conf.json').read_text(encoding='utf-8'))
        arguments=config['app']['windows'][0]['additionalBrowserArgs']
        port=int(next(a.split('=')[1] for a in arguments.split() if a.startswith('--remote-debugging-port=')))
        env={**os.environ,'WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS':f'--remote-debugging-port={port} --remote-debugging-address=127.0.0.1 --remote-allow-origins=*',
             'WEBVIEW2_USER_DATA_FOLDER':str(directory/'webview-profile')}
        child=subprocess.Popen([str(exe),'--autostart'],env=env,creationflags=subprocess.CREATE_NO_WINDOW,
                               stdout=open(ROOT/'.private/operator219/native-stdout.log','w',encoding='utf-8'),stderr=open(ROOT/'.private/operator219/native-stderr.log','w',encoding='utf-8'))
        endpoint=f'http://127.0.0.1:{port}'
        try:
            with sync_playwright() as pw:
                def connect():
                    last_error=''
                    deadline=time.monotonic()+40
                    while time.monotonic()<deadline:
                        try:
                            httpx.get(endpoint+'/json/version',timeout=3,trust_env=False).raise_for_status()
                            browser=pw.chromium.connect_over_cdp(endpoint,timeout=3000)
                            page=browser.contexts[0].pages[0]
                            page.wait_for_function("Boolean(window.__TAURI__?.core?.invoke)",timeout=5000)
                            return browser,page
                        except Exception as error:last_error=str(error);time.sleep(.2)
                    children=psutil.Process(child.pid).children(recursive=True) if child.poll() is None else []
                    print('Native children:',[(p.name(),[a for a in p.cmdline() if 'debugging' in a]) for p in children])
                    print('Native stdout:',(ROOT/'.private/operator219/native-stdout.log').read_text(encoding='utf-8',errors='replace')[-1500:])
                    raise AssertionError(f'Isolated WebView2 did not become ready; child={child.poll()}; last={last_error[:700]}')
                def invoke(page,name,args=None):
                    return page.evaluate('([name,args])=>window.__TAURI__.core.invoke(name,args)',[name,args or {}])
                browser,page=connect()
                settings=invoke(page,'operator_get_maintenance_settings')
                current=json.loads((ROOT/'cloud-operator/package.json').read_text(encoding='utf-8'))['version']
                assert settings['currentVersion']==current,settings
                major,minor,patch=map(int,current.split('.'))
                assert not has_visible_window(child.pid),'Autostart must remain in tray'
                assert (profile/'updates').is_dir(),'Isolated settings path mismatch'
                invoke(page,'operator_set_auto_check',{'enabled':False})
                invoke(page,'operator_set_autostart',{'enabled':True})
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,RUN_KEY) as key:
                    command=winreg.QueryValueEx(key,RUN_VALUE)[0]
                assert command==f'"{exe}" --autostart',command
                assert invoke(page,'operator_get_maintenance_settings')['autostart'] is True
                invoke(page,'operator_set_autostart',{'enabled':False})
                assert invoke(page,'operator_get_maintenance_settings')['autostart'] is False
                invoke(page,'operator_set_close_behavior',{'value':'taskbar'})
                page.wait_for_function("!document.querySelector('#operatorUpdateBadge')?.disabled",timeout=90000)
                checked=invoke(page,'operator_check_update')
                assert checked['source'].endswith('/updates/cloud-operator/latest.json')
                assert isinstance(checked['available'],bool)
                stub_source=directory/'installer.rs'
                stub_source.write_text(r'''#![windows_subsystem="windows"]
fn main(){let args=std::env::args().collect::<Vec<_>>();let root=args.iter().find_map(|a|a.strip_prefix("/DIR=")).expect("root argument");std::fs::write(std::path::Path::new(root).join("installer-fixture.json"),format!("{:?}",args)).unwrap();}
''',encoding='utf-8')
                stub=directory/'fixture-installer.exe'
                subprocess.run(['rustc',str(stub_source),'-o',str(stub)],check=True,capture_output=True)
                def cycle(target_version,payload,success):
                    nonlocal browser,page
                    updates=profile/'updates';name=f'MiniMax-Studio-Cloud-Operator-Setup-{target_version}.exe'
                    manifest={'version':target_version,'notes':'本地隔离测试，不发布到更新源','asset':{'name':name,
                        'url':f'https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/cloud-operator/releases/{target_version}/{name}',
                        'size':len(payload),'sha256':hashlib.sha256(payload).hexdigest()}}
                    (updates/name).write_bytes(payload)
                    (updates/f'checked-{target_version}.json').write_text(json.dumps(manifest),encoding='utf-8')
                    prior={p.pid for p in processes(exe)};assert len(prior)==1
                    try:invoke(page,'operator_install_update',{'expectedVersion':target_version})
                    except Exception:pass  # 退出旧进程会关闭当前 WebView2 连接。
                    deadline=time.monotonic()+35
                    while time.monotonic()<deadline:
                        current={p.pid for p in processes(exe)}
                        if current and current.isdisjoint(prior):break
                        time.sleep(.2)
                    else:raise AssertionError('Independent updater did not restart the isolated operator')
                    browser,page=connect()
                    result=invoke(page,'operator_get_maintenance_settings')
                    assert result['lastResult']['success'] is success,result
                    assert result['autoCheck'] is False
                    assert any(has_visible_window(p.pid) for p in processes(exe)),'Update restart must show the operator'
                    assert invoke(page,'operator_get_close_behavior')=='taskbar'
                cycle(f'{major}.{minor}.{patch+1}',stub.read_bytes(),True)
                assert (directory/'installer-fixture.json').is_file()
                cycle(f'{major}.{minor}.{patch+2}',b'MZ-invalid-test-installer',False)
                print('PASS: native IPC, startup tray/normal restart visibility, real HKCU startup toggle/restore, ModelScope source check, independent updater handoff, installer arguments/restart and failed-install recovery; settings preserved')
        finally:
            for process in processes(exe):
                try:process.terminate();process.wait(timeout=5)
                except psutil.Error:pass
            if child.poll() is None:child.terminate();child.wait(timeout=5)
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER,RUN_KEY) as key:
                if original is None:
                    try:winreg.DeleteValue(key,RUN_VALUE)
                    except FileNotFoundError:pass
                else:winreg.SetValueEx(key,RUN_VALUE,0,original[1],original[0])


if __name__=='__main__':main()
