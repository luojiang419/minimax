"""算力节点的分离Comfy目录必须读取当前应用的模型映射。"""
import json
import os
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize('role',['api','comfy'])
def test_runner_binds_project_root_before_runtime_selection_and_exec(tmp_path,monkeypatch,role):
    root=tmp_path/'node';comfy=tmp_path/'separate-comfy';deployment=root/'deployment'
    deployment.mkdir(parents=True);comfy.mkdir()
    script=deployment/'run_service.py'
    source=Path(__file__).resolve().parents[1]/'deploy/compute-node/runtime/run_service.py'
    script.write_bytes(source.read_bytes())
    (deployment/'node-env.json').write_text(json.dumps({'MINIMAX_COMFY_DIR':str(comfy),'MINIMAX_PROJECT_ROOT':str(tmp_path/'stale-node')}))
    captured={}
    def ensure(env,selected_role):
        captured['selected_root']=env.get('MINIMAX_PROJECT_ROOT')
        captured['role']=selected_role
        return {'ready':True,'python':sys.executable,'cuda':'test'}
    monkeypatch.setitem(sys.modules,'gpu_runtime',SimpleNamespace(ensure_runtime=ensure,gpu_info=lambda env:{'compute_cap':'8.9'},comfy_args=lambda gpu:[]))
    monkeypatch.setattr('app.comfy_client._install_h3_diagnostics',lambda:None)
    monkeypatch.setattr(sys,'argv',[str(script),role]);monkeypatch.setattr(sys,'path',list(sys.path))
    monkeypatch.chdir(tmp_path)
    for name in ['MINIMAX_COMFY_DIR','MINIMAX_PROJECT_ROOT','CUDA_CACHE_PATH','CUDA_CACHE_MAXSIZE','TORCHINDUCTOR_CACHE_DIR','TRITON_CACHE_DIR']:
        monkeypatch.setenv(name,os.environ.get(name,''))
    def execute(python,args):captured.update(exec_root=os.environ['MINIMAX_PROJECT_ROOT'],args=args)
    monkeypatch.setattr(os,'execv',execute)
    runpy.run_path(str(script),run_name='__main__')
    assert captured['selected_root']==captured['exec_root']==str(root)
    assert captured['role']==role
    if role=='api':assert captured['args'][1:]==['-m','app.server']
    else:assert captured['args'][1]==str(comfy/'main.py')
