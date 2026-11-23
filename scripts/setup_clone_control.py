"""部署固定版本结构控制节点与经SHA256核验的权重。"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.clone_control_runtime import prepare_control

if __name__ == "__main__":
    print(prepare_control(ROOT))
    print("节点已部署；如ComfyUI已经运行，请重启本机生成服务加载节点。")
