"""复用已校验的归档，准备不可覆盖的魔塔 ARM64 完整快照。"""
import json
import os
import shutil
from pathlib import Path


def copy_tool(source, destination):
    """魔塔小文本按 Git LF 存储；先规范化再计算发布哈希。二进制保持原样。"""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.suffix.lower() in {'.txt', '.md'}:
        destination.write_bytes(source.read_bytes().replace(b'\r\n', b'\n'))
    else:
        shutil.copy2(source, destination)


def build(root, output, manifest_path, version, repo, source_bundle, media_root):
    from app.arm64_runtime import digest, confined
    from app.arm64_dependencies import validate
    if repo != 'jiangjiang419/minimaxh3':
        raise ValueError('ARM64 发布仓库须与工作台固定通道一致')
    manifest = json.loads((root / 'scripts/h3-arm64-dependencies.json').read_text(encoding='utf-8'))
    manifest.update(feature='h3-arm64', version=version)
    manifest.pop('application_version', None)
    prefix = f'https://modelscope.cn/models/{repo}/resolve/master/h3-deps/{version}/'
    manifest['manifest_url'] = prefix + 'manifest.json'
    output.mkdir(parents=True, exist_ok=True)
    for spec in manifest['resources'] + manifest['wheels'] + [manifest['support']]:
        source = confined(source_bundle, spec['name'])
        if source.stat().st_size != spec['size'] or digest(source) != spec['sha256']:
            raise ValueError('待发布资源与已验证快照不匹配：' + spec['name'])
        spec.setdefault('upstream_url', spec.get('url'))
        spec.pop('url', None)
        spec['urls'] = [prefix + spec['name']]
        destination = confined(output, spec['name'])
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.exists():
            os.link(source, destination)
        elif digest(destination) != spec['sha256']:
            raise ValueError('暂存目录含有不同内容，请使用新目录')
    tools = [(Path('C:/Program Files/7-Zip/7z.exe'), '7z.exe'),
             (Path('C:/Program Files/7-Zip/7z.dll'), '7z.dll'),
             (Path('C:/Program Files/7-Zip/License.txt'), '7zip-License.txt'),
             (media_root / 'runtime/ffmpeg/ffmpeg.exe', 'ffmpeg.exe'),
             (media_root / 'runtime/ffmpeg/ffprobe.exe', 'ffprobe.exe'),
             (root / 'scripts/installer/THIRD_PARTY_NOTICES.md', 'THIRD_PARTY_NOTICES.md')]
    manifest['tools'] = []
    for source, name in tools:
        destination = output / 'tools' / name
        destination.parent.mkdir(exist_ok=True)
        copy_tool(source, destination)
        manifest['tools'].append({'name': 'tools/' + name, 'size': destination.stat().st_size,
                                  'sha256': digest(destination), 'urls': [prefix + 'tools/' + name]})
    validate(manifest)
    data = json.dumps(manifest, ensure_ascii=False, indent=2) + '\n'
    manifest_path.write_text(data, encoding='utf-8')
    (output / 'manifest.json').write_text(data, encoding='utf-8')
    print(f'ARM64 完整快照已准备：{version}，{len(manifest["runtime_files"])}项运行时文件')
