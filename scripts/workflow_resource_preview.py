"""本机隔离工作台启动器；解析真实后端路径，兼容 Windows PowerShell 参数传递。"""
from pathlib import Path
import argparse
import os
import sys

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--port', type=int, default=7866)
args = parser.parse_args()
comfy = (root/'vendor/ComfyUI').resolve()
os.environ.update(MINIMAX_COMFY_DIR=str(comfy), MINIMAX_COMFY_INPUT_DIR=str(comfy/'input'),
                  MINIMAX_COMFY_OUTPUT_DIR=str(comfy.parents[1]/'outputs/comfy'), PYTHONUTF8='1',
                  MINIMAX_SERVICE_ENDPOINTS_FILE=str(root/'outputs/runtime/workflow-resource-preview-endpoints.json'))
os.environ['PATH'] = str(root/'runtime/ffmpeg')+os.pathsep+os.environ.get('PATH', '')
sys.path.insert(0, str(root))
os.chdir(root)
import uvicorn
uvicorn.run('app.server:app', host='127.0.0.1', port=args.port)
