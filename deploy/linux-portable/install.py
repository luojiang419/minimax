"""在已有 Ubuntu 24.04 x86_64 主机部署完整 Linux 工作台。"""
from __future__ import annotations

import argparse
import configparser
import fcntl
import hashlib
import ipaddress
import json
import os
import platform
import pwd
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

PACKAGE = Path(__file__).resolve().parent
UNIT = 'minimax-workbench.service'
SYSTEM_PACKAGES = (
    'ca-certificates', 'python3.12-venv', 'ffmpeg', 'libgl1', 'libglib2.0-0t64',
    'libgomp1', 'libsndfile1',
)
PORT = 7890
VERSION = '0.1.20'


def run(*args, **kwargs):
    return subprocess.run([str(arg) for arg in args], check=True, **kwargs)


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def json_text(value):
    return json.dumps(value, ensure_ascii=False, indent=2) + '\n'


def atomic(path, data, mode=0o644):
    temporary = path.with_name(path.name + '.new')
    temporary.write_bytes(data if isinstance(data, bytes) else data.encode('utf-8'))
    temporary.chmod(mode)
    temporary.replace(path)


def package_manifest():
    manifest = json.loads((PACKAGE/'bundle.json').read_text(encoding='utf-8'))
    if manifest['version'] != VERSION:
        raise ValueError('应用包版本与安装器不一致')
    for name, expected in manifest['files'].items():
        path = PACKAGE/name
        if not path.is_file() or sha(path) != expected:
            raise ValueError('部署包 SHA-256 不匹配：' + name)
    return manifest


def endpoint(value):
    parsed = urlsplit(value)
    if (parsed.scheme not in {'http','https'} or not parsed.hostname or parsed.username or parsed.password
            or parsed.path not in {'','/'} or parsed.query or parsed.fragment):
        raise ValueError('访问地址需要完整的 HTTP 或 HTTPS 根地址')
    parsed.port  # 验证端口语法
    return value.rstrip('/')


def parse():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefix', type=Path, default=Path('/opt/minimax-workbench'))
    parser.add_argument('--model-dir', type=Path, help='现有 ComfyUI 模型目录，直接用符号链接接入')
    parser.add_argument('--mode', choices=('gpu','cpu'), default='gpu', help='默认 GPU，cpu 用于无卡测试')
    parser.add_argument('--gpu-workers',choices=('processes','threads'),default='processes',
                        help='threads 为同进程实验模式')
    parser.add_argument('--listen', type=ipaddress.ip_address, default=ipaddress.ip_address('127.0.0.1'))
    parser.add_argument('--public-url', type=endpoint, help='集群中登记的工作台访问地址')
    parser.add_argument('--cluster-key-file', type=Path, help='多主机同集群使用的同一份随机密钥文件')
    parser.add_argument('--name', default=socket.gethostname(), help='集群节点的显示名称')
    args = parser.parse_args()
    if args.mode=='cpu' and args.gpu_workers=='threads':
        parser.error('threads 需要 GPU 模式')
    if not args.listen.is_loopback and not args.public_url:
        parser.error('监听非回环地址时需要提供 --public-url')
    if not re.fullmatch(r'/[A-Za-z0-9._/-]+',str(args.prefix)) or args.prefix.is_symlink():
        parser.error('安装目录应为无空格的绝对路径，并且不能是符号链接')
    args.prefix = args.prefix.resolve()
    if args.prefix in {Path('/'),Path('/opt'),Path('/root'),Path('/home'),Path('/var')}:
        parser.error('请指定独立的安装子目录')
    if not args.name.strip() or len(args.name)>60:
        parser.error('节点名称长度应为 1～60 个字符')
    if args.public_url is None:
        host = str(args.listen) if args.listen.version == 4 else f'[{args.listen}]'
        args.public_url = f'http://{host}:{PORT}'
    return args


def system_check():
    os_release = platform.freedesktop_os_release()
    if os_release.get('ID') != 'ubuntu' or os_release.get('VERSION_ID') != '24.04':
        raise RuntimeError('此安装包适用于 Ubuntu 24.04 LTS x86_64')
    if sys.version_info[:2] != (3,12) or platform.machine() != 'x86_64':
        raise RuntimeError('需要 Python 3.12 和 x86_64 Linux')
    if os.geteuid() != 0:
        raise RuntimeError('需要 sudo 来安装系统依赖及启用系统服务')
    if not Path('/run/systemd/system').is_dir():
        raise RuntimeError('此主机未运行 systemd')
    missing = []
    for name in SYSTEM_PACKAGES:
        status = subprocess.run(['dpkg-query','-W','-f=${db:Status-Abbrev}',name],
                                capture_output=True,text=True)
        if not status.stdout.startswith('ii'):
            missing.append(name)
    if missing:
        run('apt-get','update')
        run('apt-get','install','-y','--no-install-recommends',*missing,
            env={**os.environ,'DEBIAN_FRONTEND':'noninteractive'})


def service_user():
    try:
        return pwd.getpwnam('minimax')
    except KeyError:
        run('useradd','--system','--no-create-home','--shell','/usr/sbin/nologin','minimax')
        return pwd.getpwnam('minimax')


def safe_member(root,name):
    path=PurePosixPath(name)
    if (path.is_absolute() or any(p in {'','.','..'} for p in name.split('/'))
            or '\\' in name or ':' in name):
        raise ValueError('应用包路径非法：'+name)
    target=root.joinpath(*path.parts)
    if not target.resolve().is_relative_to(root) or target.is_symlink():
        raise ValueError('应用文件指向安装目录之外：'+name)
    return target


def unpack_application(root, repairable):
    with zipfile.ZipFile(PACKAGE/'application.zip') as archive:
        receipt=json.loads(archive.read('linux-release.json'))
        files=receipt['files']
        if (receipt['version'] != VERSION or receipt['platform'] != 'linux_x86_64'
                or len(archive.namelist()) != len(files)+1
                or set(archive.namelist())!=set(files)|{'linux-release.json'}):
            raise ValueError('应用包的完整载荷清单不一致')
        for name, expected in files.items():
            target=safe_member(root,name)
            entry=archive.getinfo(name)
            if entry.is_dir() or stat.S_ISLNK(entry.external_attr>>16):
                raise ValueError('应用包包含链接或目录项')
            data=archive.read(entry)
            if hashlib.sha256(data).hexdigest()!=expected:
                raise ValueError('应用文件损坏：'+name)
            if target.is_file() and sha(target)==expected:
                continue
            if not repairable:
                raise RuntimeError('已安装应用文件发生变化：'+name)
            target.parent.mkdir(parents=True,exist_ok=True)
            atomic(target,data)
    return receipt


def grant_tree(path, user):
    """安装器管理的目录归服务账号。符号链接的目标归原所有人。"""
    for directory, dirs, files in os.walk(path, followlinks=False):
        os.chown(directory,user.pw_uid,user.pw_gid)
        for name in dirs+files:
            os.chown(Path(directory)/name,user.pw_uid,user.pw_gid,follow_symlinks=False)


def supervisor_config(root):
    template=(PACKAGE/'supervisord.ini').read_text(encoding='utf-8')
    template=template.replace('/root/minimax-node',str(root))
    template=template.replace('/root/miniconda3/bin/python',str(root/'venv/bin/python'))
    ini=configparser.ConfigParser(interpolation=None)
    ini.read_string(template)
    # 便携安装不使用 AutoDL 的缓存模型清理任务。
    ini.remove_section('program:cache-janitor')
    ini['program:linux-updater']={
        'command':f'{root}/venv/bin/python -u {root}/deployment/linux_updater.py',
        'autostart':'true','autorestart':'true','stopasgroup':'true','killasgroup':'true',
        'stdout_logfile':f'{root}/logs/linux-updater.log','redirect_stderr':'true',
    }
    with (root/'deployment/supervisord.ini').open('w',encoding='utf-8') as stream:
        ini.write(stream)


def model_location(args):
    if args.model_dir:
        path=args.model_dir.expanduser().resolve(strict=True)
        if not path.is_dir():
            raise ValueError('--model-dir 必须是现有模型目录')
        return path
    for name in ('models','model'):
        candidate=PACKAGE/name
        if candidate.is_dir():
            return candidate.resolve()
    return args.prefix/'models'


def configure(args, models, user):
    root, comfy = args.prefix, args.prefix/'comfy'
    runner = root/'venv/bin/python'
    node_env={
        'MINIMAX_COMFY_DIR':str(comfy),'MINIMAX_COMFY_PYTHON':str(runner),
        'MINIMAX_MANAGED_NODE':'1','MINIMAX_PORTABLE_NODE':'1',
        'MINIMAX_COMFY_INPUT_DIR':str(comfy/'input'),'MINIMAX_COMFY_OUTPUT_DIR':str(comfy/'output'),
        'MINIMAX_COMFY_HOST':'127.0.0.1','MINIMAX_COMFY_PORT':'8188',
        'MINIMAX_WEB_HOST':str(args.listen),'MINIMAX_WEB_PORT':str(PORT),
        'MINIMAX_GPU_WORKER_MODE':args.gpu_workers,
        'MINIMAX_COMFY_CPU':'1' if args.mode=='cpu' else '0','PYTHONUNBUFFERED':'1',
    }
    if args.mode=='cpu':
        node_env['CUDA_VISIBLE_DEVICES']=''
    else:
        node_env['ORT_PROVIDER']='CUDAExecutionProvider'
    (root/'config').mkdir(exist_ok=True)
    (root/'logs').mkdir(exist_ok=True)
    (root/'outputs/runtime').mkdir(parents=True,exist_ok=True)
    for name in ('input','output'):
        (comfy/name).mkdir(parents=True,exist_ok=True)
    models.mkdir(parents=True,exist_ok=True)
    link=comfy/'models'
    if link.is_symlink():
        if link.resolve()!=models:
            raise ValueError('已有 ComfyUI 模型链接与安装参数不匹配')
    else:
        if link.exists():
            raise ValueError('ComfyUI models 已有内容，请使用 --model-dir 接入')
        link.symlink_to(models,target_is_directory=True)
    if models==root/'models':
        os.chown(models,user.pw_uid,user.pw_gid)
    # 检查运行账号有权遍历、读取模型目录，避免只在 root 下查到模型。
    run('runuser','-u',user.pw_name,'--','test','-r',models)
    run('runuser','-u',user.pw_name,'--','test','-x',models)
    atomic(root/'deployment/node-env.json',json_text(node_env),0o600)
    os.chown(root/'deployment/node-env.json',user.pw_uid,user.pw_gid)
    cluster=root/'config/cluster.json'
    if not cluster.exists():
        secret=(args.cluster_key_file.read_text(encoding='utf-8').strip()
                if args.cluster_key_file else secrets.token_urlsafe(48))
        if len(secret)<32:
            raise ValueError('集群密钥至少 32 个字符')
        node='N'+secrets.token_hex(8)
        atomic(cluster,json_text({
            'schema':1,'enabled':True,'mode':'mesh','role':'peer','node_id':node,
            'coordinator_id':node,'secret':secret,'allow_private_http':True,
            'instance_host':socket.gethostname(),'nodes':[{
                'id':node,'name':args.name,'public_url':args.public_url,'urls':[],
                'enabled':True,'gpu':args.mode=='gpu','slots':1,
            }],
        }),0o600)
    update=root/'config/server-updates.json'
    if not update.exists():
        atomic(update,json_text({'policy':'disabled'}),0o600)
    settings=root/'config/control-panel-settings.json'
    if not settings.exists():
        atomic(settings,json_text({'acceleration_mode':'standard'}),0o600)
    supervisor_config(root)
    for name in ('requirements-portable.txt','check.py'):
        atomic(root/'deployment'/name,(PACKAGE/name).read_bytes())
    return node_env


def as_user(user,*command,**kwargs):
    return run('runuser','-u',user.pw_name,'--',*command,**kwargs)


def install_python(root, mode, user, node_env):
    venv=root/'venv'
    python=venv/'bin/python'
    if not python.is_file():
        as_user(user,sys.executable,'-m','venv',venv)
    cache=root/'outputs/runtime/portable-pip-cache'
    cache.mkdir(parents=True,exist_ok=True)
    os.chown(cache,user.pw_uid,user.pw_gid)
    pip=[python,'-m','pip','--disable-pip-version-check','--timeout','90','--retries','6',
         '--cache-dir',cache,'install']
    as_user(user,*pip,'pip>=25.3,<27')
    flavor='cpu' if mode=='cpu' else 'cu130'
    constraints=root/'deployment/portable-python-constraints.txt'
    torch_versions=[f'torch==2.12.1+{flavor}',f'torchvision==0.27.1+{flavor}',f'torchaudio==2.11.0+{flavor}']
    atomic(constraints,'\n'.join(torch_versions)+'\n')
    as_user(user,*pip,'--index-url',f'https://download.pytorch.org/whl/{flavor}',*torch_versions)
    requirements=root/'deployment/requirements-portable.txt'
    # App dependencies are needed before the verified, existing snapshot installer can be imported.
    as_user(user,*pip,'-c',constraints,'-r',requirements)
    manifest=json.loads((root/'scripts/h3-linux-dependencies.json').read_text(encoding='utf-8'))
    cache=root/'outputs/runtime/linux-dependencies'/manifest['version']
    cache.mkdir(parents=True,exist_ok=True)
    for name,key in (('nodes.zip','nodes'),('backend.zip','backend')):
        artifact=PACKAGE/'dependencies'/name
        if sha(artifact)!=manifest[key]['sha256']:
            raise ValueError('Linux 依赖包与应用清单不匹配：'+name)
        cached=cache/name
        if not cached.is_file() or sha(cached)!=manifest[key]['sha256']:
            temporary=cached.with_suffix('.incoming')
            shutil.copyfile(artifact,temporary)
            temporary.replace(cached)
    grant_tree(cache,user)
    comfy=Path(node_env['MINIMAX_COMFY_DIR'])
    dependency_args=[
        'from pathlib import Path; import sys; from app.linux_dependencies import prepare_linux_dependencies; '
        'prepare_linux_dependencies(Path(sys.argv[1]),Path(sys.argv[2]),lambda p,m: print(m,flush=True))',
        str(root),str(comfy),
    ]
    as_user(user,python,'-c',*dependency_args,cwd=root,env={**os.environ,**node_env})
    as_user(user,*pip,'-c',constraints,'-r',comfy/'requirements.txt')
    as_user(user,*pip,'-c',constraints,'onnxruntime==1.27.0' if mode=='cpu' else 'onnxruntime-gpu==1.27.0')
    as_user(user,*pip,'--no-deps','insightface==1.0.1')
    as_user(user,python,'-c','import torch,torchvision,torchaudio,fastapi,av,safetensors; print(torch.__version__)')


def boot(root, user):
    unit=Path('/etc/systemd/system')/UNIT
    content=f"""[Unit]
Description=MiniMax H3 Workbench
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User={user.pw_name}
Group={user.pw_gid}
WorkingDirectory={root}
Environment=HOME={root}
Environment=PATH={root}/venv/bin:/usr/local/bin:/usr/bin:/bin
ExecStart={root}/venv/bin/supervisord -n -c {root}/deployment/supervisord.ini
ExecStop={root}/venv/bin/supervisorctl -c {root}/deployment/supervisord.ini shutdown
Restart=on-failure
TimeoutStopSec=180

[Install]
WantedBy=multi-user.target
"""
    if unit.exists() and unit.read_text(encoding='utf-8')!=content:
        raise RuntimeError('已有同名 systemd 服务，停止覆盖：'+str(unit))
    atomic(unit,content)
    run('systemctl','daemon-reload')
    run('systemctl','enable','--now',UNIT)


def wait_ready(args):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    host='[::1]' if args.listen.version==6 else '127.0.0.1'
    if not args.listen.is_unspecified:
        host=f'[{args.listen}]' if args.listen.version==6 else str(args.listen)
    endpoints=[f'http://{host}:{PORT}/api/workbench/bootstrap']
    if args.mode=='cpu':
        endpoints.append('http://127.0.0.1:8188/system_stats')
    deadline=time.monotonic()+300
    for url in endpoints:
        while time.monotonic()<deadline:
            try:
                with opener.open(url,timeout=5) as response:
                    data=json.load(response)
                    if data:
                        break
            except (OSError,ValueError):
                pass
            time.sleep(2)
        else:
            raise TimeoutError(f'服务未通过启动探测：{url}。请查看 {args.prefix}/logs')


def main():
    args=parse()
    package=package_manifest()
    system_check()
    model_dir=model_location(args)
    root=args.prefix
    root.mkdir(parents=True,exist_ok=True)
    with (root/'.portable-install.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        state_path=root/'.portable-install.json'
        expected={'app_sha256':package['files']['application.zip'],'mode':args.mode,
                  'gpu_workers':args.gpu_workers,
                  'model_dir':str(model_dir),'listen':str(args.listen),'public_url':args.public_url,
                  'name':args.name}
        if state_path.exists():
            state=json.loads(state_path.read_text())
            state.setdefault('gpu_workers','processes')
            if any(state.get(key)!=value for key,value in expected.items()):
                raise RuntimeError('该目录已用不同参数初始化，请使用原安装参数或新目录')
        else:
            if any(path.name not in {'models','.portable-install.lock'} for path in root.iterdir()):
                raise RuntimeError('安装目标包含已有数据，请选择独立目录')
            state={**expected,'installed':False}
            atomic(state_path,json_text(state),0o600)
        user=service_user()
        if not state['installed']:
            unpack_application(root,repairable=True)
            env=configure(args,model_dir,user)
            os.chown(root,user.pw_uid,user.pw_gid)
            for path in (root/'app',root/'config',root/'logs',root/'outputs',root/'comfy',
                         root/'deployment',root/'scripts'):
                grant_tree(path,user)
            install_python(root,args.mode,user,env)
        boot(root,user)
        wait_ready(args)
        atomic(state_path,json_text({**expected,'installed':True}),0o600)
    print(f'安装完成  {args.public_url}')
    print(f'模型目录  {model_dir}')
    print(f'服务状态  systemctl status {UNIT}')


if __name__=='__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        raise SystemExit(f'安装失败：{error}') from None
