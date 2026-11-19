"""启动器也能读取的轻量配置，不导入 Web 或推理依赖。"""
import json
import os
from pathlib import Path


def coordinator_only(root):
    path = Path(root) / 'config/cluster.json'
    if not path.exists():
        return False
    config = json.loads(path.read_text(encoding='utf-8-sig'))
    if not config.get('enabled'):
        return False
    own = next((n for n in config.get('nodes', []) if n.get('id') == config.get('node_id')), None)
    if own is None:
        raise ValueError('集群配置缺少当前节点')
    return not bool(own.get('gpu'))


def local_gpu_disabled(root, environment=None):
    if coordinator_only(root):
        return True
    if environment is None:
        config = Path(root) / 'deployment/node-env.json'
        if not config.is_file():
            return False
        environment = {**os.environ, **json.loads(config.read_text(encoding='utf-8'))}
    from .qwen_node_profile import detect_gpu

    return not detect_gpu(environment)['memory_mib']
