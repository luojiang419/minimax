"""SAM2逐帧区域锁定验证。只生成验证产物，不改正式页面或冒充原生H3输出。"""

import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evaluate_clone_local_edit import encode_master, read_video, stats

from app.comfy_client import ComfyClient
from app.process_lock import InterProcessLock

OUT = ROOT / "outputs/clone-local-edit"


def segment(predictor, name, frames, objects):
    path = OUT / (name + "-sam2.npz")
    if path.exists():
        return dict(np.load(path))
    folder = OUT / (name + "-sam2-frames")
    folder.mkdir(exist_ok=True)
    for i, frame in enumerate(frames):
        cv2.imwrite(str(folder / f"{i:05d}.jpg"), frame)
    state = predictor.init_state(
        video_path=str(folder), offload_video_to_cpu=True, offload_state_to_cpu=True
    )
    result = {str(i): [] for i in objects}
    for id, (box, points, labels) in objects.items():
        predictor.add_new_points_or_box(
            inference_state=state,
            frame_idx=0,
            obj_id=id,
            box=np.array(box, dtype=np.float32),
            points=np.array(points, dtype=np.float32),
            labels=np.array(labels, dtype=np.int32),
        )
    for index, ids, masks in predictor.propagate_in_video(state):
        for i, id in enumerate(ids):
            result[str(id)].append((masks[i, 0] > 0).cpu().numpy())
    result = {k: np.stack(v) for k, v in result.items()}
    np.savez_compressed(path, **result)
    predictor.reset_state(state)
    return result


def main():
    import torch
    from sam2.build_sam import build_sam2_video_predictor

    deadline = time.monotonic() + 900
    while not all(
        (OUT / (name + ".mp4")).exists()
        for name in ["person-portrait", "person-professional", "prop-rgb-reference"]
    ):
        if time.monotonic() > deadline:
            raise TimeoutError("等待原生验证视频超时")
        time.sleep(2)
    source = read_video(OUT / "source.mp4")
    rows = []
    with InterProcessLock(ROOT / "outputs/runtime/clone-gpu.lock", 7200):
        client = ComfyClient()
        if client.probe()["ready"]:
            client.free_memory()
        torch.cuda.reset_peak_memory_stats()
        with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
            predictor = build_sam2_video_predictor(
                "configs/sam2.1/sam2.1_hiera_t.yaml",
                str(ROOT / "models/clone/sam2-validation/sam2.1_hiera_tiny.pt"),
                device="cuda",
                apply_postprocessing=False,
            )
            masks = segment(
                predictor,
                "source",
                source,
                {
                    1: (
                        [455, 80, 607, 351],
                        [[565, 190], [533, 275], [440, 190]],
                        [1, 1, 0],
                    ),
                    2: (
                        [0, 150, 55, 351],
                        [[10, 218], [23, 313], [59, 327]],
                        [1, 1, 0],
                    ),
                    3: (
                        [12, 145, 172, 351],
                        [[58, 331], [113, 241], [17, 306], [170, 235]],
                        [1, 1, 0, 0],
                    ),
                },
            )
            overlay = source[0].copy()
            for id, color in [
                ("1", [0, 0, 255]),
                ("2", [0, 255, 0]),
                ("3", [255, 120, 0]),
            ]:
                overlay[masks[id][0]] = (
                    0.4 * overlay[masks[id][0]] + 0.6 * np.array(color)
                ).astype(np.uint8)
            cv2.imwrite(str(OUT / "source-sam2-overlay.png"), overlay)
            for name in [
                "person-portrait",
                "person-professional",
                "prop-rgb-reference",
            ]:
                path = OUT / (name + ".mp4")
                if not path.exists():
                    continue
                video = read_video(path)
                prop = name.startswith("prop")
                target = segment(
                    predictor,
                    name,
                    video,
                    {
                        1: (
                            [18, 155, 180, 351],
                            [[87, 247], [55, 324], [12, 217], [195, 270]],
                            [1, 1, 0, 0],
                        )
                    }
                    if prop
                    else {
                        1: (
                            [420, 50, 607, 351],
                            [[550, 170], [544, 264], [410, 140]],
                            [1, 1, 0],
                        )
                    },
                )["1"]
                source_target = masks["3" if prop else "1"]
                protected = masks["1"] | masks["2"] if prop else masks["2"]
                alpha = []
                for i in range(len(source)):
                    edit = (source_target[i] | target[i]).astype(np.uint8) * 255
                    edit = cv2.dilate(edit, np.ones((3, 3), np.uint8))
                    edit = cv2.GaussianBlur(edit, (3, 3), 0)
                    edit[
                        cv2.dilate(
                            protected[i].astype(np.uint8), np.ones((3, 3), np.uint8)
                        )
                        > 0
                    ] = 0
                    alpha.append(edit)
                alpha = np.stack(alpha)
                a = alpha[:, :, :, None].astype(np.float32) / 255
                combined = np.rint(video * a + source * (1 - a)).astype(np.uint8)
                master = OUT / (name + "-sam2-locked.mkv")
                encode_master(master, combined)
                decoded = read_video(master)
                mask = alpha > 0
                row = {
                    "name": name,
                    "raw_non_edit": stats(source, video, ~mask),
                    "locked_non_edit": stats(source, decoded, ~mask),
                    "raw_protected_people": stats(source, video, protected),
                    "locked_protected_people": stats(source, decoded, protected),
                    "edit_coverage_percent": round(float(mask.mean() * 100), 2),
                    "scope": "首帧人工框点选择，SAM2逐帧传播，生成区域与源区域联合；需要检查边界及遮挡",
                }
                rows.append(row)
                np.savez_compressed(
                    OUT / (name + "-effective-masks.npz"),
                    mask=alpha,
                    protected=protected,
                )
                overlay = source[12].copy()
                overlay[mask[12]] = (
                    0.4 * overlay[mask[12]] + 0.6 * np.array([0, 70, 255])
                ).astype(np.uint8)
                cv2.imwrite(str(OUT / (name + "-sam2-mask.png")), overlay)
                cv2.imwrite(
                    str(OUT / (name + "-sam2-comparison.jpg")),
                    np.concatenate([source[12], video[12], decoded[12]], axis=1),
                )
                print(name, json.dumps(row, ensure_ascii=False), flush=True)
            metrics = {
                "method": "SAM2.1 Tiny区域锁定合成（非H3原生锁定）",
                "peak_reserved_bytes": torch.cuda.max_memory_reserved(),
                "trials": rows,
            }
            (OUT / "sam2-metrics.json").write_text(
                json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
            )


if __name__ == "__main__":
    main()
