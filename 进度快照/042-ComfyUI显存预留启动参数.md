# 042-ComfyUI显存预留启动参数

生成时间：2026-08-06
当前模块：ComfyUI `--vram-headroom` 启动参数

## 已完成内容
- 确认当前 `vendor/ComfyUI/comfy/cli_args.py` 原生支持：
  - `--vram-headroom`
- `app/config.py` 新增：
  - `COMFY_VRAM_HEADROOM_GB`
  - 默认值：`1.0`
  - 可通过环境变量 `COMFY_VRAM_HEADROOM_GB` 覆盖
  - 小于 0 时归零，非法值回退默认值
- `app/comfy_client.py` 启动 ComfyUI 时追加：
  - `--vram-headroom 1`
- 当 `COMFY_VRAM_HEADROOM_GB=0` 时不追加该参数，保留关闭入口。

## 当前修改到哪个模块
- `app/config.py`
- `app/comfy_client.py`

## 代码前后对比

### `app/config.py`
修改前：
```python
HF_ENDPOINT = "https://hf-mirror.com"
PIP_INDEX_URL = "https://pypi.tuna.tsinghua.edu.cn/simple"
```

修改后：
```python
HF_ENDPOINT = "https://hf-mirror.com"
PIP_INDEX_URL = "https://pypi.tuna.tsinghua.edu.cn/simple"
COMFY_VRAM_HEADROOM_GB = max(0.0, _float_env("COMFY_VRAM_HEADROOM_GB", 1.0))
```

### `app/comfy_client.py`
修改前：
```python
command = [
    sys.executable,
    str(COMFY_DIR / "main.py"),
    "--listen",
    COMFY_HOST,
    "--port",
    str(COMFY_PORT),
    "--lowvram",
    "--disable-auto-launch",
    "--output-directory",
    str(COMFY_OUTPUT_DIR),
]
```

修改后：
```python
def _build_comfy_command() -> list[str]:
    command = [
        sys.executable,
        str(COMFY_DIR / "main.py"),
        "--listen",
        COMFY_HOST,
        "--port",
        str(COMFY_PORT),
        "--lowvram",
        "--disable-auto-launch",
        "--output-directory",
        str(COMFY_OUTPUT_DIR),
    ]
    if COMFY_VRAM_HEADROOM_GB > 0:
        command.extend(["--vram-headroom", _format_cli_float(COMFY_VRAM_HEADROOM_GB)])
    return command
```

## 验证结果
- Python 不写 pyc 的语法检查通过：
  - `.venv\Scripts\python.exe -B -c "...compile(...)"` 返回 `python syntax ok`
- 默认命令验证通过：
  - `COMFY_VRAM_HEADROOM_GB = 1.0`
  - 命令包含：`--vram-headroom 1`
- 环境变量覆盖验证通过：
  - `COMFY_VRAM_HEADROOM_GB=0.5` -> 命令参数值为 `0.5`
  - `COMFY_VRAM_HEADROOM_GB=0` -> 不追加 `--vram-headroom`

## 遇到的问题
- 初次修改时 `_float_env(...)` 写在常量使用之后，会导致导入时先用后定义。
- 已立即修正为先定义 helper，再声明 `COMFY_VRAM_HEADROOM_GB`。

## 待办清单（未完成）
- 全局验证：
  - Python/JS/Rust 再跑一轮；
  - 用新代码启动 Web 后端，验证 `/api/status`、`/api/resources`、`/api/preflight`、`/api/comfy/free`；
  - 如需实际验证 ComfyUI 启动命令，需要重启 8188 后端，注意节点耗时补丁同样需要重启后端才生效。
- 控制面板版本号目前仍是 `0.2.6`，若本轮打包发布，需要递增为 `0.2.7`。

## 下一步要做什么
- 进入全局收口验证。
- 检查是否需要更新控制面板版本并构建 release。

