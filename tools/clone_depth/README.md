# 复用的 SHIYIN 深度工作进程

worker/main.py、models.py、depth_controls.py 原样复制自用户授权的 `E:/APP/SHIYIN-AI/tools/video-depth-lab/worker/`（2026-09-22）。克隆中心通过命令行及JSON行事件调用，不另写深度算法。

VDA代码位于 `third_party/video-depth-anything`，保留上游Apache-2.0许可证及源码头。Small模型、PPHumanSeg和Qwen/超分权重分别存储于被Git忽略的 `models/clone/`；运行时位于 `vendor/clone-llama/`。

部署脚本：`scripts/setup_clone_runtime.py`。运行进程使用项目Python及独立环境变量定位源码、权重。每次处理结束进程退出，模型缓存不会常驻GPU。
