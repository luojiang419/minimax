"""复用真实 LAN 协议和创作页面，生成执行器仅复制样片。"""
from pathlib import Path
import runpy
import sys

import uvicorn
from fastapi.staticfiles import StaticFiles

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
run=uvicorn.run


def serve(app, **options):
    from app import browser_workbench, config
    from app.ai_set import install_ai_set
    from app.ai_set_assistant import StageAssistant
    root=Path(sys.argv[1])
    config.ROOT_DIR=root
    config.CONTROL_PANEL_SETTINGS_FILE=root/'config/control-panel-settings.json'
    config.ASSISTANT_PROVIDERS_FILE=root/'config/assistant-providers.json'
    config.WEB_OUTPUT_DIR=root/'outputs/web'
    config.JOB_DATABASE_FILE=root/'jobs.sqlite3'
    browser_workbench.install_routes(app,root=root)
    async def owner(request):
        session=app.state.lan.session(request)
        return 'lan-'+session['device_id'] if session else 'server-render'
    install_ai_set(app,data_root=root/'data',web_root=ROOT/'desktop-workbench/src',owner=owner,assistant=StageAssistant(root))
    app.mount('/clone-center',StaticFiles(directory=ROOT/'desktop-workbench/src/clone-center',html=True))
    app.mount('/ai-set',StaticFiles(directory=ROOT/'desktop-workbench/src/ai-set',html=True))
    @app.get('/api/preflight')
    def preflight():
        return {'ok':True,'ready':True,'summary':'测试服务器就绪','checks':[]}
    @app.get('/api/works/today')
    def today():
        return {'count':0}
    @app.get('/api/resources')
    def resources():
        return {'gpu':[],'memory':{'used_gb':1,'total_gb':32}}
    @app.get('/api/batch-tasks/{identifier}')
    def batch_archive(identifier:str):
        return {'id':identifier,'folder':'Lite批量验收','status':'completed','archive_files':[],'items':[],'settings':{}}
    app.mount('/',StaticFiles(directory=ROOT/'desktop-workbench/src',html=True))
    return run(app, **options)


uvicorn.run=serve
runpy.run_path(str(ROOT/'tests/lan_fixture_server.py'),run_name='__main__')
