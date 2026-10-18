"""为已有Linux节点安装独立更新进程；只加载该Supervisor服务。"""
from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
from pathlib import Path


def install(root: Path):
    root=root.resolve();deployment=root/'deployment';config=deployment/'supervisord.ini'
    if os.name=='nt' or not config.is_file():raise RuntimeError('需要已安装Supervisor的Linux算力节点')
    python=root/'venv/bin/python'
    if not python.is_file():raise RuntimeError('节点Python入口缺失')
    (root/'logs').mkdir(exist_ok=True)
    (deployment/'server-updater.conf').write_text(f'''[program:linux-updater]
command={shlex.quote(str(python))} -u {shlex.quote(str(deployment/'linux_updater.py'))}
directory={root}
autostart=true
autorestart=true
stopasgroup=true
killasgroup=true
stopwaitsecs=30
stdout_logfile={root}/logs/linux-updater.log
stdout_logfile_maxbytes=2MB
stdout_logfile_backups=2
redirect_stderr=true
priority=50
''')
    content=config.read_text()
    if '[include]' not in content:content+='\n[include]\nfiles=server-updater.conf\n'
    elif 'server-updater.conf' not in content:
        import configparser
        parser=configparser.ConfigParser();parser.read_string(content)
        parser.set('include','files',parser.get('include','files',fallback='')+' server-updater.conf')
        import io
        output=io.StringIO();parser.write(output);content=output.getvalue()
    temporary=config.with_suffix('.update-new');temporary.write_text(content);os.replace(temporary,config)
    control=shutil.which('supervisorctl') or '/root/miniconda3/bin/supervisorctl'
    command=[control,'-c',str(config)]
    subprocess.run(command+['reread'],check=True)
    subprocess.run(command+['update','linux-updater'],check=True)
    print('Linux独立更新器已安装；左上角“检查更新”会检查并在空闲时更新。')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    install(parser.parse_args().root)
