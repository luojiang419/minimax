# H3多参考必须匹配Ref2VA权重及素材角色

## 表现

克隆中心引用深度视频和女性目标资产后，首轮返回灰度深度画面；更换正确模型并附带原RGB视频时，背景恢复彩色但仍保留原人物。仅看接口成功、MP4存在，不能判定人物替换有效。

## 根因与修正

1. 原 `build_prompt` 无论模式都选择 `minimax_h3_fl2va_pruned_int8_convrot.safetensors`。FL2VA与Ref2VA是不同训练权重，仅换成 `MiniMaxH3ReferenceToVideo` 节点不够。现以 `req.mode` 区分权重；多参考采用 `minimax_h3_ref2va_pruned_int8_convrot.safetensors`，首尾帧仍使用FL2VA。不能把FL2VA的Turbo适配器自动套到Ref2VA。
2. 直接把含原人物的RGB视频作为背景参考，会同时引入原人物身份。当前克隆只向H3传深度视频与目标人物图，源RGB仅由Qwen提取背景颜色和材质描述；Qwen也提取目标外观，忽略资产图静态姿势。
3. 生成模板明确人数、每个目标只出现一次、动作仅来自深度视频。局部人体裁切和站姿参考曾引入额外人物，需用真实产物检查，不能靠请求人数推断输出人数。
4. H3按17帧网格补齐长度。输出后对齐用户选中时长；验证视频轨帧数，而不是只读含AAC尾部的容器时长。

## 验证

- 双人有效样例 `382e6aec98804013883c9119a5dba332`：两位女性外观/衣着区分清晰，左右及弯腰/伸手动作对应，背景结构相近但细节重生成。
- 单人有效样例 `7f8762dc194e4b049cf59405349d65e9`：一位红外套女性复刻蹲姿，无额外人物。
- 对照与参数索引：`outputs/clone-validation/`。完整接入记录见 `开发任务/050-克隆中心交互演示.md`。
- 官方模型区分说明：https://huggingface.co/Comfy-Org/MiniMax-H3 ，工作流：https://github.com/Comfy-Org/workflow_templates/blob/main/templates/video_minimax_h3_r2v.json 。

这些是本机实际样例验证，不代表任意遮挡、多人物交叉或任意参考图都能完全保真。
