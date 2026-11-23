"""展开已校验的 Swarm 通配词，种子与选项冻结到任务；不读取外部路径。"""
from __future__ import annotations

import hashlib
import json
import random
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOKEN = re.compile(r'<wildcard:([\w-]+)>|__([\w-]+)__')


def expand(prompt, seed=None, root=ROOT):
    if not TOKEN.search(prompt):
        return prompt, []
    folder = Path(root) / 'app/workflow_resources/wildcards'
    manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
    generator = random.Random(seed)
    selections = []

    def replace(match):
        name = (match[1] or match[2]) + '.txt'
        if name not in manifest:
            raise ValueError('通配词资源尚未集成或不可用：' + name)
        raw = (folder / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != manifest[name]:
            raise ValueError('通配词校验失败：' + name)
        values = [line.strip() for line in raw.decode('utf-8-sig').splitlines() if line.strip() and not line.lstrip().startswith('#')]
        if not values:
            raise ValueError('通配词资源为空：' + name)
        value = generator.choice(values)
        selections.append({'resource': name, 'sha256': manifest[name], 'value': value})
        return value

    for _ in range(8):
        prompt = TOKEN.sub(replace, prompt)
        if not TOKEN.search(prompt):
            return prompt, selections
    raise ValueError('通配词递归超过 8 层，请检查循环引用')
