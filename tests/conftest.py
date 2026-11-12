"""测试收集阶段导入服务也必须使用独立任务库，禁止触碰运行中的任务。"""
import atexit
import os
from pathlib import Path
import tempfile

_session_data = tempfile.TemporaryDirectory(prefix='minimax-pytest-session-')
atexit.register(_session_data.cleanup)
os.environ['MINIMAX_IMAGE_STUDIO_DIR'] = str(Path(_session_data.name)/'images')
os.environ['MINIMAX_JOB_DATABASE_FILE'] = str(Path(_session_data.name)/'jobs.sqlite3')
