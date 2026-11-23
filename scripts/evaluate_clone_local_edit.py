"""量化局部编辑的非目标变化；区域合成为独立验证产物，不冒充H3原生输出。"""

import json
import subprocess
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/clone-local-edit"


def read_video(path, count=48):
    cap = cv2.VideoCapture(str(path))
    frames = []
    while len(frames) < count:
        ok, frame = cap.read()
        if not ok:
            break
        frames.append(frame)
    cap.release()
    if len(frames) != count:
        raise ValueError(f"{path.name}帧数不足：{len(frames)}/{count}")
    return np.stack(frames)


def stats(source, result, mask):
    difference = np.abs(source.astype(np.int16) - result.astype(np.int16))
    selected = difference[mask]
    if not len(selected):
        raise ValueError("没有可比较区域")
    pixels = selected.max(axis=-1)
    return {
        "mae_0_255": round(float(selected.mean()), 4),
        "max_error": int(selected.max()),
        "changed_pixels_percent": round(float((pixels > 0).mean() * 100), 4),
        "pixels_over_4_percent": round(float((pixels > 4).mean() * 100), 4),
        "pixel_count": len(pixels),
    }


def encode_master(path, frames):
    h, w = frames.shape[1:3]
    p = subprocess.Popen(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pixel_format",
            "bgr24",
            "-video_size",
            f"{w}x{h}",
            "-framerate",
            "24",
            "-i",
            "-",
            "-c:v",
            "ffv1",
            "-level",
            "3",
            "-pix_fmt",
            "bgr0",
            str(path),
        ],
        stdin=subprocess.PIPE,
    )
    try:
        for frame in frames:
            p.stdin.write(frame.tobytes())
        p.stdin.close()
        if p.wait() != 0:
            raise RuntimeError("无损母版编码失败")
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()


def main():
    source = read_video(OUT / "source.mp4")
    n, h, w, _ = source.shape
    person_roi = np.zeros((n, h, w), dtype=bool)
    person_roi[:, 70:, 430:] = True
    prop_roi = np.zeros((n, h, w), dtype=bool)
    prop_roi[:, 140:, 8:185] = True
    background = np.zeros_like(person_roi)
    background[:, :70, :] = True
    background[:, 70:, 190:430] = True
    left = np.zeros_like(person_roi)
    left[:, 155:, :62] = True
    both = left.copy()
    both[:, 85:, 465:] = True
    control = OUT / "codec-control.mp4"
    if not control.exists():
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(OUT / "source.mp4"),
                "-an",
                "-c:v",
                "libx264",
                "-crf",
                "18",
                "-pix_fmt",
                "yuv420p",
                str(control),
            ],
            check=True,
        )
    report = {
        "comparison": "前48帧逐帧比较，不做时空配准；背景使用本例人工保守区域；人物框含周围少量背景",
        "source": "source.mp4",
        "size": [w, h],
        "frames": n,
        "codec_control": stats(source, read_video(control), background),
        "trials": {},
    }
    for name in ["person-portrait", "person-professional", "prop-rgb-reference"]:
        path = OUT / (name + ".mp4")
        if not path.exists():
            continue
        result = read_video(path)
        if result.shape != source.shape:
            raise ValueError("视频分辨率不一致")
        roi = prop_roi if name.startswith("prop") else person_roi
        report["trials"][name] = {
            "outside_target_roi": stats(source, result, ~roi),
            "background_control_region": stats(source, result, background & ~roi),
            "untarget_person_boxes_with_context": stats(
                source, result, both if name.startswith("prop") else left
            ),
        }
        cv2.imwrite(
            str(OUT / (name + "-comparison.jpg")),
            np.concatenate([source[12], result[12]], axis=1),
        )
    (OUT / "metrics.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
