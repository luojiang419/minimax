from pathlib import Path
import json,re,paramiko
ROOT=Path(__file__).resolve().parents[3]
def connect():
 meta=json.loads((ROOT/'outputs/dancer-clone276/final-768p50-20261107/connection.json').read_text(encoding='utf-8'))
 text=(ROOT/meta['credential_file']).read_text(encoding='utf-8-sig');m=re.search(r'(\w+)@([\w.-]+)',text);port=re.search(r'-p\s*(\d+)',text)
 password=next(re.sub(r'^(?:密码|password)\s*[:：]\s*','',x.strip(),flags=re.I) for x in text.splitlines() if x.strip() and 'ssh ' not in x and not x.startswith('http'))
 c=paramiko.SSHClient();c.set_missing_host_key_policy(paramiko.AutoAddPolicy());c.connect(m.group(2),port=int(port.group(1)),username=m.group(1),password=password,timeout=15)
 _,o,e=c.exec_command('hostname');assert o.read().decode().strip()==meta['hostname'],'wrong server';return c
if __name__=='__main__':
 import sys
 c=connect();_,o,e=c.exec_command(sys.argv[1],timeout=120);print(o.read().decode());print(e.read().decode());code=o.channel.recv_exit_status();c.close();raise SystemExit(code)
