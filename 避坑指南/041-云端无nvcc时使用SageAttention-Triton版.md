# 云端只有 CUDA 运行库、没有 nvcc 时使用 SageAttention Triton 版

## 现象

云端 `nvidia-smi` 和 PyTorch 都显示 CUDA 13.0 可用，但执行：

```bash
nvcc --version
```

返回 `nvcc: command not found`。此时直接安装 SageAttention 2.2.0 会在构建 CUDA 扩展阶段失败。

## 原因

- NVIDIA 驱动提供 CUDA 运行兼容性，PyTorch wheel 也自带运行所需库，但二者都不等于完整 CUDA Toolkit。
- SageAttention 2.2.0 的高性能 CUDA 后端需要 `nvcc` 和匹配的 CUDA 开发头文件从源码编译。
- 优云智算当前 H3 镜像是运行环境，不包含完整编译工具链。

## 本次解决方式

- 保持 `torch==2.13.0+cu130` 与 `triton==3.7.1` 不变。
- 安装官方 `sageattention==1.0.6` 纯 Triton 实现。
- 安装 KJNodes 后使用 `PathchSageAttentionKJ` 的 `auto` 模式。
- 先做独立 GPU kernel 测试，再做一次最小 H3 真实生成，不能只以模块导入成功作为验收。

## 验证结果

```text
GPU: RTX 4090, SM89
SageAttention kernel: float16，有限值输出
ComfyUI object_info: PathchSageAttentionKJ=true
ComfyUI log: Using sage attention mode: auto
真实 H3 生成: done
```

## 后续升级原则

只有当镜像提供匹配 PyTorch CUDA 版本的 `nvcc`，或取得可信的匹配预编译 wheel 时，才评估升级 2.2.0。升级必须保留当前 pip freeze 和 custom_nodes 回滚点，并用相同 H3 输入做稳定性与速度 A/B 测试。
