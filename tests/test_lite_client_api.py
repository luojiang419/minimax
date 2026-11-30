"""Lite 的视频辅助处理实际在 Python 服务端运行。"""
import base64
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
import pytest

from app.lite_client_api import install_client_routes


@pytest.fixture
def server(tmp_path):
    video=tmp_path/'source.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=red:s=96x64:r=24:d=1',
                    '-f','lavfi','-i','color=c=blue:s=96x64:r=24:d=1','-filter_complex','[0:v][1:v]concat=n=2:v=1:a=0',
                    '-c:v','libx264','-pix_fmt','yuv420p','-y',str(video)],check=True)
    app=FastAPI();router=APIRouter(prefix='/api/lan')
    runtime=SimpleNamespace(root=tmp_path,session=lambda request:{} if request.headers.get('x-test-session') else None)
    install_client_routes(router,runtime);app.include_router(router)
    with TestClient(app,headers={'x-test-session':'connected'}) as client:
        yield client,video


def test_video_processing_and_original_frame_clock(server):
    client,video=server
    response=client.post('/api/lan/client/shots',files={'file':('source.mp4',video.read_bytes(),'video/mp4')},
                         data={'options':json.dumps({'mode':'fast'})})
    assert response.status_code==200,response.text
    result=response.json()
    assert len(result['frame_times'])==48 and result['clock']['fps']==pytest.approx(24,.001)
    assert len(result['shots'])==2
    assert result['shots'][0]['end']==pytest.approx(1,.05)
    response=client.post('/api/lan/client/transcode',files={'file':('source.mp4',video.read_bytes(),'video/mp4')},
                         data={'options':json.dumps({'start':.25,'end':1.5,'frameRate':24,'maxDimension':0})})
    assert response.status_code==200,response.text
    assert response.content[4:8]==b'ftyp'
    saved=video.with_name('clip.mp4');saved.write_bytes(response.content)
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','json',str(saved)]))
    assert float(probe['format']['duration'])==pytest.approx(1.25,.05)


def test_comparison_export_uses_uploaded_local_results(server):
    client,video=server
    response=client.post('/api/lan/client/comparison',files={'result':('generated.mp4',video.read_bytes(),'video/mp4')},
                         data={'options':json.dumps({'sourceDataUrl':'data:video/mp4;base64,'+base64.b64encode(video.read_bytes()).decode()})})
    assert response.status_code==200,response.text
    assert response.content[4:8]==b'ftyp'


def test_media_routes_require_server_connection(server):
    client,video=server
    client.headers.clear()
    response=client.post('/api/lan/client/shots',files={'file':('source.mp4',video.read_bytes(),'video/mp4')})
    assert response.status_code==401
