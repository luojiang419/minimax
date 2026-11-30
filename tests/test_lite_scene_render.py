"""服务器无头浏览器实际渲染白模，Lite 不执行逐帧编码。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

import httpx

from app.lan_config import LanConfig
from tests.test_lan_collaboration import free_port, wait_for

ROOT=Path(__file__).resolve().parents[1]


def test_server_scene_image_and_video(tmp_path):
    video=tmp_path/'fixture.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=s=64x64:r=24:d=1',
                    '-c:v','libx264','-pix_fmt','yuv420p','-y',str(video)],check=True)
    root=tmp_path/'server';LanConfig(root).save({'server_enabled':True,'access_code':'0007'})
    port=free_port();base=f'http://127.0.0.1:{port}'
    log=(tmp_path/'server.log').open('w',encoding='utf-8')
    process=subprocess.Popen([sys.executable,str(ROOT/'tests/lite_full_fixture_server.py'),str(root),str(port)],
                             env={**os.environ,'MINIMAX_LAN_TEST_VIDEO':str(video),'MINIMAX_LAN_PORT':'0'},stdout=log,stderr=log)
    try:
        wait_for(lambda:httpx.get(base+'/api/lan/info').status_code==200)
        session=httpx.post(base+'/api/lan/session',json={'device_id':str(uuid.uuid4()),'device_name':'渲染客户机',
                           'user_name':'渲染用户','access_code':'0007'}).json()
        project=json.loads(subprocess.check_output(['node','--input-type=module','-e',
            "import {freshProject} from './desktop-workbench/ai-set/core.mjs';const p=freshProject();p.duration=.2;console.log(JSON.stringify(p));"],cwd=ROOT))
        options={'projects':[project],'width':128,'height':128}
        headers={'x-minimax-lan-session':session['token']}
        image=httpx.post(base+'/api/lan/client/scene-render',headers=headers,json={**options,'frame':0},timeout=120)
        assert image.status_code==200,image.text[:2000]
        assert image.content.startswith(b'\x89PNG')
        encoded=httpx.post(base+'/api/lan/client/scene-render',headers=headers,json=options,timeout=120)
        assert encoded.status_code==200,encoded.text[:2000]
        assert encoded.content[4:8]==b'ftyp'
        program=httpx.post(base+'/api/lan/client/scene-program',headers=headers,json={'project':project,'code':'const x=1;','selectionIds':[]},timeout=120)
        assert program.status_code==200,program.text[:2000]
        assert program.json()['execution']['runtime']=='QuickJS'
    finally:
        process.terminate();process.wait(timeout=15);log.close()
