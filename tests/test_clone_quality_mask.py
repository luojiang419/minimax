"""quality 人物分割只加载固定修订中已校验的模型代码。"""

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.clone_depth.worker.quality_person_mask import validate_model_code


class QualityMaskTests(unittest.TestCase):
    def test_rejects_tampered_model_code(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            expected = {"birefnet.py": hashlib.sha256(b"trusted").hexdigest()}
            (root / "birefnet.py").write_bytes(b"trusted")
            with patch("tools.clone_depth.worker.quality_person_mask.TRUSTED_FILES", expected):
                validate_model_code(root)
                (root / "birefnet.py").write_bytes(b"changed")
                with self.assertRaisesRegex(RuntimeError, "校验失败"):
                    validate_model_code(root)


if __name__ == "__main__":
    unittest.main()
