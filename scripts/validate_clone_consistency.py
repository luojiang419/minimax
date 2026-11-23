"""使用已保存的失败任务素材进行可复现真实生成，保留任务标识。"""

import argparse
import json
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=20260923)
    parser.add_argument("--steps", type=int, default=20)
    args = parser.parse_args()
    old = json.loads(
        (ROOT / "outputs/clone/5db52c5c861f48fe81c63c28a40566f2/task.json").read_text(
            encoding="utf-8"
        )
    )
    request = old["request"]
    request.pop("prompt", None)
    request.update(
        auto_prompt=True, seed=str(args.seed), steps=args.steps, upscale=True
    )
    response = httpx.post(
        "http://127.0.0.1:7860/api/clone/tasks/generate", json=request, timeout=60
    )
    response.raise_for_status()
    print(json.dumps(response.json(), ensure_ascii=False))


if __name__ == "__main__":
    main()
