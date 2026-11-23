from __future__ import annotations

import copy
import json
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[1]
SOURCE_WORKFLOW = ROOT_DIR / "workflows" / "video_minimax_h3_t2v_official.json"
OUTPUT_WORKFLOW = ROOT_DIR / "workflows" / "video_minimax_h3_sage_attention.json"
STANDARD_OUTPUT_WORKFLOW = ROOT_DIR / "workflows" / "video_minimax_h3_standard.json"
TURBO_OUTPUT_WORKFLOW = ROOT_DIR / "workflows" / "video_minimax_h3_turbo_8step.json"
TURBO_SAGE_OUTPUT_WORKFLOW = ROOT_DIR / "workflows" / "video_minimax_h3_turbo_8step_sage.json"
COMFY_WORKFLOW_DIR = ROOT_DIR / "vendor" / "ComfyUI" / "user" / "default" / "workflows"
COMFY_WORKFLOW = COMFY_WORKFLOW_DIR / "MiniMax-H3-SageAttention.json"
STANDARD_COMFY_WORKFLOW = COMFY_WORKFLOW_DIR / "MiniMax-H3-Standard.json"
TURBO_COMFY_WORKFLOW = COMFY_WORKFLOW_DIR / "MiniMax-H3-Turbo8Step.json"
TURBO_SAGE_COMFY_WORKFLOW = COMFY_WORKFLOW_DIR / "MiniMax-H3-Turbo8Step-SageAttention.json"
SAGE_NODE_TYPE = "PathchSageAttentionKJ"
TURBO_NODE_TYPE = "LoraLoaderModelOnly"
UNBOUNDED_SCHEDULER_NODE_TYPE = "MiniMaxUnboundedBasicScheduler"
TURBO_LORA_NAME = "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors"
OFFICIAL_TEXT_ENCODER = "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
LOCAL_TEXT_ENCODER = "qwen3vl_32b_minimax_h3_int8_convrot.safetensors"


def _use_local_text_encoder(value: object) -> object:
    if isinstance(value, dict):
        return {key: _use_local_text_encoder(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_use_local_text_encoder(item) for item in value]
    if isinstance(value, str):
        return value.replace(OFFICIAL_TEXT_ENCODER, LOCAL_TEXT_ENCODER)
    return value


def _single(items: list[dict], *, node_type: str) -> dict:
    matches = [item for item in items if item.get("type") == node_type]
    if len(matches) != 1:
        raise RuntimeError(f"期望找到 1 个 {node_type}，实际找到 {len(matches)} 个")
    return matches[0]


def build_standard_workflow(source: dict) -> dict:
    workflow = _use_local_text_encoder(copy.deepcopy(source))
    if not isinstance(workflow, dict):
        raise RuntimeError("工作流根节点格式无效")
    for subgraph in workflow.get("definitions", {}).get("subgraphs", []):
        for node in subgraph.get("nodes", []):
            if node.get("type") == "BasicScheduler":
                node["type"] = UNBOUNDED_SCHEDULER_NODE_TYPE
                properties = node.setdefault("properties", {})
                properties["Node name for S&R"] = UNBOUNDED_SCHEDULER_NODE_TYPE
    return workflow


def build_workflow(source: dict) -> dict:
    workflow = build_standard_workflow(source)
    subgraphs = workflow.get("definitions", {}).get("subgraphs", [])
    targets = [
        subgraph
        for subgraph in subgraphs
        if any(node.get("type") == "UNETLoader" for node in subgraph.get("nodes", []))
        and any(node.get("type") == "BasicGuider" for node in subgraph.get("nodes", []))
    ]
    if len(targets) != 1:
        raise RuntimeError(f"期望找到 1 个 H3 子图，实际找到 {len(targets)} 个")

    subgraph = targets[0]
    nodes = subgraph["nodes"]
    links = subgraph["links"]
    if any(node.get("type") == SAGE_NODE_TYPE for node in nodes):
        raise RuntimeError("官方源工作流已包含 SageAttention，停止重复注入")

    unet = _single(nodes, node_type="UNETLoader")
    guider = _single(nodes, node_type="BasicGuider")
    model_input = next(item for item in guider["inputs"] if item.get("name") == "model")
    guider_link = next(item for item in links if item.get("id") == model_input.get("link"))
    if guider_link.get("origin_id") != unet["id"]:
        raise RuntimeError("BasicGuider 并非直接连接 UNETLoader，无法安全注入 SageAttention")

    state = subgraph["state"]
    node_id = int(state["lastNodeId"]) + 1
    link_id = int(state["lastLinkId"]) + 1
    insertion_order = int(guider["order"])
    for node in nodes:
        if int(node.get("order", -1)) >= insertion_order:
            node["order"] = int(node["order"]) + 1

    unet_output = next(item for item in unet["outputs"] if item.get("name") == "MODEL")
    unet_output["links"] = [
        link_id if existing == guider_link["id"] else existing
        for existing in unet_output.get("links", [])
    ]
    guider_link["origin_id"] = node_id
    guider_link["origin_slot"] = 0

    sage_node = {
        "id": node_id,
        "type": SAGE_NODE_TYPE,
        "pos": [-1260, 4800],
        "size": [360, 90],
        "flags": {},
        "order": insertion_order,
        "mode": 0,
        "inputs": [{"name": "model", "type": "MODEL", "link": link_id}],
        "outputs": [
            {
                "name": "MODEL",
                "type": "MODEL",
                "links": [guider_link["id"]],
                "slot_index": 0,
            }
        ],
        "properties": {"Node name for S&R": SAGE_NODE_TYPE},
        "widgets_values": ["auto", False],
        "title": "Patch Sage Attention KJ（H3 加速）",
    }
    nodes.append(sage_node)
    links.append(
        {
            "id": link_id,
            "origin_id": unet["id"],
            "origin_slot": 0,
            "target_id": node_id,
            "target_slot": 0,
            "type": "MODEL",
        }
    )

    state["lastNodeId"] = node_id
    state["lastLinkId"] = link_id
    workflow["last_node_id"] = max(int(workflow.get("last_node_id", 0)), node_id)
    workflow["last_link_id"] = max(int(workflow.get("last_link_id", 0)), link_id)
    return workflow


def build_turbo_workflow(source: dict) -> dict:
    workflow = build_standard_workflow(source)
    subgraphs = workflow.get("definitions", {}).get("subgraphs", [])
    targets = [
        subgraph
        for subgraph in subgraphs
        if any(node.get("type") == "UNETLoader" for node in subgraph.get("nodes", []))
        and any(node.get("type") == "BasicGuider" for node in subgraph.get("nodes", []))
    ]
    if len(targets) != 1:
        raise RuntimeError(f"期望找到 1 个 H3 子图，实际找到 {len(targets)} 个")

    subgraph = targets[0]
    nodes = subgraph["nodes"]
    links = subgraph["links"]
    unet = _single(nodes, node_type="UNETLoader")
    guider = _single(nodes, node_type="BasicGuider")
    model_input = next(item for item in guider["inputs"] if item.get("name") == "model")
    guider_link = next(item for item in links if item.get("id") == model_input.get("link"))
    if guider_link.get("origin_id") != unet["id"]:
        raise RuntimeError("BasicGuider 并非直接连接 UNETLoader，无法安全注入 Turbo LoRA")

    sampler = _single(nodes, node_type="KSamplerSelect")
    scheduler = _single(nodes, node_type=UNBOUNDED_SCHEDULER_NODE_TYPE)
    sampler["widgets_values"] = ["euler"]
    scheduler["widgets_values"] = ["beta", 8, 1]

    state = subgraph["state"]
    node_id = int(state["lastNodeId"]) + 1
    link_id = int(state["lastLinkId"]) + 1
    insertion_order = int(guider["order"])
    for node in nodes:
        if int(node.get("order", -1)) >= insertion_order:
            node["order"] = int(node["order"]) + 1

    unet_output = next(item for item in unet["outputs"] if item.get("name") == "MODEL")
    unet_output["links"] = [
        link_id if existing == guider_link["id"] else existing
        for existing in unet_output.get("links", [])
    ]
    guider_link["origin_id"] = node_id
    guider_link["origin_slot"] = 0
    turbo_node = {
        "id": node_id,
        "type": TURBO_NODE_TYPE,
        "pos": [-1260, 4680],
        "size": [420, 120],
        "flags": {},
        "order": insertion_order,
        "mode": 0,
        "inputs": [{"name": "model", "type": "MODEL", "link": link_id}],
        "outputs": [{"name": "MODEL", "type": "MODEL", "links": [guider_link["id"]], "slot_index": 0}],
        "properties": {"Node name for S&R": TURBO_NODE_TYPE},
        "widgets_values": [TURBO_LORA_NAME, 1.0],
        "title": "Turbo 8-step LoRA（H3 加速）",
    }
    nodes.append(turbo_node)
    links.append({
        "id": link_id,
        "origin_id": unet["id"],
        "origin_slot": 0,
        "target_id": node_id,
        "target_slot": 0,
        "type": "MODEL",
    })
    state["lastNodeId"] = node_id
    state["lastLinkId"] = link_id
    workflow["last_node_id"] = max(int(workflow.get("last_node_id", 0)), node_id)
    workflow["last_link_id"] = max(int(workflow.get("last_link_id", 0)), link_id)
    return workflow


def build_turbo_sage_workflow(source: dict) -> dict:
    workflow = build_turbo_workflow(source)
    subgraphs = workflow.get("definitions", {}).get("subgraphs", [])
    targets = [
        subgraph
        for subgraph in subgraphs
        if any(node.get("type") == "LoraLoaderModelOnly" for node in subgraph.get("nodes", []))
        and any(node.get("type") == "BasicGuider" for node in subgraph.get("nodes", []))
    ]
    if len(targets) != 1:
        raise RuntimeError(f"期望找到 1 个 Turbo H3 子图，实际找到 {len(targets)} 个")

    subgraph = targets[0]
    nodes = subgraph["nodes"]
    links = subgraph["links"]
    turbo = _single(nodes, node_type=TURBO_NODE_TYPE)
    guider = _single(nodes, node_type="BasicGuider")
    model_input = next(item for item in guider["inputs"] if item.get("name") == "model")
    guider_link = next(item for item in links if item.get("id") == model_input.get("link"))
    if guider_link.get("origin_id") != turbo["id"]:
        raise RuntimeError("BasicGuider 并非直接连接 Turbo LoRA，无法安全注入 SageAttention")

    state = subgraph["state"]
    node_id = int(state["lastNodeId"]) + 1
    link_id = int(state["lastLinkId"]) + 1
    insertion_order = int(guider["order"])
    for node in nodes:
        if int(node.get("order", -1)) >= insertion_order:
            node["order"] = int(node["order"]) + 1

    turbo_output = next(item for item in turbo["outputs"] if item.get("name") == "MODEL")
    turbo_output["links"] = [
        link_id if existing == guider_link["id"] else existing
        for existing in turbo_output.get("links", [])
    ]
    guider_link["origin_id"] = node_id
    guider_link["origin_slot"] = 0
    sage_node = {
        "id": node_id,
        "type": SAGE_NODE_TYPE,
        "pos": [-700, 4680],
        "size": [420, 120],
        "flags": {},
        "order": insertion_order,
        "mode": 0,
        "inputs": [{"name": "model", "type": "MODEL", "link": link_id}],
        "outputs": [{"name": "MODEL", "type": "MODEL", "links": [guider_link["id"]], "slot_index": 0}],
        "properties": {"Node name for S&R": SAGE_NODE_TYPE},
        "widgets_values": ["auto", False],
        "title": "SageAttention（Turbo 组合加速）",
    }
    nodes.append(sage_node)
    links.append({
        "id": link_id,
        "origin_id": turbo["id"],
        "origin_slot": 0,
        "target_id": node_id,
        "target_slot": 0,
        "type": "MODEL",
    })
    state["lastNodeId"] = node_id
    state["lastLinkId"] = link_id
    workflow["last_node_id"] = max(int(workflow.get("last_node_id", 0)), node_id)
    workflow["last_link_id"] = max(int(workflow.get("last_link_id", 0)), link_id)
    return workflow


def main() -> None:
    source = json.loads(SOURCE_WORKFLOW.read_text(encoding="utf-8"))
    outputs = {
        OUTPUT_WORKFLOW: build_workflow(source),
        COMFY_WORKFLOW: build_workflow(source),
        STANDARD_OUTPUT_WORKFLOW: build_standard_workflow(source),
        TURBO_OUTPUT_WORKFLOW: build_turbo_workflow(source),
        TURBO_SAGE_OUTPUT_WORKFLOW: build_turbo_sage_workflow(source),
        STANDARD_COMFY_WORKFLOW: build_standard_workflow(source),
        TURBO_COMFY_WORKFLOW: build_turbo_workflow(source),
        TURBO_SAGE_COMFY_WORKFLOW: build_turbo_sage_workflow(source),
    }
    for destination, workflow in outputs.items():
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(workflow, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"[workflow] 已写入 {destination}")


if __name__ == "__main__":
    main()
