"""经典 Topaz 超分的中文参数描述与严格校验（仅标准库）。"""
from __future__ import annotations

import math

from .topaz_video import TopazUpscaleSettings


def number(key, label, group, minimum, maximum, step, description):
    return dict(key=key, label=label, group=group, type="number", min=minimum,
                max=maximum, step=step, description=description)


def select(key, label, group, options, description):
    return dict(key=key, label=label, group=group, type="select",
                options=[dict(value=value, label=text) for value, text in options], description=description)


# 范围依据本机 Topaz Video 的 ffmpeg -h filter=tvai_up。
# 模型和固定 2× 输出尺寸由工作台管理，不接受任意 FFmpeg 参数。
TOPAZ_PARAMETER_FIELDS = [
    number("estimate", "自动分析帧数", "画面增强", 0, 100, 1, "0 为手动调节；大于 0 时由模型分析画面并估算增强参数。"),
    number("preblur", "抗锯齿／去模糊", "画面增强", -1, 1, 0.01, "负值减轻锯齿和摩尔纹，正值改善镜头模糊。"),
    number("noise", "降噪", "画面增强", -1, 1, 0.01, "调整噪点消除强度，过高可能损失细节。"),
    number("details", "细节恢复", "画面增强", -1, 1, 0.01, "恢复因降噪而丢失的细纹理，过高可能产生伪影。"),
    number("halo", "去光晕", "画面增强", -1, 1, 0.01, "减轻过度锐化产生的边缘光晕和振铃。"),
    number("blur", "锐化", "画面增强", -1, 1, 0.01, "改善画面柔软程度，避免对清晰素材过度锐化。"),
    number("compression", "压缩修复", "画面增强", -1, 1, 0.01, "减轻低码率视频的块状伪影和蚊噪。"),
    number("pre_noise", "预加噪", "画面增强", 0, 0.1, 0.001, "在模型处理之前添加噪点。"),
    number("blend", "原片混合比例", "画面增强", 0, 1, 0.01, "将原片与增强结果混合，数值越大保留的原片越多。"),
    dict(key="color_correction", label="色彩校正", group="画面增强", type="checkbox", description="在模型需要时执行额外色彩校正。"),
    number("grain", "胶片颗粒强度", "胶片颗粒", 0, 1, 0.01, "向输出添加颗粒；0 为不添加。"),
    number("grain_size", "颗粒尺寸", "胶片颗粒", 0, 5, 0.1, "控制输出颗粒大小。"),
    select("grain_type", "颗粒类型", "胶片颗粒", [("", "模型默认"), ("silver_rich", "富银颗粒"), ("gaussian", "高斯颗粒"), ("grey", "灰色颗粒")], "选择 Topaz 颗粒分布类型。"),
    number("grain_sigma", "颗粒粗糙度", "胶片颗粒", 0, 1, 0.01, "控制颗粒的细密程度；0 沿用默认。"),
    dict(key="device", label="计算设备", group="计算资源", type="text", description="-2 自动选择；-1 使用处理器；0 为第一张显卡；多张显卡用点分隔，例如 0.1。"),
    number("vram", "显存占用上限", "计算资源", 0.1, 1, 0.05, "最大显存使用比例，例如 0.8 表示 80%。"),
    number("instances", "额外并行模型实例", "计算资源", 0, 3, 1, "0 不增加实例；增加实例可能提高速度，也会增加显存占用。"),
    dict(key="download_models", label="自动下载缺失模型", group="计算资源", type="checkbox", description="缺少模型权重时允许 Topaz 自动下载。"),
    select("encoder", "视频编码", "视频与音频", [("auto", "自动选择（推荐）"), ("h264_nvenc", "H.264 显卡编码"), ("hevc_nvenc", "H.265 显卡编码")], "自动模式根据最终尺寸选择编码，较大尺寸使用 H.265。"),
    select("quality", "输出质量", "视频与音频", [("high", "高画质"), ("balanced", "均衡"), ("compact", "节省空间")], "控制编码质量与文件体积。"),
    select("audio_mode", "音频处理", "视频与音频", [("aac", "兼容编码"), ("copy", "保留原音轨"), ("none", "移除音频")], "保留原音轨要求原音频格式兼容输出容器。"),
    number("audio_bitrate_kbps", "音频码率（千比特／秒）", "视频与音频", 64, 512, 1, "仅在音频处理选择“兼容编码”时生效。"),
]
TOPAZ_PARAMETER_DEFAULTS = {
    field["key"]: getattr(TopazUpscaleSettings(), field["key"])
    for field in TOPAZ_PARAMETER_FIELDS
}


def validate_topaz_parameters(data: dict) -> dict:
    if not isinstance(data, dict):
        raise TypeError("Topaz 默认超分参数必须是对象")
    if data.keys() - TOPAZ_PARAMETER_DEFAULTS.keys():
        raise ValueError("包含不支持的 Topaz 超分参数")
    result = {**TOPAZ_PARAMETER_DEFAULTS, **data}
    for field in TOPAZ_PARAMETER_FIELDS:
        value = result[field["key"]]
        kind, label = field["type"], field["label"]
        if kind == "checkbox" and type(value) is not bool:
            raise ValueError(f"{label}必须是开关值")
        if kind == "text" and not isinstance(value, str):
            raise ValueError(f"{label}必须是文本")
        if kind == "select" and value not in [item["value"] for item in field["options"]]:
            raise ValueError(f"{label}选项无效")
        if kind == "number":
            if (type(value) not in (int, float) or not math.isfinite(value)
                    or not field["min"] <= value <= field["max"]
                    or field["step"] == 1 and value != int(value)):
                raise ValueError(f"{label}必须在 {field['min']} 到 {field['max']} 之间"
                                 + ("且为整数" if field["step"] == 1 else ""))
            result[field["key"]] = int(value) if field["step"] == 1 else float(value)
    TopazUpscaleSettings(**result).validated()
    return result
