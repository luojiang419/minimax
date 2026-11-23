"""桌面无 Python 默认克隆模板须保持既有本地默认模板语义。"""
import json
import subprocess
from pathlib import Path

import pytest
from app.clone_materials import compile_material_template

ROOT=Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('brief,count',[
    ('将 <Video 1> 改为水彩风格',0),
    ('将 <Video 1> 的主体改为 <Picture 2> 的颜色，保留 <Picture 1> 的背景风格',2),
    ('将 <Video 1> 的人物替换为 <Picture 1> 的人物',1),
    ('将 <Video 1> 的人物的衣服替换为 <Picture 1> 的服装',1),
    ('<Video 1> 不要替换人物；只参考 <Picture 1> 的颜色',1),
    ('用 <Picture 1> 替换 <Video 1> 中的人物，不要只换脸',1),
    ("Replace the person's clothes in <Video 1> with <Picture 1>",1),
])
def test_native_default_template_matches_local(brief,count):
    request={'prompt':brief,'user_prompt':brief,'start':1,'end':8,'output_duration':5}
    manifest=[{'kind':'Video','number':1,'tag':'<Video 1>','name':'source.mp4'}]+[
        {'kind':'Picture','number':i,'tag':f'<Picture {i}>','name':f'{i}.jpg'} for i in range(1,count+1)]
    source=(ROOT/'desktop-workbench/src/clone-center/material-template.js').as_uri()
    script='import {materialTemplate} from '+json.dumps(source)+';let input="";for await (const part of process.stdin)input+=part;const {request,manifest}=JSON.parse(input);process.stdout.write(JSON.stringify(materialTemplate(request,manifest)));'
    result=subprocess.run(['node','--input-type=module','-e',script],input=json.dumps({'request':request,'manifest':manifest}),text=True,encoding='utf-8',capture_output=True,check=True)
    assert json.loads(result.stdout)['prompt']==compile_material_template(request,manifest)['prompt']
