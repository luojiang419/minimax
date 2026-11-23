# MiniMax H3 ARM 兼容修复包 1.0.0

用于 **Windows on ARM（ARM64）** 上运行 MiniMax H3 工作台的快速修复与自检。工作台随包运行时是 win_amd64（Python 3.12 / PyTorch 2.11 + cu128 / cuDNN 9.19 / SageAttention），在 ARM 主机上由系统 x64 模拟执行；本包解决这套组合在该机器上的已知崩溃与启动问题。

## 一键修复

双击 `MiniMax-H3-ARM-Compat-1.0.0-Setup.exe`（默认安装目录 `D:\MiniMax H3`）。

它会依次执行：

1. 停止该安装目录下旧的工作台服务与 ComfyUI；
2. 清理残留的临时安装目录、下载分片、锁文件和字节码缓存；
3. 备份并写入 ARM 兼容补丁文件（重复执行会跳过已就绪文件）；
4. 检查并补齐 `gguf`（离线环境可忽略，不影响 H3 视频）；
5. 启动工作台服务；
6. 执行最小视频生成验证（608×352、1 秒、4 步），失败会自动重启后端重试，最多 3 次。

报告与日志：`<安装目录>\outputs\arm-compat\report-*.txt`（修复结果）、`check-*.txt`（检查结果）、`validate-*.log`（最小生成过程）和 `apply-*.json`（逐文件处理记录）。

## 常用参数

| 参数 | 作用 |
|---|---|
| `-Check` | 只检查环境与补丁状态，不修改文件；需要修复时退出码 2 |
| `-VerifyOnly` | 不应用补丁，只启动服务并跑最小生成验证 |
| `-Attempts 5` | 验证最多尝试次数（默认 3） |
| `-Root "E:\MiniMax H3"` | 指定安装目录 |
| `-NoVerify` | 只修复、不跑生成验证 |
| `-SkipDependencies` | 跳过 gguf 检查 |
| `-Rollback "<备份目录>"` | 回滚到修复前的文件 |
| `-Force` | 安装版本与补丁目标版本不一致时仍强制覆盖 |

示例：

```powershell
# 只检查
& ".\MiniMax-H3-ARM-Compat-1.0.0-Setup.exe" -Check

# 指定目录并重试 5 次
& ".\MiniMax-H3-ARM-Compat-1.0.0-Setup.exe" -Root "E:\MiniMax H3" -Attempts 5
```

没有 EXE 或想手工执行时，解压源码包后：

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\repair.ps1 -Check
powershell -ExecutionPolicy Bypass -File .\tools\repair.ps1 -VerifyOnly
```

## 独立执行最小验证

修复包之外也可以随时验证链路：

```powershell
D:\MiniMax H3\runtime\python\python.exe D:\MiniMax H3\scripts\validate_h3_minimal_generation.py --seed 42
```

成功时输出：

```json
{"status": "ok", "mode": "standard", "backend": "http://127.0.0.1:8188",
 "video": "...\\outputs\\comfy\\video\\MiniMax_H3_0000x_.mp4",
 "bytes": 283405, "duration": 1.625}
```

## 修复内容

见 [PATCH.md](PATCH.md)：7 个已知故障点、对应代码改动与验证证据。

## 源码包

`MiniMax-H3-ARM-Compat-1.0.0-Source.zip` 包含补丁后的完整源文件、清单（含每个文件的 SHA-256）、打补丁/修复工具、启动器源码与构建脚本：

```powershell
python scripts\build_arm_package.py --root <工作台源码/安装目录> --out dist\h3-arm-compat-1.0.0
```

## 限制

- 补丁针对 **0.4.182 / ComfyUI 0.33.4** 这套已验证快照；应用版本不一致时默认拒绝覆盖（可用 `-Force`），升级后建议重新构建。
- 仍然是 x64 模拟运行，性能不会变成原生 ARM；包内没有 win-arm64 的 PyTorch/CUDA 轮子。
- 该机器的显卡是 sm_121，随包 SageAttention 没有对应内核：有效加速方案会自动降级（`sage_attention → standard`，`turbo_8step_sage → turbo_8step`）。
- ARM 主机上会保留已安装的后端快照，跳过自动下载 4 GB 的 win_amd64 后端包。
