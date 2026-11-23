"""由Supervisor托管，独立于API的Linux自动更新进程。"""
import sys
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.linux_updates import UpdateEngine
from app.process_lock import InterProcessLock


def main():
    engine=UpdateEngine(ROOT)
    with InterProcessLock(engine.folder/'updater.lock',1):
        engine.recover()
        while True:
            try:
                engine.tick()
                if engine.restarted:return  # Supervisor加载新更新器代码。
            except Exception as error:  # noqa: BLE001 - 守护进程必须记录失败并保持可恢复
                state=engine.state()
                engine.status('failed',str(error),error=str(error),failedVersion=state.get('latestVersion'))
                print('LINUX_UPDATE_ERROR',str(error),flush=True)
            time.sleep(5)


if __name__=='__main__':main()
