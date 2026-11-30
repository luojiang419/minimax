"""只为服务器安装片场渲染工具，不改动现有 H3 Python 依赖快照。"""
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
target=ROOT/'runtime/lite-render'
subprocess.run([sys.executable,'-m','pip','install','--target',str(target),'-r',str(ROOT/'requirements-lite-server.txt')],check=True)
if os.name!='nt':
    environment={**os.environ,'PYTHONPATH':str(target)}
    subprocess.run([sys.executable,'-m','playwright','install','chromium'],env=environment,check=True)
print('服务器片场渲染环境已安装；现有 H3 Python 依赖未替换。')
