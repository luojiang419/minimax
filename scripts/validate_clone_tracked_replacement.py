"""复用已保存的真实区域任务，验证跟踪式局部人物替换。"""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.clone_aux_runtime import TRACKING_MODEL_NAME, prepare_auxiliary
from app.clone_depth_runtime import find_tool
from app.clone_region import (
    align_region_result,
    encode_video,
    neutralize,
    read_video,
    validate_regions,
)
from app.clone_region_worker import (
    extract_tracking_masks,
    tracking_quality_warnings,
    validate_tracking_stats,
)

SOURCE_TASK = ROOT / "outputs/clone-identity-experience/region-integration/crop-visible/tasks/70743a6006384eed9397a516d2b110d5"
GENERATED = ROOT / "outputs/web/本地H3-235-LWai-20261013-115043.mp4"
OLD_RESULT = ROOT / "outputs/web/本地H3-235-LWai-20261013-115043-region.mp4"
SOURCE_AUDIO = ROOT / "outputs/clone/877fd7985ca24d7899368d3868a3794e/source.mp4"
OUT = ROOT / "outputs/clone-tracked-person-validation"


def report(percent, message):
    print(f"{percent:3d}% {message}", flush=True)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tracking_runtime = prepare_auxiliary(ROOT, tracking=True, emit=report)
    sys.path.insert(0, tracking_runtime["tracking_python"])
    sam2 = importlib.import_module("sam2")
    request = json.loads((SOURCE_TASK / "task.json").read_text(encoding="utf-8"))["request"]
    regions = validate_regions(
        [{**region, "fill": "track"} for region in request["regions"]],
        request["end"] - request["start"],
    )
    source = read_video(SOURCE_TASK / "clip.mp4", (512, 384))
    generated = read_video(GENERATED, (512, 384))
    old = read_video(OLD_RESULT, (512, 384))
    model = ROOT / "models/clone" / TRACKING_MODEL_NAME

    source_masks = extract_tracking_masks(source, regions, OUT, model, report)
    _, _, source_stats = neutralize(source, source_masks, regions)
    _, initial_plan = align_region_result(source, generated, regions)
    mapped_generated = generated[np.asarray(initial_plan["mapping"])]
    generated_masks = extract_tracking_masks(mapped_generated, regions, OUT, model, report)
    _, _, generated_stats = neutralize(mapped_generated, generated_masks, regions)
    gate_errors = []
    for label, stats in (("source", source_stats), ("generated", generated_stats)):
        try:
            validate_tracking_stats(stats, strict_area=label == "source")
        except RuntimeError as error:
            gate_errors.append({"side": label, "error": str(error)})
    quality_warnings = tracking_quality_warnings(generated_stats)

    result, plan = align_region_result(
        source, generated, regions, source_masks, generated_masks, generated_masks_mapped=True
    )
    effective = plan.pop("effective_masks")
    np.savez_compressed(
        OUT / "tracked-masks.npz",
        source_masks=source_masks,
        generated_masks=generated_masks,
        effective_masks=effective,
    )
    silent = OUT / "result-silent.mp4"
    encode_video(result, silent, find_tool(ROOT, "ffmpeg"))
    subprocess.run(
        [
            find_tool(ROOT, "ffmpeg"), "-v", "error", "-y", "-i", str(silent),
            "-i", str(SOURCE_AUDIO), "-map", "0:v:0", "-map", "1:a:0?", "-t", "2",
            "-c:v", "copy", "-c:a", "aac", "-movflags", "+faststart", str(OUT / "result.mp4"),
        ],
        check=True,
    )

    frames = [5, 12, 18, 34, 46]
    rows = [np.concatenate([source[index], old[index], generated[index], result[index]], axis=1) for index in frames]
    comparison = cv2.cvtColor(np.concatenate(rows, axis=0), cv2.COLOR_RGB2BGR)
    cv2.imwrite(str(OUT / "comparison.jpg"), comparison, [cv2.IMWRITE_JPEG_QUALITY, 94])

    outside = effective == 0
    in_memory_error = np.abs(result.astype(np.int16) - source.astype(np.int16))
    metrics = {
        "schema": "clone.tracked-replacement-validation/v1",
        "tracking_runtime": str(Path(sam2.__file__).resolve()),
        "source_frames": len(source),
        "generated_frames": len(generated),
        "source_tracking": source_stats,
        "generated_tracking": generated_stats,
        "production_gate": "rejected" if gate_errors else "accepted_with_warning" if quality_warnings else "accepted",
        "gate_errors": gate_errors,
        "quality_warnings": quality_warnings,
        "alignment": plan,
        "outside_mask_source_max_error": int(in_memory_error[outside].max()),
        "comparison_columns": ["source", "old_full_frame_alignment", "raw_h3", "tracked_composite"],
        "comparison_frames": frames,
        "identity_assessment": "manual_visual_required",
    }
    (OUT / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(metrics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
