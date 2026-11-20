"""MiniMax图片模型及依赖自动准备，选择时后台下载，生成时在GPU锁内启用。"""
import json,threading,time,os
from pathlib import Path
from .clone_depth_runtime import download_verified
from .process_lock import InterProcessLock

def prepare_models(root,emit=lambda *_:None):
    if os.environ.get('MINIMAX_PORTABLE_NODE')=='1':
        from .comfy_client import ComfyClient
        client=ComfyClient()
        try:
            if 'MiniMaxH3ImageConditioning' not in client._get_json('/object_info'):
                raise ValueError('当前Linux后端未提供MiniMax Image兼容节点；可先接入兼容后端，或使用命令行仅准备模型')
        finally:client._startup_executor.shutdown(wait=False)
    from .config import COMFY_DIR,ROOT_DIR
    root=Path(root);models=COMFY_DIR/'models' if root==ROOT_DIR else root/'vendor/ComfyUI/models'
    data=json.loads((root/'scripts/minimax-image-models.json').read_text(encoding='utf-8'))
    for relative,spec in data['models'].items():
        target=models/relative
        with InterProcessLock(root/'outputs/runtime/minimax-image-models'/ (target.name+'.lock'),6*3600):
            download_verified(spec['urls'],target,spec,emit)

def install(root,comfy):
    from .minimax_image_dependencies import install as apply
    return apply(root,comfy)

class Preparation:
    def __init__(self,root):
        self.root=Path(root);self.lock=threading.Lock();self.worker=None
        self.value={'state':'idle','progress':0,'message':'选择MiniMax Image后自动检查模型和依赖'}
    def status(self):
        with self.lock:return dict(self.value)
    def emit(self,progress,message):
        with self.lock:self.value.update(progress=progress,message=message,updated_at=time.time())
    def start(self):
        with self.lock:
            if self.worker and self.worker.is_alive():return dict(self.value)
            if self.value['state']=='ready':
                data=json.loads((self.root/'scripts/minimax-image-models.json').read_text(encoding='utf-8'))
                from .config import COMFY_DIR,ROOT_DIR
                models=COMFY_DIR/'models' if self.root==ROOT_DIR else self.root/'vendor/ComfyUI/models'
                if all((models/name).is_file() and (models/name).stat().st_size==spec['size'] for name,spec in data['models'].items()):return dict(self.value)
            self.value.update(state='preparing',progress=0,message='正在检查MiniMax Image模型和依赖')
            self.worker=threading.Thread(target=self.run,daemon=True,name='minimax-image-prepare');self.worker.start()
            return dict(self.value)
    def run(self):
        try:
            from .config import COMFY_DIR,ROOT_DIR
            from .minimax_image_dependencies import cached,cache_base
            comfy=COMFY_DIR if self.root==ROOT_DIR else self.root/'vendor/ComfyUI'
            prepare_models(self.root,self.emit)
            if os.environ.get('MINIMAX_PORTABLE_NODE')!='1':
                cached(self.root,self.emit);cache_base(self.root,comfy,self.emit)
            with self.lock:self.value.update(state='ready',progress=100,message='MiniMax Image资源已就绪，生成时自动启用后端')
        except Exception as e:
            with self.lock:self.value.update(state='failed',message=str(e),error=str(e))
