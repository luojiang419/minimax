"""比较同源深度数组，并从既有视频抽取质量对照图（不修改输入）。"""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageOps


def main():
    parser = argparse.ArgumentParser()
    for name in ("reference", "candidate", "source", "before", "after", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with np.load(args.reference) as reference, np.load(args.candidate) as candidate:
        a, b = reference["depths"], candidate["depths"]
        if a.shape != b.shape:
            raise ValueError(f"同源对照尺寸不一致：{a.shape} != {b.shape}")
        report = {"shape": list(a.shape), "exact_equal": bool(np.array_equal(a, b)),
                  "max_absolute_error": max(float(np.max(np.abs(x.astype(np.float32) - y.astype(np.float32)))) for x, y in zip(a, b))}
    sheet = Image.new("RGB", (900, 1290), "#202020")
    draw = ImageDraw.Draw(sheet)
    videos = [("Source", args.source), ("Before: automatic mask", args.before), ("After: Small full depth", args.after)]
    for column, (label, path) in enumerate(videos):
        capture = cv2.VideoCapture(str(path))
        try:
            for row, seconds in enumerate([0.5, 1.0, 2.0]):
                capture.set(cv2.CAP_PROP_POS_MSEC, seconds * 1000)
                ok, frame = capture.read()
                if not ok:
                    raise ValueError(f"无法读取 {path} 的 {seconds}s 帧")
                picture = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                picture = ImageOps.contain(picture, (292, 394))
                sheet.paste(picture, (column * 300 + (300 - picture.width) // 2, row * 430 + 30))
                draw.text((column * 300 + 8, row * 430 + 8), f"{label} / {seconds}s", fill="white")
        finally:
            capture.release()
    sheet.save(args.output / "comparison.jpg", quality=92)
    (args.output / "comparison.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))
    if not report["exact_equal"]:
        raise SystemExit("同源输出不一致，请检查模型和预处理配置")


if __name__ == "__main__":
    main()
