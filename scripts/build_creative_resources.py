"""构建局部编辑模型和片场/编辑器完整恢复包，不包含用户工程和素材。"""
import json
from pathlib import Path

from scripts.build_h3_dependencies import make_archive


def build(root: Path, output: Path, manifest: Path, version: str, repo: str, sam: Path, reuse: Path | None = None):
    import hashlib
    from app.creative_resources import load_manifest, REPO
    if repo != REPO:
        raise ValueError('创作资源只能发布到已配置仓库')
    output.mkdir(parents=True, exist_ok=True)
    model = {name: sam / name for name in ('config.json', 'model.safetensors', 'preprocessor_config.json')}
    model.update({name: root / 'third_party/sam' / name for name in ('LICENSE', 'NOTICE')})
    if not all(path.is_file() for path in model.values()):
        raise ValueError('缺少固定版本 SAM 权重或许可证')
    expected = {'config.json': '5ebd0d8643b486f3a716bf17c2a15531eb818b2b96ff0c6c5dcc88fa015161af',
                'model.safetensors': '892c410e496344e527255ccdcb2cb7244a609acb5389c7c4fdba1288f861c579',
                'preprocessor_config.json': '225545a743c654e3c495ec6f545a0eaba57c8ba3fbbd8483b3cb1c0fc58db517'}
    for name, digest in expected.items():
        with model[name].open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
                raise ValueError('SAM 源模型与官方固定版本不一致：' + name)
    web = {}
    for folder in ('ai-set', 'image-studio/atlas'):
        for path in sorted((root / 'web' / folder).rglob('*')):
            if path.is_file() and '__pycache__' not in path.parts:
                web[path.relative_to(root / 'web').as_posix()] = path
    if reuse:
        previous = json.loads(reuse.read_text(encoding='utf-8'))
        sam_spec = previous['resources']['sam']
        if sam_spec['files'] != {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in model.items()}:
            raise ValueError('待复用 SAM 版本与当前内容不同')
        sam_spec = {**sam_spec, 'version': sam_spec.get('version', previous['version'])}
    else:
        sam_spec = {**make_archive(output, 'atlas-sam-vit-base.zip', model, version, repo),
                    'source': {'repo': 'facebook/sam-vit-base', 'revision': '70c1a07f894ebb5b307fd9eaaee97b9dfc16068f'},
                    'license': 'Apache-2.0'}
    import tempfile
    with tempfile.TemporaryDirectory(prefix='creative-web-') as folder:
        canonical = {}
        for name, path in web.items():
            target = Path(folder) / name
            target.parent.mkdir(parents=True, exist_ok=True)
            content = path.read_bytes()
            target.write_bytes(content if path.suffix == '.wasm' else content.replace(b'\r\n', b'\n'))
            canonical[name] = target
        web_spec = make_archive(output, 'creative-tools-web.zip', canonical, version, repo)
    web_spec['normalize_text_newlines'] = True
    data = {'schema': 1, 'feature': 'creative-tools', 'version': version,
            'resources': {
                'sam': sam_spec, 'web': web_spec},
            'shared': {
                'sam_python': 'scripts/qwen21-background-dependencies.json',
                'base_runtime': 'scripts/h3-dependencies.json',
                'minimax_image': ['scripts/minimax-image-dependencies.json', 'scripts/minimax-image-models.json'],
                'qwen_image': ['scripts/qwen21-dependencies.json', 'scripts/qwen21-models.json'],
                'assistant': ['app/local_assistant_models.py', 'app/local_assistant_variants.py', 'app/assistant_gpu_runtime.py']},
            'ai_set': {'builtin_models': 'procedural-threejs',
                       'personal_glb': 'user-owned-not-published', 'quickjs': '0.31.0'}}
    manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    load_manifest(root)
    (output / 'manifest.json').write_bytes(manifest.read_bytes())
