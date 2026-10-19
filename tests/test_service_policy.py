"""服务按需启动与 Web 资源更新约束，不导入正式任务管理器。"""
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.testclient import TestClient

from app.web_assets import WorkbenchAssetCache

ROOT = Path(__file__).resolve().parents[1]


def test_web_code_revalidates_without_changing_media_cache():
    app = FastAPI()
    app.add_middleware(WorkbenchAssetCache)

    @app.get('/{path:path}')
    def asset(path: str):
        return Response(path, headers={'Cache-Control': 'public, max-age=3600'})

    with TestClient(app) as client:
        for path in ('/', '/assets/studio/demo-runtime.js', '/assets/studio/version.json',
                     '/image-studio/index.html', '/clone-center/app.js', '/generation-eta.js'):
            assert 'must-revalidate' in client.get(path).headers['Cache-Control']
        for path in ('/outputs/video.mp4', '/api/image-studio/images/picture/file', '/assets/picture.png'):
            assert client.get(path).headers['Cache-Control'] == 'public, max-age=3600'


def test_native_start_commands_cannot_use_legacy_prestart_setting():
    for project in ('desktop-workbench', 'control-panel'):
        source = (ROOT/project/'src-tauri/src/main.rs').read_text(encoding='utf-8')
        start = source.index('fn start_service_blocking(')
        end = source.index('\n#[tauri::command]', start)
        assert '/api/comfy/start' not in source[start:end]
        assert 'prestart_comfyui: bool' not in source
        assert 'fn set_prestart_comfyui(' not in source
    document = (ROOT/'desktop-workbench/src/index.html').read_text(encoding='utf-8')
    assert 'service-prestart-comfy' not in document
    assert '提前启动 ComfyUI' not in document
