[CODEX_LONG_TASK_CONTINUE_V3]

# 317 单进程多卡 ComfyUI

- 当前状态为 Linux 便携预览已交付。新装可显式选择线程模式，默认仍为独立进程。
- 下一步和 TODO 为租用同型号四张 A100，执行四卡 CUDA、开机恢复、标准 H3 生成和内存对照验收。
- 最近验证为 2026-11-20，WSL2 Ubuntu 24.04 无卡环境。已核对最终便携包并通过 CPU 实装、真实线程并发和调度验证。
- 分支为 `feat/threaded-comfy-workers`，制品源码提交为 `085bc297`，基线为 `704cc75d`。提交保存在本地。
- 阻塞为目前无 A100。B 服务器维持已部署的进程模式。

同一 Python 进程载入一次核验过的 ComfyUI 0.43.0。每个执行线程由 CUDA UUID 确定设备，使用独立的队列、历史、进度、取消标记、模型管理、缓存和输出。工作台保留现有的端口及 GPU 租约协议，优先使用空闲且就绪的卡。空闲槽释放模型时限定本槽状态。进程异常由原托管服务恢复，单个任务取消不会结束共享进程。

线程预览覆盖标准 H3 文本、首尾帧和图片参考图。准入范围以包内安装说明为准。safetensors 的原始文件页由操作系统共享，改写时使用私有页。模型对象、设备权重和推理缓存继续按槽管理。CPU 无卡实测不提供 A100 的吞吐、视频产量或内存降幅估算。

## 验证记录

- 98 项 Linux 依赖、更新、守护、GPU 池及工作流回归通过。
- WSL2 实装最终包后，托管服务已启用并处于运行状态。606 个应用载荷和依赖哈希通过，224 项 Web 资源与 B 的已留存 manifest 一致。模型目录通过链接接入，实际 CPU 超分输出 64×64。
- 私有 CPU 验证中，PID 10977 的四个槽同时执行 4x-UltraSharp，分别得到 96×96 结果。第五个任务经过已安装的工作台 GPU 池等待并在槽位释放后执行。交叉历史查询无结果，定向取消和空闲槽释放缓存未中断兄弟槽。未开放的节点返回 HTTP 422。
- 8 MiB 的 safetensors 夹具经原生读取函数映射两次，每条映射报告 8196 KiB 共享物理页，累计文件页 PSS 约 8 MiB。改写一条映射不影响另一条与原文件。
- 处理了 WSL 校时使 psutil 进程时间不一致的情况。线程模式使用 Linux 内核启动标识识别同一个 PID，已有进程模式的注册文件继续读取。

制品位于 `G:/app/minimax/outputs/threaded-gpu-317/MiniMax-H3-Linux-Portable-0.1.20-Threaded-Preview.tar.gz`，大小 260777685 字节，SHA-256 为 `86412e34e3f8176d9559d5a0e2bc7a64f556ce33e8075ce00edab060a6a388cf`。WSL 工作台从 Windows 访问 `http://127.0.0.1:17890/`。

## 实卡验收

1. 在四张相同 A100 的服务器用安装脚本指定 `--gpu-workers threads --model-dir /srv/minimax-models`。使用标准生成方案。
2. 运行 `sudo /opt/minimax-workbench/venv/bin/python /opt/minimax-workbench/deployment/check.py --expect-gpus 4`，核对共用 PID 和四个不同的 CUDA 设备序号。
3. 提交五条同规格标准 H3 任务。观察四卡并行、第五条等待，定向取消一条并检查其余输出。恢复供电或重启后重复核对设备与生成服务。
4. 用同模型、同输入和同配置对照 processes 与 threads 的峰值进程 PSS、GPU 显存和生成吞吐。
