"""Check the actual sampling model against the mode captured at submission."""
from .config import ACCELERATION_MODES, SAGE_ATTENTION_NODE_CLASS, TURBO_LORA_MODEL, TURBO_LORA_NODE_CLASS


def validate_acceleration_prompt(prompt: dict, mode: str) -> None:
    if mode not in ACCELERATION_MODES:
        raise ValueError(f"不支持的生成加速方案: {mode}")
    if mode not in {"turbo_8step", "turbo_8step_sage"}:
        return

    def require(condition: bool, message: str) -> None:
        if not condition:
            raise ValueError(f"Turbo 自动加载校验失败：{message}；已阻止无 LoRA 的 8 步生成")

    def linked_node(link):
        require(isinstance(link, list) and len(link) == 2 and link[1] == 0, "主模型连接无效")
        node = prompt.get(str(link[0]))
        require(isinstance(node, dict), "主模型连接指向不存在的节点")
        return node

    samplers = [node for node in prompt.values() if node.get("class_type") == "SamplerCustomAdvanced"]
    require(bool(samplers), "缺少采样节点")
    for sampler in samplers:
        inputs = sampler.get("inputs", {})
        guider = linked_node(inputs.get("guider"))
        require(guider.get("class_type") == "BasicGuider", "采样器未连接 BasicGuider")
        model = linked_node(guider.get("inputs", {}).get("model"))
        if mode == "turbo_8step_sage":
            require(model.get("class_type") == SAGE_ATTENTION_NODE_CLASS, "组合模式缺少 SageAttention")
            require(model.get("inputs", {}).get("sage_attention") == "auto", "SageAttention 未启用")
            model = linked_node(model.get("inputs", {}).get("model"))
        require(model.get("class_type") == TURBO_LORA_NODE_CLASS, "Turbo LoRA 未连接到采样主模型")
        lora_inputs = model.get("inputs", {})
        require(lora_inputs.get("lora_name") == TURBO_LORA_MODEL, "Turbo LoRA 模型文件不匹配")
        require(lora_inputs.get("strength_model") == 1.0, "Turbo LoRA 强度必须为 1.0")
        base = linked_node(lora_inputs.get("model"))
        require(base.get("class_type") == "UNETLoader", "LoRA 未连接基础模型")
        schedule = linked_node(inputs.get("sigmas")).get("inputs", {})
        require(schedule.get("steps") == 8 and schedule.get("scheduler") == "beta", "采样计划必须为 Beta / 8 steps")
        algorithm = linked_node(inputs.get("sampler")).get("inputs", {})
        require(algorithm.get("sampler_name") == "euler", "采样器必须为 Euler")
