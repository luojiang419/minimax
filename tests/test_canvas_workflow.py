import json
import unittest
from pathlib import Path

from scripts.build_sage_canvas_workflow import (
    LOCAL_TEXT_ENCODER,
    OFFICIAL_TEXT_ENCODER,
    SAGE_NODE_TYPE,
    TURBO_LORA_NAME,
    TURBO_NODE_TYPE,
    UNBOUNDED_SCHEDULER_NODE_TYPE,
    SOURCE_WORKFLOW,
    build_standard_workflow,
    build_turbo_workflow,
    build_turbo_sage_workflow,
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
        self.assertIn(UNBOUNDED_SCHEDULER_NODE_TYPE, text)
        self.assertNotIn('"type": "BasicScheduler"', text)

    def test_standard_canvas_matches_disabled_attention(self) -> None:
        workflow = build_standard_workflow(self.source)
        text = json.dumps(workflow)

        self.assertNotIn(SAGE_NODE_TYPE, text)
        self.assertIn(LOCAL_TEXT_ENCODER, text)
        self.assertNotIn(OFFICIAL_TEXT_ENCODER, text)

    def test_turbo_canvas_contains_lora_and_eight_step_schedule(self) -> None:
        workflow = build_turbo_workflow(self.source)
        subgraph = workflow["definitions"]["subgraphs"][0]
        nodes = {node["type"]: node for node in subgraph["nodes"]}

        self.assertEqual(nodes[TURBO_NODE_TYPE]["widgets_values"], [TURBO_LORA_NAME, 1.0])
        self.assertEqual(nodes["KSamplerSelect"]["widgets_values"], ["euler"])
        self.assertEqual(nodes[UNBOUNDED_SCHEDULER_NODE_TYPE]["widgets_values"], ["beta", 8, 1])

    def test_turbo_sage_canvas_chains_both_acceleration_nodes(self) -> None:
        workflow = build_turbo_sage_workflow(self.source)
        subgraph = workflow["definitions"]["subgraphs"][0]
        nodes = {node["type"]: node for node in subgraph["nodes"]}

        self.assertIn(TURBO_NODE_TYPE, nodes)
        self.assertIn(SAGE_NODE_TYPE, nodes)
        self.assertEqual(nodes["KSamplerSelect"]["widgets_values"], ["euler"])
        self.assertEqual(nodes[UNBOUNDED_SCHEDULER_NODE_TYPE]["widgets_values"], ["beta", 8, 1])


if __name__ == "__main__":
    unittest.main()
