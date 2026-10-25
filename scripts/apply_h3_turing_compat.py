"""修复已发布 H3 快照的 FP32/SM75 优化路径，拒绝未知源码。"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

PATCHES = json.loads(Path(__file__).with_name('h3-turing-compat.json').read_text(encoding='utf-8'))


def validate_compat_source(comfy: Path) -> dict:
    for name, spec in PATCHES.items():
        target = comfy / name.removeprefix('comfy/')
        if not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest() != spec['after_sha256']:
            raise ValueError(f'完整快照缺少 RTX 20 系 FP32 兼容补丁：{name}')
    return {name: spec['after_sha256'] for name, spec in PATCHES.items()}


def apply_compat(comfy: Path) -> dict:
    prepared = {}
    for name, spec in PATCHES.items():
        target = comfy / name.removeprefix('comfy/')
        source = target.read_bytes()
        digest = hashlib.sha256(source).hexdigest()
        if digest == spec['after_sha256']:
            continue
        if digest != spec['before_sha256']:
            raise ValueError(f'核心不是已验证的基线，停止 RTX 20 系补丁：{name}')
        newline = '\r\n' if b'\r\n' in source else '\n'
        text = source.decode('utf-8').replace('\r\n', '\n')
        for edit in spec['edits']:
            if text.count(edit['before']) != edit['count']:
                raise ValueError(f'核心补丁位置不匹配：{name}')
            text = text.replace(edit['before'], edit['after'])
        output = text.replace('\n', newline).encode('utf-8')
        if hashlib.sha256(output).hexdigest() != spec['after_sha256']:
            raise ValueError(f'核心补丁输出校验失败：{name}')
        compile(output, name, 'exec')
        prepared[target] = output
    # 全部输入输出通过后才写入隔离构建源。
    for target, output in prepared.items():
        temporary = target.with_name(target.name + '.turing-installing')
        temporary.write_bytes(output)
        temporary.replace(target)
    return validate_compat_source(comfy)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('comfy_dir', type=Path)
    args = parser.parse_args()
    print(json.dumps(apply_compat(args.comfy_dir.resolve()), indent=2))
