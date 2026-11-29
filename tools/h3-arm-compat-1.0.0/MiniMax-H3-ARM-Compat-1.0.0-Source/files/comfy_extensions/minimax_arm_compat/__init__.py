"""在 x64 模拟的 Windows on ARM 上绕开无法建立执行计划的 cuDNN SDPA 后端。

ComfyUI 请求 [FLASH, CUDNN, EFFICIENT, MATH] 并按优先级选择后端，而
``sdpa_kernel`` 的上下文会重新启用 cuDNN，所以必须在列表里去掉它。该主机上
Flash 也不可用，去掉 cuDNN 后会落到可用的 mem-efficient 实现。
"""
import logging
import os

import torch.nn.attention  # noqa: F401

NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}

if os.environ.get("MINIMAX_ARM_COMPAT") == "1":
    import comfy.ops
    from torch.nn.attention import SDPBackend

    priority = getattr(comfy.ops, "SDPA_BACKEND_PRIORITY", None)
    if priority and SDPBackend.CUDNN_ATTENTION in priority:
        comfy.ops.SDPA_BACKEND_PRIORITY = [
            backend for backend in priority if backend != SDPBackend.CUDNN_ATTENTION
        ]
        logging.info("MiniMax H3: ARM 主机无法使用 cuDNN 注意力，已改用其它 SDPA 后端")
