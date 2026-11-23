# 独立Comfy节点必须绑定工作台模型映射目录

表现：公共模型已经挂载，工作流资源显示齐全，但选择预设生成时提示缺少 `external/<token>/模型文件`；不选择预设的基础生成可能仍正常。

根因：API把绝对模型路径登记到工作台的 `outputs/runtime/external-model-registry.json`，Comfy插件却未收到 `MINIMAX_PROJECT_ROOT`。插件的旧路径推断适用于项目内vendor/ComfyUI，独立部署在同级目录的Comfy会推断到错误根目录，导致object_info没有这些别名。这不是权重缺失，不应重复下载几十GB模型。

解决：算力节点run_service在选择运行环境和启动API/Comfy前，把MINIMAX_PROJECT_ROOT绑定为当前应用根目录。冷启动验证时去掉临时私有环境覆盖，确保新启动入口本身足够恢复，不能只靠当前进程或手工配置偶然生效。

验证：API和Comfy启动入口各有回归，证明运行环境选择及exec时都收到正确根目录。云端移除临时覆盖后再次启动，UNET/CLIP/VAE的7项登记别名全部出现在object_info；预设Qwen文本/参考图及H3自定义高级参数均真实生成成功。过程与凭据见任务263和registry-verification.json。
