import os
import subprocess
import sys
import unittest

from app.worker_lifetime import WorkerLifetime


@unittest.skipUnless(os.name == "nt", "Windows Job Object")
class WorkerLifetimeTests(unittest.TestCase):
    def test_guard_also_terminates_model_grandchild(self):
        import psutil

        script = "import subprocess,sys,time; p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)']); print(p.pid,flush=True); time.sleep(30)"
        process = subprocess.Popen(
            [sys.executable, "-c", script],
            stdout=subprocess.PIPE,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        guard = None
        try:
            guard = WorkerLifetime(process.pid)
            child = psutil.Process(int(process.stdout.readline().strip()))
            guard.close()
            process.wait(timeout=5)
            child.wait(timeout=5)
        finally:
            if guard:
                guard.close()
            if process.poll() is None:
                process.kill()
                process.wait()
            process.stdout.close()

    def test_closing_guard_terminates_its_worker(self):
        process = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            guard = WorkerLifetime(process.pid)
            guard.close()
            self.assertIsNotNone(process.wait(timeout=5))
            guard.close()
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


if __name__ == "__main__":
    unittest.main()
