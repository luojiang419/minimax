"""用户已授权停用旧控制面板，复用其现有公网端口。生成任务结束后执行。"""
import json
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

ROOT = Path('/root/minimax-workbench')
with urllib.request.urlopen('http://127.0.0.1:7860/api/jobs') as response:
    jobs = json.load(response)['items']
assert not any(j['status'] in {'queued', 'running'} for j in jobs), '视频任务未结束，暂不切换 Web 服务'
with urllib.request.urlopen('http://127.0.0.1:7860/api/image-studio/jobs') as response:
    jobs = json.load(response)['jobs']
assert not any(j['status'] in {'queued', 'running'} for j in jobs), '图片任务未结束，暂不切换 Web 服务'

boot = Path('/start.d/zealman-panel.sh')
backup = ROOT / 'deployment/backups/zealman-panel.sh'
if boot.exists():
    shutil.move(boot, backup)
shutil.copy2(ROOT / 'deployment/boot-comfy.sh', '/start.d/minimax-comfy.sh')
Path('/start.d/minimax-comfy.sh').chmod(0o755)

import psutil
for process in psutil.process_iter(['name', 'cwd', 'cmdline']):
    if process.info['name'] == 'node' and process.info['cwd'] == '/root/zealman-app' and 'server.js' in process.info['cmdline']:
        process.terminate()
        process.wait(timeout=15)
subprocess.run(['supervisorctl', 'restart', 'minimax-workbench'], check=True)
for _ in range(30):
    try:
        with urllib.request.urlopen('http://127.0.0.1:6008/api/node-info', timeout=2) as response:
            print(response.read().decode())
        break
    except OSError:
        time.sleep(1)
else:
    raise RuntimeError('工作台 6008 端口尚未就绪')
