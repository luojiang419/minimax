"""固定跨版本依赖补齐约束；检查构建、独立发布依赖、阻止缺依赖的应用发布。"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
BACKGROUND_FILES = (
    'app/image_background.py', 'app/image_background_runtime.py', 'tools/image_background/worker.py',
    'scripts/qwen21-background-model.json', 'scripts/qwen21-background-dependencies.json',
    'third_party/birefnet/LICENSE', 'requirements-image.txt',
)
DESKTOP_FILES = ('desktop-workbench/src-tauri/src/main.rs', 'desktop-workbench/src-tauri/src/source_restore.rs', 'desktop-workbench/src-tauri/src/service_python.rs',
                 'desktop-workbench/src-tauri/src/service_upgrade.rs')
UPGRADE_FILES = ('scripts/installer/close-workbench.ps1', 'app/service_process.py')
PROMPT_INTENT_FILES = ('app/prompt_intent.py', 'app/prompt_rules/user-intent.json')
NODE_CLIENT_FILES = ('desktop-workbench/src/demo-runtime.js', 'desktop-workbench/src/remote-tasks.js',
                     'desktop-workbench/src/image-download.js', 'web/studio/image-download.js',
                     'desktop-workbench/src/workflow-center.js', 'desktop-workbench/src/image-studio/app.js',
                     'desktop-workbench/src/image-studio/index.html', 'web/image-studio/app.js', 'web/image-studio/index.html',
                     'web/studio/workflow-center.js',
                     'desktop-workbench/src/status-refresh.js', 'desktop-workbench/src-tauri/src/remote_archive.rs',
                     'web/studio/demo-runtime.js', 'web/studio/remote-tasks.js', 'web/studio/status-refresh.js')
VOSR_FILES = ('app/vosr_runtime.py', 'app/vosr_upscale.py', 'app/vosr_worker.py', 'scripts/vosr2-models.json')
H3_MODEL_FILES = ('app/h3_models.py', 'scripts/h3-models.json', 'app/jobs.py', 'app/camera_guide.py')
SHOT_FILES=('scripts/shot-dependencies.json','scripts/shot_dependencies.py')
SHOT_CLIENT_FILES=('desktop-workbench/src/shot-model.js','desktop-workbench/src/shot-model-manifest.js','desktop-workbench/src/shot-model-worker.js')
EXTERNAL_MODEL_FILES = ('app/assistant_settings.py', 'app/external_models.py', 'app/krea_workflow.py',
                        'app/workflow_dependencies.py', 'app/model_download_network.py', 'scripts/workflow-dependencies.json',
                        'app/workflow_center.py', 'app/zimage_workflow.py', 'app/job_store.py', 'scripts/workflow-model-catalog.json',
                        'app/workflow_recipes.py', 'app/workflow_runtime.py', 'app/workflow_templates/krea.json',
                        'app/workflow_templates/zit-i2i.json', 'app/workflow_templates/zib-zit.json',
                        'app/workflow_templates/krea-v5.json', 'app/workflow_templates/zit.json', 'app/workflow_templates/moody-fps.json',
                        'app/workflow_prompt_resources.py', 'app/moody_video.py', 'app/workflow_resources/manifest.json',
                        'app/seedvr_video.py', 'app/favorite_director.py', 'app/workflow_wildcards.py', 'app/moss_workflow.py', 'app/moss_runtime.py', 'app/moss_dependencies.py',
                        'app/workflow_templates/moss.json', 'app/workflow_templates/moss-hd.json', 'scripts/moss-dependencies.json',
                        'comfy_extensions/minimax_external_models/__init__.py')
VOSR_SOURCE_FILES = (
    'third_party/vosr2/__init__.py', 'third_party/vosr2/loader.py', 'third_party/vosr2/inference.py',
    'third_party/vosr2/tiled_vae.py', 'third_party/vosr2/color.py', 'third_party/vosr2/progress.py',
    'third_party/vosr2/models/__init__.py', 'third_party/vosr2/models/dinov2.py',
    'third_party/vosr2/models/lightningdit.py', 'third_party/vosr2/models/qwenimage_vae2d.py',
    'third_party/vosr2/models/pos_embed.py', 'third_party/vosr2/models/rmsnorm.py',
    'third_party/vosr2/models/swiglu_ffn.py', 'third_party/vosr2/LICENSE', 'third_party/vosr2/UPSTREAM.md',
)
ARM64_FILES = ('app/arm64_runtime.py', 'app/arm64_dependencies.py', 'scripts/repair_arm64.py', 'scripts/h3-arm64-dependencies.json',
               'app/service_python_dependencies.py','scripts/bootstrap_service_python.ps1','scripts/service-python.json')
BOOTSTRAP_FILES = (
    'app/openjutsu_center.py', 'app/openjutsu_workflow.py',
    'scripts/openjutsu-models.json', 'scripts/openjutsu-runtime.json',
    'third_party/openjutsu/LICENSE', 'third_party/openjutsu/workflows/simple.api.json',
    "app/h3_vsa.py", "scripts/h3-vsa-models.json",
    "app/h3_dependencies.py", "app/clone_depth_runtime.py", "app/process_lock.py",
    "app/server.py", "app/comfy_client.py", "scripts/h3-dependencies.json",
    "app/process_diagnostics.py",
    "app/service_log.py",
    "app/image_browser_session.py",
    "app/qwen_dependencies.py", "scripts/qwen21-models.json",
    "third_party/qwen-image21/LICENSE", "third_party/qwen-image21/NOTICE",
    "scripts/qwen21-dependencies.json",
    "app/image_prompt_optimizer.py",
    "app/image_studio.py",
    "third_party/qwen-image21/prompt_rewrite/system_prompt_t2i.txt",
    "third_party/qwen-image21/prompt_rewrite/system_prompt_edit.txt",
    "third_party/qwen-image21/prompt_rewrite/LICENSE",
) + BACKGROUND_FILES + VOSR_FILES + VOSR_SOURCE_FILES + EXTERNAL_MODEL_FILES + H3_MODEL_FILES + SHOT_FILES + PROMPT_INTENT_FILES + ARM64_FILES
NODE_REQUIRED = {
    "custom_nodes/ComfyUI-KJNodes/__init__.py",
    "custom_nodes/ComfyUI-KJNodes/nodes/model_optimization_nodes.py",
    "custom_nodes/H3-Optimizations/__init__.py",
    "custom_nodes/H3-Optimizations/h3_optimizations/memory_migration_node.py",
    "custom_nodes/H3-Optimizations/h3_optimizations/aimdo_limiter.py",
    "custom_nodes/minimax_clone_depth_control/__init__.py",
    "custom_nodes/minimax_clone_depth_control/nodes.py",
    "custom_nodes/minimax_clone_depth_control/control.py",
    "custom_nodes/minimax_unbounded_scheduler/__init__.py",
    "custom_nodes/h3_generation_diagnostics/__init__.py",
}
BACKEND_REQUIRED = {"comfy/main.py", "comfy/comfyui_version.py", "comfy/nodes.py",
                    "python/comfy_kitchen/__init__.py", "python/comfy_aimdo/control.py"}
CORE_043_REQUIRED = {
    'comfy/comfy/ldm/models/autoencoder.py',
    'comfy/comfy_api/input/__init__.py',
    'comfy/comfy_api/input/basic_types.py',
    'comfy/comfy_api/input/video_types.py',
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def manifest_path(root: Path) -> Path:
    return root / "scripts/h3-dependencies.json"


def validate_manifest(manifest: dict) -> None:
    if manifest.get("schema") != 1 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", manifest.get("version", "")):
        raise ValueError("H3 依赖清单格式或版本非法")
    if not manifest.get("comfy_version") or not manifest.get("packages"):
        raise ValueError("依赖清单必须包含完整后端兼容要求")
    if 'openjutsu' in manifest.get('features', []):
        if (manifest.get('comfy_version') != '0.43.0'
                or manifest['packages'].get('torch') != '2.11.0+cu130'
                or '--disable-comfy-compiler' not in manifest.get('launch_args', [])):
            raise ValueError('新克隆完整快照缺少已验证核心、CUDA13或VSA流式兼容启动参数')
        needed = {'custom_nodes/comfyui-h3-oneclick-swap/__init__.py',
                  'custom_nodes/ComfyUI-MiniMaxH3-Context-Loop/__init__.py'}
        if not needed <= manifest.get('nodes', {}).get('files', {}).keys():
            raise ValueError('新克隆完整快照缺少SAM跟踪和H3上下文循环节点')
    for key, required, prefix in (("nodes", NODE_REQUIRED, "custom_nodes/"),
                                   ("backend", BACKEND_REQUIRED, "")):
        spec = manifest.get(key, {})
        if not isinstance(spec.get("size"), int) or spec["size"] <= 0 or not re.fullmatch(r"[0-9a-f]{64}", spec.get("sha256", "")):
            raise ValueError(f"{key} 缺少有效的大小或 SHA-256")
        files = spec.get("files", {})
        missing = required - files.keys()
        if key == 'backend' and manifest.get('comfy_version') == '0.43.0':
            missing |= CORE_043_REQUIRED - files.keys()
        if "qwen-image-2.1" in manifest.get("features", []):
            qwen_required = ({"custom_nodes/ComfyUI-GGUF/__init__.py"} if key == "nodes" else {
                "comfy/comfy/ldm/qwen_image21/model.py", "comfy/comfy/ldm/qwen_image21/cache.py",
                "comfy/comfy/text_encoders/qwen_image21.py", "comfy/comfy/ldm/wan/qwen21_vae.py",
                "comfy/comfy/ldm/krea2/model.py", "comfy/comfy/text_encoders/krea2.py",
                "python/gguf/__init__.py",
            })
            missing |= qwen_required - files.keys()
            if not manifest.get("backend_revision") or manifest["packages"].get("gguf") != "0.19.0":
                raise ValueError("Qwen 定向兼容快照缺少核心补丁标记或 GGUF Python 包")
        if "fasth3-vsa" in manifest.get("features", []):
            vsa_required = ({"custom_nodes/minimax_fasth3_vsa/__init__.py", "custom_nodes/minimax_fasth3_vsa/vsa.py", "custom_nodes/minimax_fasth3_vsa/LICENSE"}
                            if key == "nodes" else {"comfy/comfy/ldm/minimax/model.py", "comfy/comfy/model_detection.py"})
            missing |= vsa_required - files.keys()
            kitchen = manifest["packages"].get("comfy-kitchen")
            verified = {('0.33.4', '0.2.39'), ('0.43.0', '0.2.40')}
            if (manifest.get('comfy_version'), kitchen) not in verified:
                raise ValueError("VSA 缺少与ComfyUI匹配的已验证 Kitchen 完整兼容快照")
        if missing:
            raise ValueError(f"{key} 不是完整快照，缺少：{', '.join(sorted(missing))}；禁止依赖中间版本")
        for name, digest in files.items():
            parts = name.replace("\\", "/").split("/")
            if name.startswith("/") or ":" in name or ".." in parts or not name.startswith(prefix) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError(f"依赖文件路径或哈希非法：{name}")
            if key == "backend" and not name.startswith(("comfy/", "python/")):
                raise ValueError(f"后端依赖路径不受支持：{name}")
        urls = spec.get("urls", [])
        if not urls:
            raise ValueError(f"{key} 缺少魔塔下载地址")
        for url in urls:
            parsed = urllib.parse.urlsplit(url)
            if parsed.scheme != "https" or parsed.hostname != "modelscope.cn" or parsed.query or parsed.fragment or not re.fullmatch(
                    r"/models/[^/]+/[^/]+/resolve/master/h3-deps/" + re.escape(manifest["version"]) + r"/[^/]+\.zip", parsed.path):
                raise ValueError("依赖必须使用魔塔固定版本 ZIP 地址，禁止依赖 latest 或中间安装包")


def _has_call(path: Path, function: str, call: str) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    return any(isinstance(node, ast.Call) and ast.unparse(node.func) == call
               for fn in ast.walk(tree) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name == function
               for node in ast.walk(fn))


def validate_image_reference_routing(root: Path) -> None:
    """发布源必须保留已验收的自动文图路由，禁止旧基线覆盖参考图能力。"""
    recipes = root / 'app/workflow_recipes.py'
    tree = ast.parse(recipes.read_text(encoding='utf-8-sig'))
    definitions = next((ast.literal_eval(node.value) for node in tree.body
                        if isinstance(node, ast.Assign)
                        and any(isinstance(target, ast.Name) and target.id == 'RECIPES' for target in node.targets)), {})
    for name, maximum in (('krea', 3), ('zit-i2i', 1), ('zib-zit', 1)):
        spec = definitions.get(name, {})
        if spec.get('min_references') != 0 or spec.get('max_references', 0) < maximum:
            raise ValueError(f'图片参考图回归：{name} 必须保留文本/参考图自动路由与 {maximum} 张参考能力')
    for path, function, call in (
        (recipes, 'build', 'apply_krea_references'),
        (recipes, 'build', 'apply_zib_zit_reference'),
        (root / 'app/workflow_center.py', 'workflows', 'specification'),
    ):
        if not _has_call(path, function, call):
            raise ValueError(f'图片参考图回归：{path.name} 遗漏 {call}，禁止发布旧实现')
    studio = ast.parse((root / 'app/image_studio.py').read_text(encoding='utf-8-sig'))
    create_calls = [node for fn in ast.walk(studio) if isinstance(fn, ast.FunctionDef) and fn.name == 'create'
                    for node in ast.walk(fn) if isinstance(node, ast.Call)]
    direct = any(isinstance(node.func, ast.Attribute) and node.func.attr == 'resolve'
                 and any(keyword.arg == 'mode' for keyword in node.keywords) for node in create_calls)
    delegated = any(isinstance(node.func, ast.Name) and node.func.id == 'resolve_workflow'
                    and len(node.args) == 3 and ast.unparse(node.args[2]) in {'len(references)', 'len(values)'}
                    for node in create_calls)
    helper = root / 'app/image_model_api.py'
    if delegated and helper.is_file():
        helper_tree = ast.parse(helper.read_text(encoding='utf-8-sig'))
        resolver = next((node for node in helper_tree.body if isinstance(node, ast.FunctionDef)
                         and node.name == 'resolve_workflow'), None)
        delegated = bool(resolver and any(isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == 'mode' for target in node.targets)
            and ast.unparse(node.value) == "'references' if reference_count else 'text'" for node in ast.walk(resolver))
            and any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'resolve'
                    and any(keyword.arg == 'mode' and isinstance(keyword.value, ast.Name) and keyword.value.id == 'mode'
                            for keyword in node.keywords) for node in ast.walk(resolver)))
    else:
        delegated = False
    if not (direct or delegated):
        raise ValueError('图片参考图回归：提交前必须按参考图模式解析工作流组件')


def validate_source(root: Path, stage: Path | None = None) -> dict:
    from app.arm64_dependencies import load as load_arm64
    arm64 = load_arm64(root)
    from app.service_python_dependencies import load as load_service_python
    service_python=load_service_python(root)
    for name in BOOTSTRAP_FILES:
        if not (root/name).is_file():
            raise ValueError('缺少跨版本自动补齐文件：' + name)
    from scripts.installer.release_features import validate_features, payload_snapshot
    features = validate_features(root)
    validate_image_reference_routing(root)
    manifest = json.loads(manifest_path(root).read_text(encoding="utf-8"))
    validate_manifest(manifest)
    if 'fasth3-vsa' not in manifest.get('features', []):
        raise ValueError('当前工作台必须持续包含 FastH3 VSA 完整依赖，禁止回退为旧清单')
    from scripts.apply_h3_turing_compat import PATCHES
    for name in ('scripts/h3-dependencies.json', 'scripts/qwen21-dependencies.json'):
        snapshot = json.loads((root / name).read_text(encoding='utf-8'))
        if ('h3-turing-fp32-fallback' not in snapshot.get('features', [])
                or any(snapshot['backend' if path.startswith('comfy/') else 'nodes']['files'].get(path) != spec['after_sha256']
                       for path, spec in PATCHES.items())):
            raise ValueError('H3/Qwen 完整依赖清单缺少已验证的 RTX 20 系 FP32 兼容快照')
    feature = root / "scripts/qwen21-dependencies.json"
    if feature.is_file():
        image_manifest = json.loads(feature.read_text(encoding="utf-8"))
        validate_manifest(image_manifest)
        if 'fasth3-vsa' not in image_manifest.get('features', []):
            raise ValueError('图片兼容快照必须保留 FastH3 VSA，禁止覆盖为旧内核')
        if image_manifest["comfy_version"] != manifest["comfy_version"]:
            raise ValueError("图片兼容包必须基于现有 H3 核心，禁止静默替换到另一上游版本")
    background_manifests(root)
    sys.path.insert(0, str(root))
    from app.vosr_runtime import load_manifest as load_vosr_manifest
    load_vosr_manifest(root)
    desktop = (root / DESKTOP_FILES[0]).read_text(encoding='utf-8')
    if not all(token in desktop for token in ('mod service_upgrade;', 'service_upgrade::pending(', 'service_upgrade::recover(')):
        raise ValueError('桌面启动遗漏跨版本旧后台自动恢复')
    if not all(call in desktop for call in ('SourceSnapshot::capture(&root)', 'snapshot.installer_script(', 'snapshot.verify_and_cleanup(&root)')):
        raise ValueError('桌面辅助运行时安装未保留当前程序源码恢复保护')
    sources = {}
    for name in BOOTSTRAP_FILES:
        path = root / name
        if not path.is_file():
            raise ValueError(f"缺少跨版本自动补齐文件：{name}")
        sources[name] = sha256(path)
        if stage and (not (stage / name).is_file() or sha256(stage / name) != sources[name]):
            raise ValueError(f"暂存目录的自动补齐文件缺失或过期：{name}；请重新暂存当前版本")
    from app.h3_models import load_manifest as load_h3_models
    load_h3_models(root)
    from app.workflow_dependencies import load_manifest as load_workflow_dependencies
    workflow_dependencies = load_workflow_dependencies(root)
    if workflow_dependencies['base_dependency_version'] != manifest['version']:
        raise ValueError('扩展工作流与核心依赖版本不兼容')
    from app.moss_dependencies import load as load_moss_dependencies
    if load_moss_dependencies(root).get('base_dependency_version') != manifest['version']:
        raise ValueError('MOSS与核心依赖版本不兼容')
    from scripts.shot_dependencies import load_manifest as load_shot_manifest,client_manifest
    shot=load_shot_manifest(root)
    for name in SHOT_CLIENT_FILES:
        if not (root/name).is_file():raise ValueError('缺少镜头自动补齐客户端：'+name)
    if (root/SHOT_CLIENT_FILES[1]).read_bytes()!=client_manifest(shot):
        raise ValueError('镜头客户端清单与完整依赖清单不一致，请重新同步')
    if "from './shot-model-manifest.js'" not in (root/SHOT_CLIENT_FILES[0]).read_text(encoding='utf-8'):
        raise ValueError('镜头客户端没有使用完整魔塔依赖清单')
    for folder in ('desktop-workbench/src/clone-center/vendor','web/clone-center/vendor'):
        if (root/folder).exists() and any(path.suffix.lower() in {'.onnx','.wasm'} for path in (root/folder).rglob('*') if path.is_file()):
            raise ValueError('轻量升级资源不得夹带镜头模型或 WASM 大文件，请使用魔塔自动补齐')
    if not _has_call(root / "app/server.py", "main", "jobs._comfy.request_dependency_prepare"):
        raise ValueError("Web 启动入口未保留自动补齐检查")
    if not _has_call(root / "app/comfy_client.py", "ensure_running", "self._prepare_dependencies"):
        raise ValueError("生成后端启动前未保留依赖检查")
    if not _has_call(root / 'app/comfy_client.py', 'run_prompt', 'self.prepare_h3_models'):
        raise ValueError('H3 任务执行前未保留基础模型检查')
    installer = (root / "scripts/installer/workbench-upgrade.iss").read_text(encoding="utf-8")
    bootstrap = (root / "scripts/installer/h3-bootstrap-files.iss").read_text(encoding="utf-8")
    if '#include "h3-bootstrap-files.iss"' not in installer:
        raise ValueError("升级安装器没有包含固定引导文件清单")
    if not all(token in installer for token in (
            "ExtractTemporaryFile('close-workbench.ps1')", "ExtractTemporaryFile('service_process.py')",
            '-InstallRoot "', '-ServiceInspector "', 'else if ExitCode <> 0 then')):
        raise ValueError('升级安装器遗漏目标目录后台退出检查，禁止覆盖运行中的旧代码')
    for name in UPGRADE_FILES:
        if not (root / name).is_file():
            raise ValueError(f'缺少跨版本后台退出工具：{name}')
    if '--stop-for-upgrade' not in (root / UPGRADE_FILES[0]).read_text(encoding='utf-8-sig'):
        raise ValueError('升级关闭程序未检查旧后台退出')
    if not any('{#ProjectRoot}\\web\\*' in line and 'recursesubdirs' in line for line in installer.splitlines()):
        raise ValueError('升级包必须递归携带Web工作台与节点进度模块')
    if '{#ProjectRoot}\\third_party\\qwen-image21\\*' not in bootstrap or 'recursesubdirs' not in next(
            (line for line in bootstrap.splitlines() if '{#ProjectRoot}\\third_party\\qwen-image21\\*' in line), ''):
        raise ValueError("升级包必须递归携带Qwen官方图片提示词模板")
    if ('{#ProjectRoot}\\third_party\\vosr2\\*' not in bootstrap
            or 'recursesubdirs' not in next((line for line in bootstrap.splitlines() if '\\vosr2\\*' in line), '')
            or '"third_party/vosr2"' not in (root / DESKTOP_FILES[1]).read_text(encoding='utf-8')):
        raise ValueError('升级包及旧辅助运行时源码恢复必须保留完整 VOSR2 推理源码')
    for directory in ('models\\image-background', 'generated-images'):
        if f'Name: "{{app}}\\{directory}"; Permissions: users-modify' not in installer:
            raise ValueError(f'升级安装器遗漏图片资源目录写入权限：{directory}')
    for name in BOOTSTRAP_FILES[:3] + ("scripts/h3-dependencies.json", "app/qwen_dependencies.py", "scripts/qwen21-models.json", "scripts/qwen21-dependencies.json") + BACKGROUND_FILES + VOSR_FILES + EXTERNAL_MODEL_FILES + H3_MODEL_FILES[:2] + SHOT_FILES + PROMPT_INTENT_FILES + ARM64_FILES:
        if '{#ProjectRoot}\\' + name.replace("/", "\\") not in bootstrap:
            raise ValueError(f"升级包遗漏自动补齐文件：{name}")
    for source in re.findall(r'^Source:\s*"([^\"]+)"', installer + "\n" + bootstrap, re.MULTILINE):
        normalized = source.replace("\\", "/").lower()
        if any(part in normalized for part in ("/vendor/comfyui", "/.venv/", "/runtime/python")) or normalized.endswith((".zip", ".whl", ".safetensors", ".bin")):
            raise ValueError(f"轻量升级包不得包含大型依赖或模型：{source}")
    from app.workflow_prompt_resources import catalog, resource_content
    resource_root = root / 'app/workflow_resources'
    if not resource_root.is_dir():
        raise ValueError('升级包遗漏工作流配套技巧与原图资源')
    for ident in catalog(root):
        resource_content(ident, root)
    sources.update({str(path.relative_to(root)).replace('\\', '/'): sha256(path)
                    for path in resource_root.rglob('*') if path.is_file()})
    from app.minimax_image_dependencies import load as load_minimax_image
    load_minimax_image(root)
    if any(name.startswith("comfy_extensions/minimax_image_compat/") for name in payload_snapshot(root)):
        raise ValueError("升级包不得夹带MiniMax图片后端依赖，必须从魔搭按需补齐")
    return {"schema": 1, "app_version": json.loads((root / "desktop-workbench/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))["version"],
            'arm64_dependency_version': arm64['version'], 'arm64_manifest_sha256': sha256(root/'scripts/h3-arm64-dependencies.json'),
            'service_python_version':service_python['version'],'service_python_manifest_sha256':sha256(root/'scripts/service-python.json'),
            "dependency_version": manifest["version"], "manifest_sha256": sha256(manifest_path(root)),
            'installer_sources_sha256': {name: sha256(root / 'scripts/installer' / name)
                                         for name in ('workbench-upgrade.iss', 'h3-bootstrap-files.iss')},
            'upgrade_sources_sha256': {name: sha256(root / name) for name in UPGRADE_FILES},
            'desktop_sources_sha256': {name: sha256(root / name) for name in DESKTOP_FILES},
            'node_client_sources_sha256': {name: sha256(root / name) for name in NODE_CLIENT_FILES},
            'shot_dependency_version':shot['version'],'shot_client_sources_sha256':{name:sha256(root/name) for name in SHOT_CLIENT_FILES},
            "bootstrap_sha256": sources, "complete_snapshot": True,
            "release_features": features, "application_payload_sha256": payload_snapshot(root)}


def check_receipt(root: Path, receipt: Path, installer: Path) -> dict:
    built = json.loads(receipt.read_text(encoding="utf-8"))
    if built.get('manifest_sha256') != sha256(manifest_path(root)):
        raise ValueError('构建后依赖清单已变化，请重新构建')
    current = validate_source(root)
    for name, value in current.items():
        if built.get(name) != value:
            raise ValueError(f"构建后 {name} 已变化，请重新构建，禁止发布与安装包不同的依赖清单")
    if built.get("installer") != {"name": installer.name, "size": installer.stat().st_size, "sha256": sha256(installer)}:
        raise ValueError("安装包与自动补齐构建凭据不匹配")
    return built


def public_manifest_url(manifest: dict) -> str:
    if manifest.get('feature') == 'h3-arm64':
        return manifest['manifest_url']
    asset = manifest['archive'] if manifest.get('feature') in {'qwen-background', 'launcher', 'workflow', 'minimax-image','service-python'} else manifest['nodes']
    return asset['urls'][0].rsplit('/', 1)[0] + '/manifest.json'


def background_manifests(root: Path) -> tuple[dict, dict]:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from app.image_background_runtime import (
        load_dependency_manifest,
        load_model_manifest,
    )
    return load_dependency_manifest(root), load_model_manifest(root)


def archive_items(manifest: dict):
    if manifest.get('feature') == 'h3-arm64':
        from app.arm64_dependencies import assets
        return assets(manifest)
    keys = ('archive',) if manifest.get('feature') in {'qwen-background', 'launcher', 'workflow', 'minimax-image','service-python'} else ('nodes', 'backend')
    return [(key, manifest[key]) for key in keys]


def verify_background(root: Path) -> dict:
    dependencies, model = background_manifests(root)
    result = verify_remote(dependencies)
    # 模型约 424 MiB：完整回下载并校验，不能只凭目录存在或 Range 成功放行。
    for name, spec in model['files'].items():
        print(f'正在公开下载并校验透明背景模型：{name}', flush=True)
        verify_remote_asset(spec)
    result['model_version'] = model['version']
    result['model_files_verified'] = len(model['files'])
    return result


def verify_vosr(root: Path) -> dict:
    from app.vosr_runtime import load_manifest
    manifest = load_manifest(root)
    for name, spec in manifest['models'].items():
        print(f'正在公开下载并校验 VOSR 2.0 模型：{name}', flush=True)
        verify_remote_asset(spec)
    return {'version': manifest['version'], 'model_files_verified': len(manifest['models'])}


def _request(url: str):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "MiniMax-H3-dependency-release/1.0", "Cache-Control": "no-cache"}), timeout=60)


def _remote_manifest(manifest: dict) -> dict | None:
    try:
        with _request(public_manifest_url(manifest)) as response:
            data = response.read(64 * 1024 * 1024 + 1)
            if len(data) > 64 * 1024 * 1024:
                raise ValueError('完整依赖清单超过允许大小')
            return json.loads(data)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def verify_remote_asset(spec: dict, allow_missing: bool = False) -> bool:
    digest, size = hashlib.sha256(), 0
    try:
        with _request(spec["urls"][0]) as response:
            while block := response.read(4 * 1024 * 1024):
                size += len(block)
                if size > spec["size"]:
                    raise ValueError("魔塔依赖包超过清单大小")
                digest.update(block)
    except urllib.error.HTTPError as exc:
        if allow_missing and exc.code == 404:
            return False
        raise
    if size != spec["size"] or digest.hexdigest() != spec["sha256"]:
        name = spec.get('name') or urllib.parse.urlsplit(spec['urls'][0]).path.rsplit('/', 1)[-1]
        raise ValueError(f"魔塔依赖包的大小或 SHA-256 不符：{name}；实收{size}/预期{spec['size']}；"
                         f"SHA256实收{digest.hexdigest()}/预期{spec['sha256']}；已有版本不得覆盖，请使用新依赖版本")
    return True


def verify_remote(manifest: dict) -> dict:
    if _remote_manifest(manifest) != manifest:
        raise ValueError("魔塔依赖清单尚未发布或与本次构建不一致，禁止发布应用更新")
    for key, spec in archive_items(manifest):
        print(f"正在公开下载并校验 {key} 依赖包", flush=True)
        verify_remote_asset(spec)
    if manifest.get('feature') == 'h3-arm64':
        return {'dependency_version': manifest['version'], 'public_manifest_matches': True,
                'assets_verified': len(archive_items(manifest))}
    if manifest.get('feature') in {'qwen-background', 'launcher', 'workflow', 'minimax-image','service-python'}:
        return {'dependency_version': manifest['version'], 'public_manifest_matches': True, 'archive_verified': True}
    return {"dependency_version": manifest["version"], "public_manifest_matches": True,
            "nodes_verified": True, "backend_verified": True}


def publish_dependencies(root: Path, directory: Path, repo: str, manifest_file: Path | None = None) -> dict:
    manifest_file = manifest_file or manifest_path(root)
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    if manifest.get('feature') == 'service-python':
        from app.service_python_dependencies import validate as validate_service_python
        validate_service_python(manifest)
    elif manifest.get('feature') == 'h3-arm64':
        from app.arm64_dependencies import validate as validate_arm64
        validate_arm64(manifest)
    elif manifest.get('feature') == 'minimax-image':
        from app.minimax_image_dependencies import load
        load(root)
    elif manifest.get('feature') == 'workflow':
        from app.workflow_dependencies import validate_manifest as validate_workflow
        validate_workflow(manifest)
    elif manifest.get('feature') == 'launcher':
        validate_launcher_manifest(manifest)
    elif manifest.get('feature') == 'qwen-background':
        background_manifests(root)
    else:
        validate_manifest(manifest)
    base = f"https://modelscope.cn/models/{repo}/resolve/master/"
    if any(not spec['urls'][0].startswith(base) for _, spec in archive_items(manifest)):
        raise ValueError("上传仓库与依赖清单地址不一致")
    remote = _remote_manifest(manifest)
    if remote is not None and remote != manifest:
        raise ValueError("魔塔已存在不同内容的同版本依赖清单，禁止覆盖，请使用新的依赖版本")
    if remote is not None:
        print("复用已发布的依赖版本，不重复上传", flush=True)
        return verify_remote(manifest)
    local_assets = []
    for key, spec in archive_items(manifest):
        filename = urllib.parse.urlsplit(spec["urls"][0]).path.rsplit("/", 1)[1]
        asset = directory / (spec['name'] if manifest.get('feature') == 'h3-arm64' else filename)
        if not asset.is_file() or asset.stat().st_size != spec["size"] or sha256(asset) != spec["sha256"]:
            raise ValueError(f"待上传依赖缺失或校验不符：{asset}")
        local_assets.append((spec, asset))
    # 先校验全部本地文件，再恢复可能中断的版本上传；绝不覆盖不同内容。
    for spec, asset in local_assets:
        if not verify_remote_asset(spec, allow_missing=True):
            path = spec["urls"][0][len(base):]
            subprocess.run(["modelscope", "upload", repo, str(asset), path, "--repo-type", "model", "--commit-message",
                            f"release: publish H3 dependencies {manifest['version']}", "--endpoint", "https://modelscope.cn"], check=True)
    path = public_manifest_url(manifest)[len(base):]
    subprocess.run(["modelscope", "upload", repo, str(manifest_file), path, "--repo-type", "model", "--commit-message",
                    f"release: record H3 dependencies {manifest['version']}", "--endpoint", "https://modelscope.cn"], check=True)
    return verify_remote(manifest)


def validate_launcher_manifest(manifest: dict) -> None:
    if (manifest.get('schema') != 1 or manifest.get('feature') != 'launcher' or manifest.get('python') != '3.12'
            or manifest.get('platform') != 'win_amd64' or manifest.get('base_packages') != ['torch', 'torchvision']
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', manifest.get('version', ''))):
        raise ValueError('完整安装依赖清单无效')
    spec = manifest['archive']
    if not isinstance(spec.get('size'), int) or spec['size'] <= 0 or not re.fullmatch(r'[0-9a-f]{64}', spec.get('sha256', '')):
        raise ValueError('完整安装依赖缺少哈希／大小')
    if not {'hydra-core', 'iopath', 'spandrel', 'easydict', 'omegaconf'} <= manifest.get('packages', {}).keys():
        raise ValueError('完整安装依赖闭包不完整')
    files = spec.get('files', {})
    if not {'python/sam2/__init__.py', 'python/sam2/build_sam.py', 'python/spandrel/__init__.py', 'python/hydra/__init__.py'} <= files.keys():
        raise ValueError('完整安装依赖缺少必要文件')
    for name, digest in files.items():
        if not name.startswith('python/') or ':' in name or '\\' in name or '..' in name.split('/') or name.startswith(('python/torch/', 'python/torchvision/')) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError('完整安装依赖文件路径或哈希非法')
    for url in spec.get('urls', []):
        if not url.startswith('https://modelscope.cn/models/') or f'/resolve/master/h3-deps/{manifest["version"]}/' not in url:
            raise ValueError('完整安装依赖必须使用固定魔塔版本目录')
    if not spec.get('urls'):
        raise ValueError('完整安装依赖缺少下载地址')


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--stage", type=Path)
    parser.add_argument("--installer", type=Path)
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify-remote", action="store_true")
    parser.add_argument("--publish-dependencies", action="store_true")
    parser.add_argument("--bundle-dir", type=Path)
    parser.add_argument("--repo", default="jiangjiang419/minimaxh3")
    parser.add_argument("--feature", choices=["qwen", "qwen-background", "launcher", "workflow", "minimax-image", "arm64", "service-python"], help="单独发布/核验完整兼容快照")
    args = parser.parse_args()
    root = args.root.resolve()
    result = check_receipt(root, args.receipt, args.installer) if args.receipt else validate_source(root, args.stage)
    if args.installer and not args.receipt:
        result["installer"] = {"name": args.installer.name, "size": args.installer.stat().st_size, "sha256": sha256(args.installer)}
    selected_manifest = (root / ('scripts/minimax-image-dependencies.json' if args.feature == 'minimax-image' else 'scripts/workflow-dependencies.json' if args.feature == 'workflow' else 'scripts/launcher-dependencies.json' if args.feature == 'launcher' else 'scripts/qwen21-background-dependencies.json' if args.feature == 'qwen-background'
                                else 'scripts/qwen21-dependencies.json')) if args.feature else manifest_path(root)
    manifest = json.loads(selected_manifest.read_text(encoding="utf-8"))
    if args.feature == 'arm64':
        selected_manifest = root / 'scripts/h3-arm64-dependencies.json'
    if args.feature == 'service-python':
        selected_manifest = root / 'scripts/service-python.json'
    if args.publish_dependencies:
        directory = args.bundle_dir or root / "release/h3-deps" / manifest["version"]
        result["remote"] = publish_dependencies(root, directory, args.repo, selected_manifest)
    elif args.verify_remote:
        result['remote'] = verify_background(root) if args.feature == 'qwen-background' else verify_remote(manifest)
        if not args.feature:
            from scripts.shot_dependencies import load_manifest as load_shot_manifest,verify_remote as verify_shot_remote
            result['shot_remote']=verify_shot_remote(load_shot_manifest(root))
            result["image_remote"] = verify_remote(json.loads((root / "scripts/qwen21-dependencies.json").read_text(encoding="utf-8")))
            result['background_remote'] = verify_background(root)
            result['vosr2_remote'] = verify_vosr(root)
            from app.moss_dependencies import verify_remote as verify_moss_remote
            result['moss_remote'] = verify_moss_remote(root)
            subprocess.run([sys.executable, str(root / "scripts/publish_qwen21_models.py"),
                            "--output", str(root / ".tmp/qwen21-models-verified.json")], check=True)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"H3 跨版本依赖约束检查通过：应用 {result['app_version']}，本次检查完整依赖 {manifest['version']}")


if __name__ == "__main__":
    main()
