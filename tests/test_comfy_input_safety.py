import io
import pickle
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from app.comfy_safety import install_input_safety
from comfy_extensions.input_safety import load_snapshot, safe_format


class ComfyInputSafetyTests(unittest.TestCase):
    def test_normal_format_and_nested_specifications(self):
        values = {"a": 1.234, "width": 6, "precision": 2, "label": "H3"}
        template = "{{video}} {label!r}: {a:{width}.{precision}f}"
        self.assertEqual(safe_format(template, values), template.format(**values))

    def test_attribute_and_item_access_are_rejected_before_lookup(self):
        value = Mock()
        for template in ("{a.__class__.__init__.__globals__[comfy]}",
                         "{a[key]}", "{a:{width.__class__}}"):
            with self.subTest(template=template), self.assertRaises(ValueError):
                safe_format(template, {"a": value, "width": value})
        value.assert_not_called()

    def test_snapshot_primitives_round_trip(self):
        snapshot = {"segments": [{"address": 12, "blocks": []}],
                    "device_traces": [[{"action": "alloc", "size": 1024}]]}
        self.assertEqual(load_snapshot(io.BytesIO(pickle.dumps(snapshot))), snapshot)

    def test_snapshot_global_calls_are_rejected(self):
        payloads = (b"cbuiltins\neval\n.",
                    b"\x80\x04\x8c\x08builtins\x8c\x04eval\x93.",
                    b"cbuiltins\nprint\n(S'forbidden'\ntR.")
        for payload in payloads:
            with self.subTest(payload=payload), self.assertRaises(pickle.UnpicklingError):
                load_snapshot(io.BytesIO(payload))

    def test_installation_patches_both_nodes_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as root:
            comfy = Path(root)
            text_node = comfy / "comfy_extras/nodes_string.py"
            memory_node = comfy / "custom_nodes/ComfyUI-KJNodes/nodes/model_optimization_nodes.py"
            for path, code in ((text_node, "result = f_string.format(**values)\n"),
                               (memory_node, "snapshot = pickle.load(f)\n")):
                path.parent.mkdir(parents=True)
                path.write_text(code, encoding="utf-8")
            install_input_safety(comfy)
            first = (text_node.read_bytes(), memory_node.read_bytes())
            install_input_safety(comfy)
            self.assertEqual(first, (text_node.read_bytes(), memory_node.read_bytes()))
            self.assertIn("safe_format(f_string, values)", text_node.read_text())
            self.assertIn("snapshot = load_snapshot(f)", memory_node.read_text())
            self.assertTrue((comfy / "minimax_input_safety.py").exists())

    def test_unknown_node_implementation_aborts_before_writing(self):
        with tempfile.TemporaryDirectory() as root:
            comfy = Path(root)
            target = comfy / "comfy_extras/nodes_string.py"
            target.parent.mkdir()
            target.write_text("unknown implementation", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                install_input_safety(comfy)
            self.assertFalse((comfy / "minimax_input_safety.py").exists())

    def test_new_kj_restricted_snapshot_entry_is_supported(self):
        with tempfile.TemporaryDirectory() as root:
            comfy = Path(root)
            target = comfy / 'custom_nodes/ComfyUI-KJNodes/nodes/model_optimization_nodes.py'
            target.parent.mkdir(parents=True)
            target.write_text('snapshot = _safe_load_cuda_snapshot(f)\n', encoding='utf-8')
            install_input_safety(comfy)
            self.assertIn('from minimax_input_safety import load_snapshot', target.read_text())
            self.assertIn('snapshot = load_snapshot(f)', target.read_text())
            first = target.read_bytes()
            install_input_safety(comfy)
            self.assertEqual(first, target.read_bytes())


if __name__ == "__main__":
    unittest.main()
