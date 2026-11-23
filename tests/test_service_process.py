from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import psutil

from app.service_process import inspect_service, matches_service


class ServiceProcessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "app").mkdir()
        (self.root / "app/server.py").write_text("", encoding="utf-8")
        (self.root / "vendor/ComfyUI").mkdir(parents=True)
        (self.root / "vendor/ComfyUI/main.py").write_text("", encoding="utf-8")
        self.python = "python.exe"

    def test_system_python_module_uses_actual_project_working_directory(self):
        self.assertTrue(matches_service(self.python, [self.python, "-u", "-X", "utf8", "-m", "app.server"], self.root, self.root))

    def test_rejects_other_project_and_similar_directory(self):
        for cwd in (self.root.parent, str(self.root) + "-other"):
            self.assertFalse(matches_service(self.python, [self.python, "-m", "app.server"], cwd, self.root))

    def test_rejects_unrelated_entrypoints_and_arguments(self):
        for arguments in ([self.python, "-m", "unrelated"], [self.python, "-c", "pass", "-m", "app.server"], [self.python, "-cpass", "-m", "app.server"], [self.python, "other.py", "-m", "app.server"], [self.python, "-m"]):
            self.assertFalse(matches_service(self.python, arguments, self.root, self.root))
        self.assertFalse(matches_service("unrelated.exe", ["unrelated.exe", "-m", "app.server"], self.root, self.root))

    def test_comfy_script_requires_exact_project_main(self):
        self.assertTrue(matches_service(self.python, [self.python, "main.py"], self.root / "vendor/ComfyUI", self.root))
        self.assertTrue(matches_service(self.python, [self.python, str(self.root / "vendor/ComfyUI/main.py")], self.root.parent, self.root))
        self.assertFalse(matches_service(self.python, [self.python, "main.py"], self.root, self.root))

    def test_missing_project_and_unreadable_process_are_not_owned(self):
        (self.root / "app/server.py").unlink()
        self.assertFalse(matches_service(self.python, [self.python, "-m", "app.server"], self.root, self.root))
        with patch("app.service_process.psutil.Process", side_effect=psutil.AccessDenied(123)):
            self.assertFalse(inspect_service(123, self.root))

    def test_explicit_comfy_directory_requires_its_exact_entrypoint(self):
        configured = self.root / ".tmp/image-studio-demo/ComfyUI"
        configured.mkdir(parents=True)
        (configured / "main.py").write_text("", encoding="utf-8")
        arguments = [self.python, str(configured / "main.py"), "--port", "8190"]
        self.assertTrue(matches_service(self.python, arguments, self.root, self.root, configured))
        self.assertFalse(matches_service(self.python, arguments, self.root, self.root))
        self.assertFalse(matches_service(self.python, [self.python, "other.py"], configured, self.root, configured))


if __name__ == "__main__":
    unittest.main()
