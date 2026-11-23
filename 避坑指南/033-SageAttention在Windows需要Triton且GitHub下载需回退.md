# SageAttention 在 Windows 需要 Triton 且 GitHub 下载需回退

## 现象

1. `sageattention` wheel 安装成功，但执行 `import sageattention` 报错：

```text
ModuleNotFoundError: No module named 'triton'
```

2. 通过 Git 拉取 KJNodes 或让 pip 经本机代理访问 GitHub/PyPI 时，可能出现：

```text
schannel: failed to receive handshake
SSL: UNEXPECTED_EOF_WHILE_READING
```

## 原因

- Windows 版 SageAttention 2.2.0 的模块导入仍会加载 Triton 量化实现，因此只安装 SageAttention wheel 不够。
- 当前项目使用 PyTorch 2.11，按 triton-windows 兼容表应搭配 Triton 3.6。
- 本机代理对 Git/pip 的部分 TLS 连接不稳定，但 `curl` 下载固定文件以及清华 PyPI 镜像可用。

## 本项目解决方式

- 固定安装 `triton-windows==3.6.0.post26`。
- 固定安装 `sageattention==2.2.0+cu128torch2.10.0andhigher.post6`。
- KJNodes 固定到提交 `092ddd7353ecd6ceb31430a79118567f7b97f494`，使用提交 ZIP 而不是浮动 `git pull`。
- `scripts/prepare_env.ps1` 的下载逻辑先直连，失败后仅对该下载使用 `127.0.0.1:7890` 代理。
- Triton wheel 从清华 PyPI 镜像下载，避免 `files.pythonhosted.org` 的代理握手问题。

## 验证

```powershell
.\.venv\Scripts\python.exe -c "import triton, sageattention, torch; print(triton.__version__, torch.__version__, torch.cuda.get_device_capability(0))"
.\.venv\Scripts\python.exe -m pip check
```

当前验证结果：Triton `3.6.0`、PyTorch `2.11.0+cu128`、RTX 4070 Ti SUPER `SM89`，依赖检查无损坏。
