"""独立进程运行视觉解析/超分，退出后回收模型和显存。"""

from __future__ import annotations

import base64
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def emit(percent, message, **extra):
    print(
        json.dumps(
            {"type": "progress", "percent": percent, "message": message, **extra},
            ensure_ascii=False,
        ),
        flush=True,
    )


def frames(source, folder):
    """FFmpeg变化帧加均匀补帧，限制图片尺寸和数量。"""
    folder.mkdir(parents=True, exist_ok=True)
    import cv2

    cap = cv2.VideoCapture(str(source))
    fps = cap.get(cv2.CAP_PROP_FPS)
    duration = cap.get(cv2.CAP_PROP_FRAME_COUNT) / fps
    # showinfo提供变化帧的原始时间戳。
    proc = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-i",
            str(source),
            "-vf",
            "select='gt(scene,0.18)',scale=640:-2,showinfo",
            "-fps_mode",
            "vfr",
            "-pix_fmt",
            "yuvj420p",
            "-frames:v",
            "6",
            "-y",
            str(folder / "scene-%02d.jpg"),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=FLAGS,
        timeout=90,
        check=True,
    )
    import re

    times = [float(x) for x in re.findall(r"pts_time:([\d.]+)", proc.stderr)]
    samples = [(t, p) for t, p in zip(times, sorted(folder.glob("scene-*.jpg")))]
    for i in range(6):
        t = max(0, min(duration - 1 / fps, duration * i / 5))
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, img = cap.read()
        if not ok:
            continue
        h, w = img.shape[:2]
        img = cv2.resize(
            img,
            (
                max(1, round(w * min(1, 640 / max(w, h)))),
                max(1, round(h * min(1, 640 / max(w, h)))),
            ),
        )
        p = folder / f"uniform-{i}.jpg"
        cv2.imwrite(str(p), img)
        samples.append((t, p))
    cap.release()
    samples.sort(key=lambda x: x[0])
    result = []
    for t, p in samples:
        if not result or t - result[-1][0] > 0.12:
            result.append((t, p))
        elif p.name.startswith("scene-") and not result[-1][1].name.startswith(
            "scene-"
        ):
            # 真正切镜时间优先，不能被邻近均匀采样帧覆盖。
            result[-1] = (t, p)
    if not result:
        raise ValueError("无法从裁切视频提取关键帧")
    return result


def request(url, body=None, timeout=120):
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def motion_description(parsed):
    """只接收运动/空间字段，阻止源人物外观覆盖目标身份。"""
    appearance = re.compile(
        r"\b(hair|haired|wear\w*|cloth\w*|shirt|jacket|jeans|dress|outfit|attire|blond\w*|brunette)\b",
        re.IGNORECASE,
    )
    pieces = []
    for person in parsed.get("people", []):
        fields = []
        for key in ("orientation", "screen_position", "pose", "gaze"):
            value = str(person.get(key, "")).strip()[:250]
            if value and not appearance.search(value):
                fields.append(f"{key}: {value}")
        if fields:
            pieces.append("Person: " + "; ".join(fields) + ".")
    # 稀疏静帧无法可靠推断运镜，Qwen也会误判全身/中景；画框与运镜由
    # 逐帧深度控制保留，不能让这些猜测覆盖空间条件。
    for key in ("environment",):
        value = str(parsed.get(key, "")).strip()[:700]
        if value and not appearance.search(value):
            pieces.append(f"{key}: {value}.")
    return " ".join(pieces)


def analyze(task):
    reference_mode = bool(task.get("reference_images"))
    motion_start = None
    if reference_mode:
        from PIL import Image, ImageOps

        samples = []
        for i, path in enumerate(task["reference_images"]):
            output = Path(task["directory"]) / f"appearance-{i}.jpg"
            with Image.open(path) as image:
                image = ImageOps.exif_transpose(image).convert("RGB")
                image.thumbnail((640, 640))
                image.save(output)
            samples.append((i, output))
        if task.get("scene_source"):
            import cv2

            cap = cv2.VideoCapture(task["scene_source"])
            ok, scene = cap.read()
            cap.release()
            if not ok:
                raise ValueError("无法读取背景参考帧")
            height, width = scene.shape[:2]
            scale = min(1, 640 / max(height, width))
            scene = cv2.resize(scene, (round(width * scale), round(height * scale)))
            scene_path = Path(task["directory"]) / "scene.jpg"
            cv2.imwrite(str(scene_path), scene)
            samples.append((len(samples), scene_path))
        if task.get("motion_source"):
            motion_start = len(samples)
            samples.extend(
                frames(
                    Path(task["motion_source"]),
                    Path(task["directory"]) / "motion-frames",
                )
            )
    else:
        samples = frames(Path(task["source"]), Path(task["directory"]) / "frames")
    emit(
        5,
        f"已准备 {len(samples)} 张{'人物参考图' if reference_mode else '变化/补充关键帧'}，正在加载 Qwen Q4",
    )
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    model = ROOT / "models/clone/qwen"
    cmd = [
        str(ROOT / "vendor/clone-llama/llama-server.exe"),
        "-m",
        str(model / "Qwen3-VL-4B-Q4_K_M.gguf"),
        "--mmproj",
        str(model / "mmproj.gguf"),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "-c",
        "4096",
        "-ngl",
        str(task.get("gpu_layers", 99)),
        "--parallel",
        "1",
        "--threads",
        "8",
        "--no-warmup",
    ]
    log = Path(task["directory"]) / "qwen-runtime.log"
    people = {}
    scene_description = ""
    observations = []
    motion_observations = []
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            cmd, stdout=output, stderr=subprocess.STDOUT, creationflags=FLAGS
        )
        try:
            url = f"http://127.0.0.1:{port}"
            for _ in range(180):
                if process.poll() is not None:
                    raise RuntimeError(
                        "Qwen运行程序退出："
                        + log.read_text(encoding="utf-8", errors="replace")[-1800:]
                    )
                try:
                    request(url + "/health", timeout=2)
                    break
                except (urllib.error.URLError, OSError, ValueError):
                    time.sleep(1)
            else:
                raise TimeoutError("Qwen加载超时")
            anchor = base64.b64encode(samples[0][1].read_bytes()).decode()
            for i, (timestamp, path) in enumerate(samples):
                emit(
                    round(10 + 80 * i / len(samples)),
                    f"正在解析人物参考图 {i + 1}/{len(samples)}"
                    if reference_mode
                    else f"Qwen正在解析第 {i + 1}/{len(samples)} 帧 · {timestamp:.2f}s",
                    frame=i + 1,
                    total_frames=len(samples),
                )
                prompt = (
                    'You analyze people in a video for motion transfer. Image 1 is the first frame, image 2 is the current frame. Return ONLY JSON: {"people":[{"id":1,"position":"left|center|right","description":"short stable appearance in English","action":"visible current action in English"}]}. Include all distinct visible real people, including partially occluded people; exclude reflections/posters. Keep IDs consistent by appearance, NEVER reassign an ID because someone moves left/right. New people get a new ID. If nobody is visible return an empty list. Known identities: '
                    + json.dumps(list(people.values()))
                )
                if reference_mode:
                    prompt = 'Describe the single main person in image 2 only, not image 1. Multiple views in a character sheet are the SAME person. Give a concrete English appearance description with hair, face, visible clothing colors, materials, garment types, neckline, whether fasteners/buttons are closed or open, sleeve length, build and shoes. Return ONLY JSON: {"people":[{"id":1,"position":"center","description":"appearance and clothing only in one sentence","action":""}]}. Do not describe pose, posture, standing, actions, background or composition. This is an identity and clothing description for a replacement character, not an action reference.'
                is_scene = (
                    reference_mode
                    and task.get("scene_source")
                    and i == len(task["reference_images"])
                )
                is_motion = motion_start is not None and i >= motion_start
                if is_scene:
                    prompt = 'Describe only the environment in image 2: background, props, their colors/materials, lighting and camera framing. Exclude all people and human appearance. Return ONLY JSON: {"people":[],"scene_description":"a detailed English environment description"}.'
                if is_motion:
                    prompt = 'Image 1 is the opening source-video frame, image 2 is the current source-video frame. Extract spatial and action facts from image 2. Return ONLY JSON: {"people":[{"orientation":"front, back or side relative to camera","screen_position":"left, center or right","framing":"close, medium or full-body","pose":"limb positions and action only","gaze":"gaze direction only"}],"environment":"environment, props, colors and spatial relationships; exclude people","camera":"supported framing or viewpoint changes only"}. NEVER include hair, face, identity, clothing, garment or appearance descriptions in ANY field. All people will have new identities. When both images are the same do not infer a stationary camera or absence of motion. Describe only visible facts.'
                image = base64.b64encode(path.read_bytes()).decode()
                body = {
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {
                                    "type": "image_url",
                                    "image_url": {
                                        "url": "data:image/jpeg;base64,"
                                        + (
                                            base64.b64encode(
                                                samples[motion_start][1].read_bytes()
                                            ).decode()
                                            if is_motion
                                            else anchor
                                        )
                                    },
                                },
                                {
                                    "type": "image_url",
                                    "image_url": {
                                        "url": "data:image/jpeg;base64," + image
                                    },
                                },
                            ],
                        }
                    ],
                    "temperature": 0,
                    "max_tokens": 900,
                    "response_format": {"type": "json_object"},
                }
                result = request(url + "/v1/chat/completions", body, timeout=240)
                text = result["choices"][0]["message"]["content"]
                parsed = json.loads(text[text.index("{") : text.rindex("}") + 1])
                if is_motion:
                    description = motion_description(parsed)
                    if not description:
                        raise ValueError("源视频构图解析没有返回有效描述")
                    motion_observations.append(
                        {
                            "time": timestamp,
                            "description": description[:1400],
                            "cut": path.name.startswith("scene-"),
                        }
                    )
                    continue
                if is_scene:
                    scene_description = str(parsed.get("scene_description", ""))[:1500]
                    if not scene_description:
                        raise ValueError("背景解析没有返回场景描述")
                    emit(90, "背景材质与颜色已解析")
                    continue
                found = parsed.get("people")
                if not isinstance(found, list):
                    raise TypeError("Qwen返回的人物列表格式错误")
                for person in found:
                    pid = i + 1 if reference_mode else int(person["id"])
                    if not 1 <= pid <= 9 or person.get("position") not in {
                        "left",
                        "center",
                        "right",
                    }:
                        raise ValueError("Qwen返回人物编号或空间位置无效，请重试解析")
                    person["id"] = pid
                    if pid not in people:
                        people[pid] = {**person, "first_seen": timestamp}
                observations.append({"time": timestamp, "people": found})
                emit(
                    round(10 + 80 * (i + 1) / len(samples)),
                    f"已解析 {i + 1}/{len(samples)} 帧，累计发现 {len(people)} 位人物",
                    frame=i + 1,
                    total_frames=len(samples),
                )
        finally:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    if not people:
        raise ValueError("选中区间没有识别到人物，请调整区间或切换单人模式")
    return {
        "people": list(people.values()),
        "frames": observations,
        "model": "Qwen3-VL-4B Q4_K_M",
        "needs_review": True,
        "scene_description": scene_description,
        "motion_observations": motion_observations,
    }


def upscale(task):
    import cv2
    import numpy as np
    import torch
    from spandrel import ModelLoader

    device = "cuda" if torch.cuda.is_available() else "cpu"
    if device == "cuda":
        torch.cuda.reset_peak_memory_stats()
    model = (
        ModelLoader()
        .load_from_file(str(ROOT / "models/clone/upscale/RealESRGAN_x2plus.pth"))
        .to(device)
        .eval()
    )
    if device == "cuda":
        model.half()
    cap = cv2.VideoCapture(task["source"])
    fps = cap.get(cv2.CAP_PROP_FPS)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    output = Path(task["output"])
    output.parent.mkdir(parents=True, exist_ok=True)
    silent = output.with_name(output.stem + "-silent.mp4")
    encoder = subprocess.Popen(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{w * 2}x{h * 2}",
            "-r",
            str(fps),
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            str(silent),
        ],
        stdin=subprocess.PIPE,
        creationflags=FLAGS,
    )
    count = 0
    tile = 128
    pad = 16
    try:
        while True:
            ok, img = cap.read()
            if not ok:
                break
            rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            result = np.zeros((h * 2, w * 2, 3), dtype=np.uint8)
            for y in range(0, h, tile):
                for x in range(0, w, tile):
                    x0 = max(0, x - pad)
                    y0 = max(0, y - pad)
                    x1 = min(w, x + tile + pad)
                    y1 = min(h, y + tile + pad)
                    tensor = (
                        torch.from_numpy(rgb[y0:y1, x0:x1].copy())
                        .permute(2, 0, 1)
                        .unsqueeze(0)
                        .to(
                            device=device,
                            dtype=torch.float16 if device == "cuda" else torch.float32,
                        )
                        / 255
                    )
                    with torch.inference_mode():
                        up = (
                            model(tensor)[0]
                            .float()
                            .clamp(0, 1)
                            .permute(1, 2, 0)
                            .cpu()
                            .numpy()
                        )
                    ex = min(w, x + tile)
                    ey = min(h, y + tile)
                    result[y * 2 : ey * 2, x * 2 : ex * 2] = (
                        (
                            up[
                                (y - y0) * 2 : (ey - y0) * 2,
                                (x - x0) * 2 : (ex - x0) * 2,
                            ]
                            * 255
                        )
                        .round()
                        .astype(np.uint8)
                    )
            encoder.stdin.write(result.tobytes())
            count += 1
            emit(
                min(98, round(count / max(1, total) * 98)),
                f"超分 {count}/{total} 帧 · Real-ESRGAN 2× · 128px分块",
                frame=count,
                total_frames=total,
            )
        encoder.stdin.close()
        if encoder.wait(timeout=120) != 0:
            raise RuntimeError("超分编码失败")
        if not count:
            raise ValueError("生成视频没有可读取帧")
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(silent),
                "-i",
                task["source"],
                "-map",
                "0:v",
                "-map",
                "1:a?",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
                str(output),
            ],
            check=True,
            timeout=120,
            creationflags=FLAGS,
        )
        silent.unlink(missing_ok=True)
        return {
            "output": str(output),
            "frames": count,
            "width": w * 2,
            "height": h * 2,
            "device": device,
            "peak_allocated_bytes": torch.cuda.max_memory_allocated()
            if device == "cuda"
            else 0,
            "peak_reserved_bytes": torch.cuda.max_memory_reserved()
            if device == "cuda"
            else 0,
        }
    finally:
        cap.release()
        if encoder.poll() is None:
            encoder.kill()
            encoder.wait()


if __name__ == "__main__":
    try:
        task = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
        result = analyze(task) if sys.argv[1] == "analyze" else upscale(task)
        print(
            json.dumps({"type": "result", "result": result}, ensure_ascii=False),
            flush=True,
        )
    except Exception as exc:
        print(
            json.dumps({"type": "error", "error": str(exc)}, ensure_ascii=False),
            flush=True,
        )
        raise
