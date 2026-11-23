import json
import unittest
from pathlib import Path

from scripts.build_sage_canvas_workflow import (
    LOCAL_TEXT_ENCODER,
    OFFICIAL_TEXT_ENCODER,
    SAGE_NODE_TYPE,
    SOURCE_WORKFLOW,
    build_standard_workflow,
    build_workflow,
)


class CanvasWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = json.loads(Path(SOURCE_WORKFLOW).read_text(encoding="utf-8"))

    def test_sage_canvas_contains_patch(self) -> None:
        workflow = build_workflow(self.source)
        text = json.dumps(workflow)

        self.assertIn(SAGE_NODE_TYPE, text)
        self.assertIn(LOCAL_TEXT_ENCODER, text)
        self.assertNotIn(OFFICIAL_TEXT_ENCODER, text)

    def test_standard_canvas_matches_disabled_attention(self) -> None:
        workflow = build_standard_workflow(self.source)
        text = json.dumps(workflow)

        self.assertNotIn(SAGE_NODE_TYPE, text)
        self.assertIn(LOCAL_TEXT_ENCODER, text)
        self.assertNotIn(OFFICIAL_TEXT_ENCODER, text)


if __name__ == "__main__":
    unittest.main()
