# Qwen-Image 2.1 官方提示词改写规范

来源：https://github.com/QwenLM/Qwen-Image-2.1/tree/ab96caa944157ca28a4f36b695c3047549f48f98/prompt_rewrite

两个system_prompt文本逐字保留官方版本，使用Qwen Research License，见相邻LICENSE。应用复用已配置AI助手执行这些规则，不声称使用官方微调PE权重。

文生图输出rewritten_prompt/wh_ratio；编辑增加ratio_follow并按原顺序使用<image1>等引用。应用把用户选择的画幅作为明确约束，保留原始需求与实际生成文本。文本助手不推测未收到的视觉细节；透明背景采用官方README的RGBA前后缀，现有透明PNG后处理机制保留。
