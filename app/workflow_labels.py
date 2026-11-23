"""按实际用途提供中文展示名；保留模型、资源 ID 和用户另存组合名称。"""

LABELS = {'bounce': {'name': '胸部弹动增强 LoRA（Slop）'},
 'workflow-krea': {'name': '双阶段细节增强原始流程（Krea2 V4）'},
 'workflow-zit': {'name': '细节增强与放大原始流程（Z图像）'},
 'workflow-zib-zit': {'name': '双模型融合生图原始流程（Z图像）'},
 'workflow-zit-i2i': {'name': '参考图重绘与细化原始流程（Z图像）'},
 'workflow-krea-v5': {'name': '双阶段细节增强原始流程（Krea2 V5）'},
 'workflow-moss-minimal': {'name': '生图与文字排版原始流程（MOSS）'},
 'workflow-moss-hd': {'name': '多阶段高清细化原始流程（MOSS）'},
 'workflow-slop': {'name': '胸部弹动增强原始流程（Slop）'},
 'h3-ref-turbo4': {'name': '多参考视频四步加速 LoRA'},
 'qwen-default': {'name': 'Qwen 2.1 图片生成', 'description': '根据文字生成图片，也可结合参考图修改画面、人物、服装或文字。'},
 'h3-default': {'name': '标准视频生成（H3）', 'description': '根据文字、首尾帧或参考素材生成视频，沿用工作台默认生成配置。'},
 'krea-simple': {'name': '双阶段细节增强（Krea2 V4）', 'description': '先生成画面，再细化肤质与纹理，并进行颜色匹配和分块放大；适合需要补充细节的图片。'},
 'krea-basic': {'name': '基础文生图（Krea2）', 'description': '使用 Krea2 基础单次生成流程，适合按文字快速出图；不包含多阶段细化和放大。'},
 'pro-simple': {'name': '细节增强与放大（Moody Pro）', 'description': '基于 Z图像加速模型生成，再进行细节增强、颜色匹配和分块放大。'},
 'real-simple': {'name': '写实细化与放大（Moody Real V7）',
                 'description': '使用 Moody Real V7 写实模型，结合细节增强、颜色匹配与分块放大生成写实画面。'},
 'seed-upscale': {'name': '视频清晰度增强（SeedVR2）'},
 'moody-fps': {'name': '视频放大与补帧（Moody）'},
 'zit-i2i': {'name': '参考图重绘与细化（Z图像）', 'description': '根据一张参考图重绘画面，再进行双阶段细化和分块放大；不提供参考图时按文字生成。'},
 'zib-zit': {'name': '双模型融合生图（Z图像）', 'description': '结合 Z图像基础版与加速版模型，分两阶段生成和细化，并进行分块放大。'},
 'krea-v5': {'name': '双阶段细节增强（Krea2 V9.1 · V5 工作流）',
             'description': '使用作者 V5 工作流和 V9.1 模型，分阶段生成、补充细节、匹配颜色并分块放大；V5 主要整理工作流结构。'},
 'moss-moody-minimal': {'name': '生图与文字排版（MOSS）',
                        'description': '使用 MOSS 标准流程生成图片或带文字的设计画面；启用配套助手时按需求选择画面描述或位置排版。'},
 'moss-moody-hd': {'name': '多阶段高清细化（MOSS）', 'description': '多阶段生成和细化，再结合超分与画面融合增强清晰度；输出尺寸跟随所选画幅和分辨率。'},
 'slop-director': {'name': '胸部弹动增强（Slop）',
                   'description': '成人写实视频的胸部弹动、摆动效果增强，沿用作者导演编排流程。作者主要提供文生视频示例；图生视频需调整强度，多参考效果未作保证。'},
 'h3-ref-turbo4-flow': {'name': '多参考视频 · 四步快速预览',
                        'description': '根据人物、场景、动作等参考素材快速生成视频，使用独立的多参考四步加速模型，适合预览和小幅动作。'},
 'minimax-image-default': {'name': '原生生图与编辑（MiniMax）',
                           'description': '直接使用 MiniMax 原生图片模型，支持文生图和参考图编辑，自动匹配图片生成所需参数。'}}


def localize_catalog(data):
    for group in ("resources", "presets"):
        for row in data.get(group, []):
            row.update(LABELS.get(row.get("id"), {}))
    return data
