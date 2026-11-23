"""测试导入 API 时使用隔离数据库，避免启动迁移/恢复逻辑修改实际任务。"""
import atexit
import os
import tempfile
from pathlib import Path

if not os.environ.get('MINIMAX_JOB_DATABASE_FILE'):
    _database_directory = tempfile.TemporaryDirectory(prefix='minimax-tests-')
    os.environ['MINIMAX_JOB_DATABASE_FILE'] = str(Path(_database_directory.name) / 'jobs.sqlite3')
    atexit.register(_database_directory.cleanup)
