"""启动器也能读取的轻量配置，不导入 Web 或推理依赖。"""
import json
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
