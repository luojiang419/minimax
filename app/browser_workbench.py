"""共享创作界面的浏览器接口及受管理入口保护的主机设置。"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import re
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from starlette.background import BackgroundTask

from . import browser_settings, config
from .prompt_optimizer import load_assistant_providers, optimize_preferred_prompt
from .qwen_keys import check_management_request, public_request
from .upscale_settings import load_upscale_settings

DEFAULTS = {
    'generation_engine':'local', 'cloud_clone_reference_type':'source', 'workbench_reference_model':'fl2va',
    'close_behavior':'tray', 'acceleration_mode':'sage_attention', 'sage_attention_enabled':True,
    'default_steps':12, 'preflight_enabled':True, 'free_gpu_cache_after_task':False,
    'f11_fullscreen_enabled':True, 'reduce_motion':False,
    'nsfw_enabled':False, 'nsfw_profile':'aftermidnight', 'download_mode':'manual', 'download_directory':'',
    'vram_reserve_gb':0.0,
}

def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return default



def panel_settings() -> dict:
    from .h3_auto_acceleration import ensure_policy
    ensure_policy(config.ROOT_DIR)
    data = read_json(config.CONTROL_PANEL_SETTINGS_FILE, {})
    if not isinstance(data, dict):
        raise TypeError('控制面板配置必须是对象')
    # 浏览器连接当前 Web 服务；不继承桌面当前选择的外部计算或云端账号。
    return {**DEFAULTS, **{key:data[key] for key in DEFAULTS if key in data},
            'generation_engine':'local', 'download_mode':'manual', 'download_directory':'', 'vram_reserve_gb':0.0}



def install_routes(app, *, root: Path = config.ROOT_DIR, clone_manager=None) -> None:
    router = APIRouter()
    public_edition = read_json(root / 'config/public-release.json', {}).get('edition') == 'video-clone'

    @router.get('/api/workbench/bootstrap')
    def bootstrap(request: Request, response: Response):
        response.headers['Cache-Control'] = 'no-store'
        if public_request(request):
            raise HTTPException(404,'接口不存在')
        try:
            check_management_request(request)
            can_manage = True
        except HTTPException:
            can_manage = False
        if public_edition:
            can_manage = False
        providers = []
        if can_manage:
            providers = browser_settings.public_providers()
        elif load_assistant_providers():
            providers = [{'id':'server-managed','name':'服务端 AI 助手','defaultModel':'服务端已配置',
                          'models':['服务端已配置'],'baseUrl':str(request.base_url).rstrip('/'),
                          'enabled':True,'serverManaged':True}]
        version = read_json(root / 'web/studio/version.json', {'version':'0.4.131'}).get('version','0.4.131')
        upscale = load_upscale_settings(root)
        from .linux_update_api import supported
        return {'liteClientVersion':1,'settings':panel_settings(),'providers':providers,'canManage':can_manage,'version':version,
                'openLogDirectory': can_manage and hasattr(os, 'startfile'),
                'serviceControl':bool(getattr(app.state,'managed_service',None)),
                'serverUpdates':{'supported':supported(root),'version':read_json(root/'linux-version.json',{'version':'0.0.0'})['version']},
                **({'publicRelease':{'enabled':True}} if public_edition else {}),
                'upscale':{'engine':upscale['engine'],'topaz_model':upscale['topaz_model'],'auto_upscale':upscale['auto_upscale']}}

    @router.post('/api/workbench/command/{command}')
    def command_route(command: str, args: dict, request: Request):
        if public_request(request):
            raise HTTPException(404,'接口不存在')
        try:
            if command == 'optimize_server_prompt':
                from .lan_assistant import AssistantBusy, busy_response
                try:
                    return optimize_preferred_prompt(args.get('request',{}))
                except AssistantBusy as busy:
                    return busy_response(busy)
            check_management_request(request)
            if public_edition:
                from .public_settings import is_owner
                if not is_owner(request, root):
                    raise HTTPException(401, '请先使用实例管理码解锁设置')
            if command == 'open_service_log' and hasattr(os, 'startfile'):
                directory = root / 'logs'
                try:
                    directory.mkdir(parents=True, exist_ok=True)
                    os.startfile(directory, 'explore')
                except OSError as error:
                    raise RuntimeError(f'打开日志文件夹失败：{error}') from error
                return True
            result = browser_settings.execute(command, args, root,service_control=getattr(app.state,'managed_service',None))
            return panel_settings() if command in browser_settings.SETTING_COMMANDS else result
        except KeyError as error:
            raise HTTPException(404,'接口不存在') from error
        except (ValueError,TypeError,RuntimeError) as error:
            raise HTTPException(400,str(error)) from error

    @router.post('/api/workbench/workflow-lora')
    def import_workflow_lora(request: Request, family: str = Form(...), file: UploadFile = File(...)):
        check_management_request(request)
        if public_edition:
            from .public_settings import is_owner
            if not is_owner(request, root):
                raise HTTPException(401, '请先使用实例管理码解锁设置')
        from .workflow_center import Center, FAMILIES
        from .external_models import identify
        center = Center(root)
        name = file.filename or ''
        if (family not in FAMILIES or Path(name).suffix.lower() not in {'.safetensors', '.gguf'}
                or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or Path(name).is_reserved()):
            raise HTTPException(400, '请选择有效的 LoRA 权重文件')
        try:
            center.check_family(family)
            folder = center.model_root / 'loras' / 'workbench-imports'
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=folder) as temp:
                staged = Path(temp) / name
                digest = hashlib.sha256()
                with staged.open('wb') as output:
                    while chunk := file.file.read(1024 * 1024):
                        output.write(chunk)
                        digest.update(chunk)
                if not {'lora', 'turbo'}.intersection(identify(staged, FAMILIES[family])):
                    raise ValueError('模型与此工作流的 LoRA 不兼容')
                target = folder / digest.hexdigest() / name
                target.parent.mkdir(exist_ok=True)
                if not target.exists():
                    staged.replace(target)
            return center.command({'action': 'import', 'path': str(target), 'family': family,
                                   'role': 'lora', 'overview': True})
        except (OSError, ValueError, TypeError) as error:
            raise HTTPException(400, str(error)) from error

    @router.get('/api/workflows')
    def workflows(request: Request):
        check_management_request(request)
        from .workflow_center import Center
        return Center(root).choices()

    @router.get('/api/workbench/log',response_class=PlainTextResponse)
    def service_log(request: Request):
        check_management_request(request)
        if public_edition:
            from .public_settings import is_owner
            if not is_owner(request, root):
                raise HTTPException(401, '请先使用实例管理码解锁设置')
        from .service_log import service_log
        return service_log(config.LOG_DIR)

    @router.post('/api/workbench/clone/{task_id}/comparison')
    def comparison(task_id: str, args: dict):
        if clone_manager is None:
            raise HTTPException(503,'克隆服务尚未连接')
        if args.get('variant','original') not in {'original','upscaled'}:
            raise HTTPException(400,'对比版本无效')
        from .clone_compare_export import ComparisonView, export_comparison
        from .clone_depth_runtime import find_tool
        try:
            view = ComparisonView.from_request(args.get('comparisonView'))
            job = clone_manager.get(task_id)
            if job['kind'] != 'generate' or job['status'] != 'done':
                raise ValueError('克隆视频尚未完成')
            source = clone_manager.folder(task_id) / 'clip.mp4'
            if not source.is_file() and job['request'].get('depth_id'):
                source = clone_manager.folder(job['request']['depth_id']) / 'clip.mp4'
            result = job.get('result',{})
            url = (result.get('upscaled_video') if args.get('variant')=='upscaled' else None) or result.get('original_video') or result.get('video','')
            if not isinstance(url,str) or not url.startswith('/outputs/'):
                raise ValueError('克隆视频文件不可用')
            generated = (config.WEB_OUTPUT_DIR / url.removeprefix('/outputs/')).resolve()
            if not generated.is_relative_to(config.WEB_OUTPUT_DIR.resolve()):
                raise ValueError('视频路径无效')
            directory = root / 'outputs/runtime/browser-exports'
            directory.mkdir(parents=True,exist_ok=True)
            descriptor,name = tempfile.mkstemp(suffix='.mp4',dir=directory)
            os.close(descriptor)
            destination = Path(name)
            try:
                export_comparison(source, generated, destination, Path(find_tool(root,'ffmpeg') or 'ffmpeg'),
                                  Path(find_tool(root,'ffprobe') or 'ffprobe'), view=view,
                                  upscaled=bool(result.get('upscaled_video') and url == result['upscaled_video']))
            except Exception:
                destination.unlink(missing_ok=True)
                raise
            return FileResponse(destination,media_type='video/mp4',filename=f'clone-comparison-{task_id}.mp4',
                                background=BackgroundTask(destination.unlink,missing_ok=True))
        except (ValueError,KeyError,OSError,RuntimeError) as error:
            raise HTTPException(400,str(error)) from error

    @router.post('/api/workbench/video/{task_id}/comparison')
    def video_comparison(task_id: str, args: dict):
        import base64
        import binascii
        import re
        from urllib.parse import urlsplit, unquote
        from .clone_compare_export import ComparisonView, export_comparison
        from .clone_depth_runtime import find_tool
        if not re.fullmatch(r'[A-Za-z0-9-]{1,128}', task_id):
            raise HTTPException(400, '视频任务 ID 无效')
        source_data = args.get('sourceDataUrl', '')
        if not isinstance(source_data, str) or not source_data.startswith('data:video/mp4;base64,') or len(source_data) > 67 * 1024 * 1024:
            raise HTTPException(400, '原片格式无效或超过 50MB')
        destination = None
        try:
            view = ComparisonView.from_request(args.get('comparisonView'))
            source_bytes = base64.b64decode(source_data.split(',', 1)[1], validate=True)
            if len(source_bytes) < 12 or source_bytes[4:8] != b'ftyp':
                raise ValueError('原片不是 MP4 视频')
            result_url = args.get('resultVideo', '')
            if not isinstance(result_url, str):
                raise ValueError('成片路径无效')
            # 只读取当前服务的作品目录，不通过导出接口访问任意主机路径或外部 URL。
            parsed = urlsplit(result_url)
            if parsed.scheme or parsed.netloc or not parsed.path.startswith('/outputs/'):
                raise ValueError('成片必须位于当前服务作品目录')
            generated = (config.WEB_OUTPUT_DIR / unquote(parsed.path.removeprefix('/outputs/'))).resolve()
            if not generated.is_relative_to(config.WEB_OUTPUT_DIR.resolve()) or not generated.is_file():
                raise ValueError('成片文件不存在或路径无效')
            directory = root / 'outputs/runtime/browser-exports'
            directory.mkdir(parents=True, exist_ok=True)
            descriptor, name = tempfile.mkstemp(suffix='.mp4', dir=directory)
            os.close(descriptor)
            destination = Path(name)
            with tempfile.TemporaryDirectory(dir=directory) as source_directory:
                source = Path(source_directory) / 'source.mp4'
                source.write_bytes(source_bytes)
                export_comparison(source, generated, destination, Path(find_tool(root,'ffmpeg') or 'ffmpeg'),
                                  Path(find_tool(root,'ffprobe') or 'ffprobe'), view=view,
                                  upscale_only=args.get('upscaleOnly') is True, upscaled=args.get('upscaled') is True,
                                  upscale_scheme=args.get('upscaleScheme'))
            return FileResponse(destination, media_type='video/mp4', filename=f'video-comparison-{task_id}.mp4',
                                background=BackgroundTask(destination.unlink, missing_ok=True))
        except (ValueError, binascii.Error, OSError, RuntimeError) as error:
            if destination:
                destination.unlink(missing_ok=True)
            raise HTTPException(400, str(error)) from error

    app.include_router(router)
    from .linux_update_api import install_routes as install_update_routes
    install_update_routes(app,root)
    if public_edition:
        from .public_settings import install_routes as install_public_settings
        install_public_settings(app, root=root)
