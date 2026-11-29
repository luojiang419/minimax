"""复用已通过画质验收的 API 图，在原服务器提交新提示词。"""
import argparse
import json
from pathlib import Path
import secrets
import sys
from datetime import datetime

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from scripts.tasks.youyun359 import validate_server as runner

directory = ROOT / 'outputs/youyun360/approved-api'
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('profile', choices=sorted(p.stem for p in directory.glob('*.json')))
parser.add_argument('--prompt', help='覆盖正向提示词；图像编辑/图生视频仍使用图内LoadImage素材')
parser.add_argument('--seed', type=int, help='默认随机种子')
args = parser.parse_args()
graph = json.loads((directory / (args.profile + '.json')).read_text())
if args.prompt:
    targets = [(ident,key) for ident,key in [('104','prompt'),('627','text'),('4','prompt'),('4','text'),('3','positive_prompt')]
               if ident in graph and key in graph[ident]['inputs']]
    if not targets: parser.error('该后处理配置没有文字输入，请修改LoadVideo素材后直接提交API图')
    ident,key = targets[0]
    graph[ident]['inputs'][key] = args.prompt
seed = args.seed if args.seed is not None else secrets.randbits(63)
for node in graph.values():
    for key in ['noise_seed', 'seed']:
        if key in node['inputs']: node['inputs'][key] = seed
    if node['class_type'] in ['SaveImage', 'SaveVideo']:
        node['inputs']['filename_prefix'] = 'Youyun360-User/' + args.profile
stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
runner.RESULTS = ROOT / 'outputs/youyun360-user' / stamp
runner.run_graph(args.profile, graph)
