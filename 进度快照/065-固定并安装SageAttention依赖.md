# 065 - 固定并安装 SageAttention 依赖

生成时间：2026-08-08 09:26:57

## 已完成内容

- 安装并固定 KJNodes 提交 `092ddd7353ecd6ceb31430a79118567f7b97f494`。
- 安装 `sageattention 2.2.0+cu128torch2.10.0andhigher.post6`。
- 安装与 PyTorch 2.11 匹配的 `triton-windows 3.6.0.post26`。
- `scripts/prepare_env.ps1` 已具备固定版本的可复现安装流程，并在直连失败时仅对下载使用 `127.0.0.1:7890`。
- 新增 `避坑指南/033-SageAttention在Windows需要Triton且GitHub下载需回退.md`。

## 当前模块和修改文件

- 当前模块：SageAttention 依赖与环境准备。
- 修改：`scripts/prepare_env.ps1`。
- 新增：`vendor/ComfyUI/custom_nodes/ComfyUI-KJNodes/`。
- 新增：`避坑指南/033-SageAttention在Windows需要Triton且GitHub下载需回退.md`。

## 代码前后对比 / Diff

修改前：

```powershell
& $Python -m pip install --force-reinstall torch torchvision torchaudio --index-url "https://download.pytorch.org/whl/cu128"
```

修改后：

```powershell
$KJNodesCommit = "092ddd7353ecd6ceb31430a79118567f7b97f494"
$TritonWheelName = "triton_windows-3.6.0.post26-cp312-cp312-win_amd64.whl"
$SageAttentionWheelName = "sageattention-2.2.0+cu128torch2.10.0andhigher.post6-cp310-abi3-win_amd64.whl"

Download-File -Uri $TritonWheelUri -OutFile $TritonWheel
Download-File -Uri $SageAttentionWheelUri -OutFile $SageAttentionWheel
& $Python -m pip install $TritonWheel $SageAttentionWheel
```

## 验证命令与结果

```text
import triton, sageattention, torch
triton 3.6.0
torch 2.11.0+cu128 / CUDA 12.8
GPU NVIDIA GeForce RTX 4070 Ti SUPER / capability (8, 9)
pip check: No broken requirements found.
PowerShell Parser: scripts/prepare_env.ps1 无语法错误。
```

## 待办清单

- [ ] 动态 H3 工作流按开关注入 `PathchSageAttentionKJ`。
- [ ] Python 读取控制面板持久化配置并检查节点能力。
- [ ] 控制面板设置页新增 SageAttention 开关。
- [ ] 增加“打开画布”和可视化工作流。
- [ ] 版本递增、构建、运行验证、备份和缓存清理。

## 下一步

实现 Python 配置读取、工作流开关注入及自动化测试。

## 已知避坑和恢复说明

- 仅安装 SageAttention wheel 会因缺少 Triton 而导入失败。
- Git/pip 经本机代理访问部分 TLS 地址可能中断，固定文件优先使用 `curl` 与清华 PyPI 镜像。
- 当前服务尚未重启，正在运行的 ComfyUI 进程还没有加载新 custom node；待全部模块完成后统一重启。
