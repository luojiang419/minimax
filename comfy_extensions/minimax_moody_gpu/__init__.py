"""在 CUDA 上完成 Moody 的 Lanczos 缩放和 RIFE 4.9 补帧。"""
from __future__ import annotations

from importlib import import_module

import nodes
import torch
from comfy.model_management import get_torch_device


def resize_axis(frame, size, axis):
    source_size = frame.shape[axis]
    if source_size == size:
        return frame
    positions = (torch.arange(size, device=frame.device, dtype=torch.float32) + .5) * source_size / size - .5
    left = positions.floor().long()
    indices = left[:, None] + torch.arange(-2, 4, device=frame.device)
    distances = positions[:, None] - indices
    weights = torch.sinc(distances) * torch.sinc(distances / 3) * (distances.abs() < 3)
    weights = weights / weights.sum(dim=1, keepdim=True)
    indices = indices.clamp(0, source_size - 1)
    shape = [1] * frame.ndim
    shape[axis] = size
    resized = frame.index_select(axis, indices[:, 0]) * weights[:, 0].view(shape)
    for tap in range(1, indices.shape[1]):
        resized.add_(frame.index_select(axis, indices[:, tap]) * weights[:, tap].view(shape))
    return resized


def resize(frame, width, height):
    return resize_axis(resize_axis(frame, width, -1), height, -2).clamp_(0, 1)


def rife_network(model_path, device):
    provider = nodes.NODE_CLASS_MAPPINGS["RIFE VFI"]
    plugin = import_module(provider.__module__)
    arch = import_module(".rife_arch", plugin.__name__)
    model = arch.IFNet(arch_ver=plugin.CKPT_NAME_VER_DICT["rife49.pth"])
    model.load_state_dict(torch.load(model_path, map_location="cpu", weights_only=True))
    return model.eval().to(device)


class MiniMaxMoodyGPU:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "frames": ("IMAGE",), "model_path": ("STRING",),
            "scale": ("FLOAT", {"min": 1, "max": 4, "default": 1.75}),
            "multiplier": ("INT", {"min": 2, "max": 8, "default": 4}),
        }}

    RETURN_TYPES = ("IMAGE",)
    FUNCTION = "process"
    CATEGORY = "MiniMax/video"

    @torch.inference_mode()
    def process(self, frames, model_path, scale, multiplier):
        device = get_torch_device()
        if device.type != "cuda":
            raise RuntimeError("Moody GPU 放大补帧需要 NVIDIA CUDA")
        _, source_height, source_width, _ = frames.shape
        width = max(2, 2 * round(source_width * scale / 2))
        height = max(2, 2 * round(source_height * scale / 2))
        model = rife_network(model_path, device)
        timepoints = [torch.full((1, 1, 1, 1), step / multiplier, device=device)
                      for step in range(1, multiplier)]
        count = (len(frames) - 1) * multiplier + 1
        # 编码仍由工作流导出节点执行。每对视频帧完成补帧后按顺序传回，显存只驻留相邻帧。
        output = torch.empty((count, height, width, 3), dtype=torch.float32, device="cpu")
        previous = resize(frames[:1, ..., :3].movedim(-1, 1).to(device, dtype=torch.float32), width, height)
        if not previous.is_cuda or next(model.parameters()).device != device:
            raise RuntimeError("Moody 放大或补帧未使用 CUDA")
        print(f"Moody GPU {device}: Lanczos {width}×{height}, RIFE 4.9 (float32)", flush=True)
        output[0].copy_(previous[0].movedim(0, -1))
        for index, frame in enumerate(frames[1:]):
            following = resize(frame[None, ..., :3].movedim(-1, 1).to(device, dtype=torch.float32), width, height)
            for step, timepoint in enumerate(timepoints, start=1):
                middle = model(previous, following, timepoint, scale_list=[8, 4, 2, 1]).clamp_(0, 1)
                output[index * multiplier + step].copy_(middle[0].movedim(0, -1))
            output[(index + 1) * multiplier].copy_(following[0].movedim(0, -1))
            previous = following
        return (output,)


NODE_CLASS_MAPPINGS = {"MiniMaxMoodyGPU": MiniMaxMoodyGPU}
