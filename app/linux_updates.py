"""Linux服务器独立更新引擎；仅标准库，更新控制进程不随Web/API退出。"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from pathlib import Path, PurePosixPath

from .cluster_config import local_gpu_disabled

CHANNEL='https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/linux/latest.json'
REPO_PATH='/models/jiangjiang419/minimaxh3/resolve/master/'
ACTIVE={'queued','running','pending','preparing','submitting'}
ALLOWED_ROOTS={'app','web','scripts','comfy_extensions','third_party','tools'}
DEPLOY_FILES={'run_service.py','gpu_runtime.py','runtime_watchdog.py','cache_janitor.py','linux_updater.py',
              'prepare_models.py','build-llama.py','install_llama.py','models.json','native-repair.txt','llama-assets.json',
              'start-node.sh','gateway.cjs','platform-origin.cjs','install_linux_updater.py','repair-node.py'}


def read_json(path: Path, default):
    try:return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:return default


def write_json(path: Path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        os.replace(temporary,path)
    finally:temporary.unlink(missing_ok=True)


def sha256(path: Path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def version(value):
    if not isinstance(value,str) or not re.fullmatch(r'\d+\.\d+\.\d+',value):raise ValueError('Linux版本号必须为x.y.z')
    return tuple(map(int,value.split('.')))


def managed_path(name):
    if not isinstance(name,str) or '\\' in name or ':' in name or '\x00' in name:return False
    path=PurePosixPath(name)
    if path.is_absolute() or any(part in {'..','.',''} for part in name.split('/')):return False
    if any(part in {'.git','__pycache__','node_modules','.env'} for part in path.parts):return False
    if len(path.parts)==1:return name in {'linux-version.json','requirements.txt','requirements-image.txt','requirements-node.txt'}
    if path.parts[0]=='deployment':return len(path.parts)==2 and path.name in DEPLOY_FILES
    return path.parts[0] in ALLOWED_ROOTS and path.suffix.lower() not in {'.safetensors','.gguf','.pth','.pt','.ckpt','.zip','.whl','.sqlite3','.db'}


def trusted_url(url):
    parsed=urllib.parse.urlsplit(url)
    if parsed.scheme!='https' or parsed.hostname!='modelscope.cn' or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError('更新只接受官方魔塔HTTPS地址')
    if not parsed.path.startswith(REPO_PATH):raise ValueError('更新仓库不匹配')
    return url


def validate_manifest(data):
    if data.get('schema')!=1 or data.get('platform')!='linux_x86_64' or data.get('channel')!='linux':
        raise ValueError('更新清单不是Linux独立通道')
    version(data.get('version'))
    asset=data.get('asset',{})
    name=f"minimax-server-linux-{data['version']}.zip"
    if asset.get('name')!=name or not isinstance(asset.get('size'),int) or not 0<asset['size']<=512*1024**2:
        raise ValueError('Linux应用包名称或大小无效')
    if not re.fullmatch('[0-9a-f]{64}',asset.get('sha256','')):raise ValueError('更新包缺少SHA256')
    trusted_url(asset.get('url',''))
    if urllib.parse.urlsplit(asset['url']).path!=REPO_PATH+f"updates/linux/releases/{data['version']}/{name}":
        raise ValueError('应用包必须使用Linux不可变版本目录')
    if data.get('updater_protocol')!=1:raise ValueError('请先升级服务器独立更新器')
    return data


class UpdateEngine:
    def __init__(self,root: Path, *, get_json=None, run=None, downloader=None):
        self.root=root.resolve();self.folder=self.root/'outputs/runtime/server-updates'
        self.folder.mkdir(parents=True,exist_ok=True)
        self.get_json=get_json or self._get_json;self.run=run or self._run
        self.downloader=downloader or self._download
        self.restarted=False

    def current(self):return read_json(self.root/'linux-version.json',{'version':'0.0.0'})['version']
    def settings(self):return {'policy':'automatic','checkIntervalSeconds':21600,**read_json(self.root/'config/server-updates.json',{})}
    def state(self):return {'supported':True,'currentVersion':self.current(),'phase':'idle','message':'尚未检查更新',**read_json(self.folder/'state.json',{})}
    def status(self,phase,message,**values):
        data={**self.state(),**values,'phase':phase,'message':message,'updatedAt':time.time(),'currentVersion':self.current()}
        write_json(self.folder/'state.json',data);return data

    @staticmethod
    def _get_json(url):
        request=urllib.request.Request(url,headers={'Cache-Control':'no-cache','User-Agent':'MiniMax-Linux-Updater/1'})
        with urllib.request.urlopen(request,timeout=20) as response:
            data=response.read(2*1024**2+1)
            if len(data)>2*1024**2:raise ValueError('更新状态响应过大')
            return json.loads(data)

    @staticmethod
    def _run(args):return subprocess.run(args,check=True,capture_output=True,text=True,timeout=180)

    def _download(self,spec,target):
        trusted_url(spec['url']);temporary=target.with_suffix('.partial')
        try:
            with urllib.request.urlopen(spec['url'],timeout=90) as response,temporary.open('wb') as output:
                loaded=0;last=0
                while chunk:=response.read(1024**2):
                    loaded+=len(chunk)
                    if loaded>spec['size']:raise ValueError('下载大小超过清单')
                    output.write(chunk)
                    if time.monotonic()-last>.5:
                        self.status('downloading','正在下载Linux更新',progress=round(loaded/spec['size']*100,1));last=time.monotonic()
            if temporary.stat().st_size!=spec['size'] or sha256(temporary)!=spec['sha256']:raise ValueError('下载包大小或SHA256不匹配')
            os.replace(temporary,target)
        finally:temporary.unlink(missing_ok=True)

    def check(self,install=False,automatic=False):
        self.status('checking','正在检查Linux服务器更新',error=None)
        manifest=validate_manifest(self.get_json(CHANNEL+'?t='+str(int(time.time()))))
        if (self.root/'config/public-release.json').is_file() and manifest.get('edition','full')!='video-clone':
            raise ValueError('当前通道为完整自用版，公开版需使用匹配的发行包')
        write_json(self.folder/'latest.json',manifest)
        available=version(manifest['version'])>version(self.current())
        common={'latestVersion':manifest['version'],'available':available,'notes':manifest.get('notes',''),'checkedAt':time.time()}
        if not available:return self.status('latest','已是最新Linux版本',downloaded=False,progress=100,**common)
        self.status('downloading','发现新版本，正在准备更新',**common)
        target=self.folder/manifest['asset']['name']
        if not target.is_file() or sha256(target)!=manifest['asset']['sha256'] or target.stat().st_size!=manifest['asset']['size']:
            self.downloader(manifest['asset'],target)
        # 下载成功也先完成完整内容检查，再允许进入等待安装。
        self.inspect_archive(target,manifest)
        write_json(self.folder/'pending.json',{'manifest':manifest,'install':install,'automatic':automatic,
                                             'confirmed':bool(install and not automatic)})
        return self.status('waiting' if install else 'downloaded','更新已下载，等待当前任务结束后自动安装' if install else '更新已下载',
                           downloaded=True,progress=100,**common)

    def inspect_archive(self,path,manifest):
        with zipfile.ZipFile(path) as archive:
            infos=archive.infolist();names=[item.filename for item in infos]
            if len(names)!=len(set(names)) or len(names)>20000:raise ValueError('更新包包含重复或过多文件')
            if sum(item.file_size for item in infos)>1024**3:raise ValueError('应用包解压大小异常')
            for item in infos:
                if item.is_dir() or stat.S_ISLNK(item.external_attr>>16):raise ValueError('更新包不能包含目录项或符号链接')
                if item.filename!='linux-release.json' and not managed_path(item.filename):raise ValueError('更新包路径不受管理：'+item.filename)
            receipt=json.loads(archive.read('linux-release.json'))
            if receipt.get('platform')!='linux_x86_64' or receipt.get('version')!=manifest['version']:raise ValueError('包内版本与更新清单不一致')
            files=receipt.get('files',{})
            if not isinstance(files,dict) or set(files)!=(set(names)-{'linux-release.json'}):raise ValueError('包内文件清单不完整')
            required={'app/server.py','app/linux_updates.py','app/h3_dependencies.py','app/linux_dependencies.py','app/comfy_client.py',
                      'deployment/run_service.py','deployment/linux_updater.py','scripts/h3-dependencies.json','scripts/h3-linux-dependencies.json','web/index.html','linux-version.json'}
            if not required.issubset(files):raise ValueError('更新包缺少完整启动或依赖补齐程序')
            for name,expected in files.items():
                if hashlib.sha256(archive.read(name)).hexdigest()!=expected:raise ValueError('包内文件校验失败：'+name)
            if json.loads(archive.read('linux-version.json')).get('version')!=manifest['version']:raise ValueError('版本标记无效')
            dependencies=json.loads(archive.read('scripts/h3-linux-dependencies.json'))
            if dependencies.get('platform')!='linux_x86_64' or not dependencies.get('backend') or not dependencies.get('nodes'):
                raise ValueError('Linux依赖清单不完整')
            return receipt

    def idle(self):
        # API存活但无法查询时保持等待，不能把请求失败当成空闲。
        for route,key in [('/api/jobs','items'),('/api/clone/tasks','items'),('/api/clone/openjutsu/tasks','items'),
                          ('/api/image-studio/jobs','jobs'),('/api/batch-tasks','items')]:
            if route.startswith('/api/image') and (self.root/'config/public-release.json').is_file():continue
            data=self.get_json('http://127.0.0.1:7890'+route)
            if any(item.get('status') in ACTIVE for item in data[key]):return False
        if not local_gpu_disabled(self.root):
            try:
                pool=self.get_json('http://127.0.0.1:7890/api/gpu-pool')
            except urllib.error.HTTPError as error:
                if error.code!=404:raise
                pool={}
            if pool.get('mode')=='pool':
                if pool.get('queues_busy'):return False
            else:
                queue=self.get_json('http://127.0.0.1:8188/queue')
                if queue.get('queue_running') or queue.get('queue_pending'):return False
        for path in (self.folder/'active-requests').glob('*.json'):
            # Windows的os.kill(pid,0)不具有POSIX探测语义；仅Linux清理失效请求。
            if os.name=='nt':return False
            try:os.kill(int(path.name.split('-')[0]),0)
            except ProcessLookupError:path.unlink(missing_ok=True)
            else:return False
        return True

    def control(self,action,*services):
        from .managed_service import supervisor_command

        return self.run(supervisor_command(self.root)+[action,*services])

    def target(self,name):
        checked='web/'+name.removeprefix('public-web/') if name.startswith('public-web/') else name
        if not managed_path(checked):raise ValueError('非法应用路径')
        target=self.root/name
        if not target.resolve().is_relative_to(self.root):raise ValueError('应用文件不能指向安装目录之外')
        return target

    def rollback(self,transaction):
        self.status('rolling_back','更新未完成，正在恢复旧版本')
        backup=Path(transaction['backup'])
        if not backup.resolve().is_relative_to(self.folder/'backups'):raise ValueError('回退路径非法')
        for name,existed in transaction['files'].items():
            target=self.target(name)
            if existed:
                target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(backup/name,target)
            else:target.unlink(missing_ok=True)
        for item in transaction.get('dependencies',[]):
            target=Path(item['target'])
            allowed=[Path(transaction['comfy']).resolve(),Path(transaction['site']).resolve(),
                     *[Path(path).resolve() for path in sys.path if path.endswith('site-packages')]]
            if not any(target.resolve().is_relative_to(folder) for folder in allowed):raise ValueError('依赖回退路径非法')
            if item['existed']:target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(backup/item['backup'],target)
            else:target.unlink(missing_ok=True)
        for service in transaction['services']:self.control('start',service)
        (self.folder/'transaction.json').unlink(missing_ok=True)
        self.status('failed','更新失败，已恢复旧版本',failedVersion=transaction['version'],available=True)

    def recover(self):
        transaction=read_json(self.folder/'transaction.json',None)
        if transaction:
            if transaction.get('phase')=='prepared':(self.folder/'transaction.json').unlink()
            else:
                for service in reversed(transaction['services']):self.control('stop',service)
                self.rollback(transaction)
        marker=self.root/'config/server-update-maintenance.json'
        marker.unlink(missing_ok=True)

    def apply(self):
        pending=read_json(self.folder/'pending.json',None)
        if not pending or not pending.get('install') or not pending.get('confirmed'):return False
        manifest=validate_manifest(pending['manifest'])
        if version(manifest['version'])<=version(self.current()):
            (self.folder/'pending.json').unlink(missing_ok=True);return False
        if not self.idle():self.status('waiting','更新已就绪，等待生成或上传任务结束');return False
        marker=self.root/'config/server-update-maintenance.json'
        marker.parent.mkdir(parents=True,exist_ok=True)
        with marker.open('x') as stream:json.dump({'version':manifest['version']},stream)
        transaction=None
        try:
            if not self.idle():self.status('waiting','等待当前请求完成');return False
            path=self.folder/manifest['asset']['name']
            if path.stat().st_size!=manifest['asset']['size'] or sha256(path)!=manifest['asset']['sha256']:raise ValueError('安装前更新包校验失败')
            receipt=self.inspect_archive(path,manifest)
            backup=self.folder/'backups'/f"{self.current()}-{uuid.uuid4().hex}";backup.mkdir(parents=True)
            stage=self.folder/'staging'/uuid.uuid4().hex;stage.mkdir(parents=True)
            with zipfile.ZipFile(path) as archive:
                for name in receipt['files']:
                    destination=stage/name;destination.parent.mkdir(parents=True,exist_ok=True);destination.write_bytes(archive.read(name))
            # 依赖先下载和校验，真正写入需在服务停止后进行。
            import sysconfig

            from .linux_dependencies import (
                dependency_plan,
                prefetch_linux_dependencies,
                prepare_linux_dependencies,
            )
            environment=read_json(self.root/'deployment/node-env.json',{})
            comfy=Path(environment.get('MINIMAX_COMFY_DIR',os.environ.get('MINIMAX_COMFY_DIR','/root/minimax-comfy')))
            site=Path(sysconfig.get_paths()['purelib'])
            _,missing=dependency_plan(stage,comfy,python_root=self.root)
            if missing:prefetch_linux_dependencies(stage,comfy,self.root)
            worker_files={'deployment/run_service.py','deployment/gpu_runtime.py','app/linux_gpu_workers.py','app/gpu_pool.py',
                          'app/comfy_thread_host.py','app/comfy_thread_state.py','app/linux_process_identity.py'}
            restart_workers=any(not (self.root/name).is_file() or sha256(self.root/name)!=receipt['files'][name]
                                for name in worker_files & receipt['files'].keys())
            services=['minimax-comfy','minimax-api'] if (missing or restart_workers) and not local_gpu_disabled(self.root) and (self.root/'deployment/node-env.json').is_file() else ['minimax-api']
            transaction={'version':manifest['version'],'backup':str(backup),'services':services,'files':{},'dependencies':[],'phase':'prepared',
                         'comfy':str(comfy),'site':str(site)}
            application={name:stage/name for name in receipt['files']}
            if (self.root/'public-web').is_dir():
                application.update({'public-web/'+name.removeprefix('web/'):stage/name for name in receipt['files'] if name.startswith('web/')})
            if shutil.disk_usage(self.root).free<sum(source.stat().st_size for source in application.values())*3+64*1024**2:
                raise OSError('磁盘空间不足，暂未停止服务')
            for name in application:
                target=self.target(name);transaction['files'][name]=target.is_file()
                if target.is_file():saved=backup/name;saved.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(target,saved)
            for files in missing.values():
                for _,target in files:
                    name='dependencies/'+str(len(transaction['dependencies']))
                    existed=target.is_file()
                    transaction['dependencies'].append({'target':str(target),'backup':name,'existed':existed})
                    if existed:saved=backup/name;saved.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(target,saved)
            write_json(self.folder/'transaction.json',transaction)
            self.status('installing','正在安装更新，完成后自动恢复服务')
            # watchdog与更新器共用GPU锁，避免更新期间它启动旧服务。
            from .process_lock import InterProcessLock
            with InterProcessLock(self.root/'outputs/runtime/clone-gpu.lock',1):
                if not self.idle():
                    (self.folder/'transaction.json').unlink();self.status('waiting','任务状态发生变化，稍后继续');return False
                transaction['phase']='switching';write_json(self.folder/'transaction.json',transaction)
                for service in reversed(services):self.control('stop',service)
                for name,source in application.items():
                    target=self.target(name);target.parent.mkdir(parents=True,exist_ok=True)
                    temporary=target.with_name(target.name+'.update-new');shutil.copy2(source,temporary);os.replace(temporary,target)
                if missing:prepare_linux_dependencies(self.root,comfy)
                self.status('restarting','正在重启服务并检查新版本')
                for service in services:self.control('start',service)
                self.healthy()
            (self.folder/'transaction.json').unlink();(self.folder/'pending.json').unlink()
            shutil.rmtree(stage)
            self.status('complete','Linux服务器已更新，刷新页面获得新功能',available=False,downloaded=False,progress=100,failedVersion=None)
            self.restarted=True;return True
        except BaseException as failure:
            if transaction and (self.folder/'transaction.json').exists():
                if transaction.get('phase')=='prepared':
                    (self.folder/'transaction.json').unlink()
                    if isinstance(failure,TimeoutError):self.status('waiting','后台正在维护，稍后自动继续更新');return False
                    raise
                for service in reversed(transaction['services']):
                    try:self.control('stop',service)
                    except (OSError,subprocess.SubprocessError) as error:
                        self.status('rolling_back','旧服务已停止或暂不可用：'+str(error))
                self.rollback(transaction)
            raise
        finally:marker.unlink(missing_ok=True)

    def healthy(self):
        cpu_only=local_gpu_disabled(self.root)
        for _ in range(60):
            try:
                status=self.get_json('http://127.0.0.1:7890/api/status')
                runtime=self.get_json('http://127.0.0.1:7890/api/server-updates/runtime')
                if (cpu_only or status.get('ready')) and runtime.get('version')==self.current():return
            except (OSError,ValueError):pass
            time.sleep(1)
        raise RuntimeError('新版服务启动校验失败')

    def tick(self):
        request=read_json(self.folder/'request.json',None)
        if request:
            (self.folder/'request.json').unlink(missing_ok=True)
            if request.get('action')=='check':self.check()
            elif request.get('action')=='install':
                pending=read_json(self.folder/'pending.json',None)
                if pending:pending.update(install=True,automatic=False,confirmed=True);write_json(self.folder/'pending.json',pending)
                else:self.check(install=True)
        elif self.settings()['policy']=='automatic' and time.time()-self.state().get('checkedAt',0)>=self.settings()['checkIntervalSeconds']:
            pending=read_json(self.folder/'pending.json',{})
            if not pending.get('confirmed'):self.check(automatic=True)
        if self.state().get('failedVersion')==self.state().get('latestVersion') and not request:return
        pending=read_json(self.folder/'pending.json',{})
        # 老版本自动安装请求也必须重新取得用户确认，升级后不能沿用旧排队状态。
        if pending.get('install') and not pending.get('confirmed'):
            pending.update(install=False,automatic=False);write_json(self.folder/'pending.json',pending)
            self.status('downloaded','更新已下载，等待选择立即更新或下次更新')
        if pending.get('automatic') and self.settings()['policy']!='automatic' and not request:return
        self.apply()
