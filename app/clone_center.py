"""克隆中心：不可变素材/任务快照、串行模型处理及既有H3队列衔接。"""

from __future__ import annotations

import copy
import json
import logging
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from .clone_depth_runtime import DEPTH_MODELS, find_tool, prepare_depth
from .config import (
    COMFY_DIR,
    COMFY_INPUT_DIR,
    OUTPUT_DIR,
    REFERENCE_DIFFUSION_MODEL,
    ROOT_DIR,
    WEB_OUTPUT_DIR,
)
from .h3_workflow import RESOLUTION_PRESETS
from .process_lock import InterProcessLock
from .worker_lifetime import WorkerLifetime

FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
GPU_LOCK = OUTPUT_DIR / "runtime/clone-gpu.lock"
CLONE_ROOT = OUTPUT_DIR / "clone"
FINAL = {"done", "error", "canceled"}
LOGGER = logging.getLogger(__name__)
CLONE_RESOLUTIONS = tuple(RESOLUTION_PRESETS)
DEFAULT_CLONE_SETTINGS = {
    "depth_mode": "portrait",
    "depth_model": "small",
    "resolution": "0.2MP 16:9 - 608x352",
    "upscale": True,
    "steps": 12,
    "seed": "",
}


def probe(path):
    result = subprocess.run(
        [
            find_tool(ROOT_DIR, "ffprobe") or "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height,avg_frame_rate,nb_frames:format=duration",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        creationflags=FLAGS,
        check=True,
    )
    data = json.loads(result.stdout)
    s = data["streams"][0]
    a, b = s["avg_frame_rate"].split("/")
    return {
        "width": int(s["width"]),
        "height": int(s["height"]),
        "fps": float(a) / float(b),
        "duration": float(data["format"]["duration"]),
    }


def validate_interval(start, end, duration):
    start, end = float(start), float(end)
    if (
        not all(math.isfinite(x) for x in (start, end, duration))
        or start < 0
        or end > duration + 0.02
        or not 2 <= end - start <= 15
    ):
        raise ValueError("请选择源视频内连续2–15秒的有效区间")
    return start, end


def prompt_for(
    people,
    duration,
    depth_mode,
    observations=None,
    scene_description="",
    motion_observations=None,
):
    definitions = []
    retention = []
    appearance = []
    picture = 1
    for i, p in enumerate(people, 1):
        tags = []
        for _ in p.get("prepared_images", p["images"]):
            tags.append(f"<Picture {picture}>")
            picture += 1
        definitions.append(
            f"<Subject {i}> is ONE character whose appearance and clothing are defined by {', '.join(tags)}. All assigned pictures and all views within them depict the SAME individual, never separate cast members. Use these views only for identity and clothing. Initial screen position: {p['position']}. Reference track: {p.get('track_id', i)}."
        )
        if p.get("description"):
            definitions[-1] += (
                " The target character is " + str(p["description"])[:600] + "."
            )
        retention.append(
            f"<Subject {i}>: fully_preserved — retain the identity, face, clothing and body proportions from the assigned reference pictures."
        )
        appearance.append(f"<Subject {i}> initially at screen {p['position']}")
    definitions.append(
        f"<Video 1> is the selected depth video, starting at 0.00 seconds and lasting {duration:.2f} seconds, providing movement timing and spatial structure."
    )
    retention.append(
        "<Video 1>: attribute_transfer — transfer tracked body motion, interactions, camera movement and temporal rhythm"
        + (
            " together with environment geometry."
            if depth_mode == "professional"
            else "; preserve screen positions, subject scale, framing, depth ordering and camera trajectory."
        )
    )
    if depth_mode == "professional":
        definitions.append(
            f"<Subject {len(people) + 1}> is the environment reconstructed from the depth geometry. Appearance: {scene_description or 'natural full-color materials and outdoor lighting appropriate to the scene'}."
        )
        retention.append(
            f"<Subject {len(people) + 1}>: attribute_transfer — retain the spatial layout and props from the depth geometry, and render the described natural colors and materials."
        )
    events = []
    mapping = {str(p.get("track_id", i)): i for i, p in enumerate(people, 1)}
    for f in observations or []:
        actions = [
            f"<Subject {mapping[str(p['id'])]}> {str(p.get('action', ''))[:240]}"
            for p in f.get("people", [])
            if str(p.get("id")) in mapping and p.get("action")
        ]
        if actions:
            events.append(
                f"At {float(f['time']):.2f} seconds, " + "; ".join(actions) + "."
            )
    detail = (
        f"[Shot 1] Begin at the exact opening composition of <Video 1>, with {', '.join(appearance)}. Map each character to the corresponding tracked person in <Video 1>. Throughout 0.00 to {duration:.2f} seconds, reproduce the visible body orientation, joint motion, weight shifts, physical contact and action timing of the assigned track. Maintain stable identity when people cross, overlap, leave or re-enter the frame; never swap identities merely because left and right positions change. Keep natural anatomy and coherent occlusion. Preserve every source cut at its original timestamp, including the new framing and pose after each cut. Match subject size and screen coordinates, camera trajectory and action rhythm at each corresponding time. "
        + (
            "Preserve the depth-defined scene geometry with plausible consistent surface appearance."
            if depth_mode == "professional"
            else "Transfer character motion into a coherent natural scene; do not treat the black depth background as visible scenery."
        )
        + " "
        + " ".join(events)
        + f" End in the final reference pose at {duration:.2f} seconds."
    )
    detail = (
        f"Show exactly {len(people)} person(s) per frame, following the shot structure of <Video 1>. Each target character appears once only. Do not show a comparison, collage, duplicate, extra bystander, or the standing reference-photo pose. Reference pictures supply appearance and clothing only; every pose and action comes from <Video 1>. "
        + detail
    )
    if depth_mode == "professional":
        detail += f" Throughout the shot, render <Subject {len(people) + 1}> in full natural color. <Video 1> is a structural guide, never a visible style reference. Do not output a depth map or grayscale background."
    if motion_observations:
        detail += "\nSource-aligned visual timeline (all people use their assigned target identity and clothing):\n"
        shot = 1
        for observation in motion_observations:
            seconds = float(observation["time"])
            if observation.get("cut"):
                shot += 1
                prefix = f"[Shot {shot}] At {int(seconds // 60):02d}:{seconds % 60:06.3f}, preserve the source cut. "
            else:
                prefix = f"At {seconds:.3f} seconds, "
            detail += prefix + observation["description"] + "\n"
    return "\n\n".join(
        [
            "subject_definitions\n" + "\n".join(definitions),
            f"summary\n[video editing] Completely replace every source person in <Video 1> with the {len(people)} target characters defined by the reference pictures. Render a full-color photorealistic {duration:.2f}-second video, never a grayscale visualization. The source provides motion only; faces, hair, physique and clothing must come exclusively from the assigned pictures.",
            "retention_analysis\n" + "\n".join(retention),
            "detailed_description\n" + detail,
            "overall_soundscape\nNatural ambient and physical movement sounds appropriate to the visible actions. No invented dialogue.",
            "non_diegetic_music\nN/A",
        ]
    )


class CloneManager:
    def __init__(self, jobs, archive, root=CLONE_ROOT):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.settings_path = (
            ROOT_DIR / "config/clone-settings.json"
            if self.root == CLONE_ROOT
            else self.root / "settings.json"
        )
        legacy_settings = self.root / "settings.json"
        if not self.settings_path.exists() and legacy_settings.is_file():
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(legacy_settings, self.settings_path)
        self.jobs = jobs
        self.archive = archive
        self.lock = threading.RLock()
        self.tasks = {}
        self.paused = False
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="clone")
        for path in self.root.glob("*/task.json"):
            try:
                item = json.loads(path.read_text(encoding="utf-8"))
                if item["status"] not in FINAL:
                    item.update(
                        status="error", message="服务重启，未完成任务已停止；可重新提交"
                    )
                    path.write_text(
                        json.dumps(item, ensure_ascii=False), encoding="utf-8"
                    )
                self.tasks[item["id"]] = item
            except (ValueError, KeyError, OSError):
                continue

    def folder(self, id):
        if not re.fullmatch(r"[a-f0-9]{32}", str(id)):
            raise ValueError("无效素材或任务编号")
        return self.root / id

    def asset(self, id, kind=None):
        path = self.folder(id) / "asset.json"
        if not path.is_file():
            raise ValueError("素材不存在，请重新上传")
        data = json.loads(path.read_text(encoding="utf-8"))
        if kind and data["kind"] != kind:
            raise ValueError("素材类型不匹配")
        return data

    def get(self, id):
        with self.lock:
            if id not in self.tasks:
                raise ValueError("任务不存在")
            return copy.deepcopy(self.tasks[id])

    def update(self, id, **data):
        with self.lock:
            item = self.tasks[id]
            if item["status"] == "canceled" and data.get("status") != "canceled":
                return
            item.update(data, updated_at=time.time())
            target = self.folder(id) / "task.json"
            temp = target.with_suffix(".tmp")
            temp.write_text(
                json.dumps(item, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            temp.replace(target)

    def canceled(self, id):
        return self.get(id)["status"] == "canceled"

    def submit(self, kind, payload):
        payload = copy.deepcopy(payload)
        if kind == "depth":
            a = self.asset(payload.get("source_id"), "video")
            validate_interval(payload.get("start"), payload.get("end"), a["duration"])
            if payload.get("depth_mode") not in ("portrait", "professional"):
                raise ValueError("深度模式无效")
            payload.setdefault("depth_model", "small")
            if payload["depth_model"] not in DEPTH_MODELS:
                raise ValueError("深度模型无效")
            if not isinstance(payload.get("remove_background", False), bool):
                raise ValueError("人物遮罩开关必须为布尔值")
            # 人像复刻是生成意图，不等于强制对深度图进行人物抠像。
            payload["remove_background"] = payload[
                "depth_mode"
            ] == "portrait" and payload.get("remove_background", False)
        elif kind == "analyze":
            d = self.get(payload.get("depth_id"))
            if d["kind"] != "depth" or d["status"] != "done":
                raise ValueError("请先完成深度视频提取")
        elif kind == "generate":
            self.validate_generation(payload)
        else:
            raise ValueError("不支持的任务")
        id = uuid4().hex
        self.folder(id).mkdir()
        with self.lock:
            self.tasks[id] = {
                "id": id,
                "kind": kind,
                "status": "queued",
                "percent": 0,
                "message": "等待执行",
                "created_at": time.time(),
                "request": payload,
            }
        self.update(id)
        self.executor.submit(self.run, id)
        return self.get(id)

    def validate_generation(self, p):
        d = self.get(p.get("depth_id"))
        if d["kind"] != "depth" or d["status"] != "done":
            raise ValueError("深度视频尚未准备完成")
        people = p.get("people")
        if not isinstance(people, list) or not 1 <= len(people) <= 9:
            raise ValueError("请配置1–9位人物")
        if sum(len(x.get("images", [])) for x in people) > 9:
            raise ValueError("H3最多支持9张参考图片")
        tracks = []
        for i, person in enumerate(people, 1):
            if person.get("position") not in (
                "left",
                "center",
                "right",
            ) or not person.get("images"):
                raise ValueError("每个人物需要空间位置和至少1张参考图")
            for aid in person["images"]:
                self.asset(aid, "image")
            tracks.append(int(person.get("track_id", i)))
        if len(set(tracks)) != len(tracks):
            raise ValueError("人物轨迹编号不能重复")
        observations = []
        if p.get("analysis_id"):
            analysis = self.get(p["analysis_id"])
            if (
                analysis["status"] != "done"
                or analysis["kind"] != "analyze"
                or analysis["request"]["depth_id"] != p["depth_id"]
            ):
                raise ValueError("人物解析与当前区间不匹配，请重新解析")
            observations = analysis["result"]["frames"]
        elif len(people) > 1:
            raise ValueError("多人复刻请先解析视频人数")
        p["auto_prompt"] = p.get("auto_prompt", not bool(p.get("prompt")))
        p["prompt"] = str(
            p.get("prompt")
            or prompt_for(
                people,
                d["result"]["duration"],
                d["request"]["depth_mode"],
                observations,
            )
        ).strip()
        if len(p["prompt"]) > 30000:
            raise ValueError("提示词过长")
        from .h3_workflow import sanitize_request

        sanitize_request(
            {
                "mode": "references",
                "prompt": p["prompt"],
                "duration": d["result"]["duration"],
                "resolution": p.get("resolution"),
                "steps": p.get("steps", 12),
                "seed": p.get("seed"),
                "reference_images": ["validation.png"],
            }
        )
        if (
            p.get("upscale")
            and not (ROOT_DIR / "models/clone/upscale/RealESRGAN_x2plus.pth").is_file()
        ):
            raise ValueError("超分模型未安装，请先安装或关闭超分")

    def run_command(self, id, command, env=None):
        lines = queue.Queue()
        tail = []
        result = None
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=FLAGS,
        )

        def read():
            for line in process.stdout:
                lines.put(line)
            lines.put(None)

        threading.Thread(target=read, daemon=True).start()
        deadline = time.monotonic() + 3600
        lifetime = None
        try:
            if process.poll() is None:
                try:
                    lifetime = WorkerLifetime(process.pid)
                except OSError:
                    if process.poll() is None:
                        raise
            while True:
                if self.canceled(id):
                    raise RuntimeError("任务已取消")
                if time.monotonic() > deadline:
                    raise TimeoutError("处理超时")
                try:
                    line = lines.get(timeout=0.2)
                except queue.Empty:
                    continue
                if line is None:
                    break
                tail.append(line)
                tail = tail[-30:]
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get("type") == "progress":
                    self.update(id, percent=event["percent"], message=event["message"])
                if event.get("type") == "result":
                    result = event["result"]
                if event.get("type") == "error":
                    raise RuntimeError(event.get("error", "模型处理失败"))
            if process.wait(timeout=10) != 0:
                raise RuntimeError("模型处理失败：" + "".join(tail)[-2200:])
            return result
        finally:
            if lifetime is not None:
                lifetime.close()
            if process.poll() is None:
                import psutil

                try:
                    descendants = psutil.Process(process.pid).children(recursive=True)
                    for child in reversed(descendants):
                        try:
                            child.kill()
                        except psutil.Error:
                            pass
                except psutil.Error:
                    pass
                process.kill()
                process.wait(timeout=15)

    def gpu_work(self, id, callback):
        self.update(id, message="等待其他模型任务释放显存")
        with InterProcessLock(GPU_LOCK, 7200):
            if self.canceled(id):
                return None
            if self.jobs._comfy.probe()["ready"]:
                self.jobs._comfy.free_memory()
            return callback()

    def run(self, id):
        while self.paused and not self.canceled(id):
            time.sleep(0.3)
        if self.canceled(id):
            return
        self.update(id, status="running", started_at=time.time())
        try:
            t = self.get(id)
            p = t["request"]
            directory = self.folder(id)
            env = {
                **os.environ,
                "PYTHONUTF8": "1",
                "SHIYIN_VIDEO_DEPTH_MODEL_ROOT": str(ROOT_DIR / "models/clone/depth"),
                "SHIYIN_VIDEO_DEPTH_SOURCE_ROOT": str(ROOT_DIR / "third_party"),
            }
            if t["kind"] == "depth":
                model = p.get("depth_model", "small")
                self.update(
                    id, phase="preparing", percent=0, message="正在准备深度模型与运行时"
                )
                runtime = prepare_depth(
                    ROOT_DIR,
                    model,
                    p.get("remove_background", False),
                    emit=lambda percent, message: self.update(
                        id, percent=percent, message=message
                    ),
                    canceled=lambda: self.canceled(id),
                )
                env = runtime["env"]
                a = self.asset(p["source_id"], "video")
                source = self.folder(a["id"]) / a["file"]
                start, end = validate_interval(p["start"], p["end"], a["duration"])
                count = math.floor((end - start) * 24 + 1e-6)
                clip = directory / "clip.mp4"
                self.update(
                    id,
                    phase="depth",
                    percent=1,
                    message="正在原分辨率无损裁切并对齐24 FPS",
                )
                self.run_command(
                    id,
                    [
                        runtime["ffmpeg"],
                        "-v",
                        "error",
                        "-y",
                        "-ss",
                        str(start),
                        "-i",
                        str(source),
                        "-vf",
                        "fps=24",
                        "-frames:v",
                        str(count),
                        "-an",
                        "-c:v",
                        "libx264",
                        "-crf",
                        "0",
                        str(clip),
                    ],
                    env,
                )
                command = [
                    *runtime["command"],
                    "infer",
                    "--model",
                    DEPTH_MODELS[model]["key"],
                    "--input",
                    str(clip),
                    "--output-dir",
                    str(directory / "depth"),
                    "--input-size",
                    "322",
                    "--max-resolution",
                    "-1",
                    "--extraction-mode",
                    "person"
                    if p["depth_mode"] == "portrait"
                    and p.get("remove_background", False)
                    else "professional",
                ]
                metadata = self.gpu_work(id, lambda: self.run_command(id, command, env))
                output = directory / "depth/depth-preview.mp4"
                if not output.is_file():
                    raise RuntimeError("深度模型未输出视频")
                result = {
                    "video": f"/api/clone/tasks/{id}/media",
                    "duration": count / 24,
                    "metadata": metadata,
                }
            elif t["kind"] == "analyze":
                source = self.folder(p["depth_id"]) / "clip.mp4"
                args = directory / "request.json"
                args.write_text(
                    json.dumps(
                        {
                            "source": str(source),
                            "directory": str(directory),
                            "gpu_layers": 99,
                        }
                    ),
                    encoding="utf-8",
                )
                result = self.gpu_work(
                    id,
                    lambda: self.run_command(
                        id,
                        [
                            sys.executable,
                            str(ROOT_DIR / "app/clone_worker.py"),
                            "analyze",
                            str(args),
                        ],
                        env,
                    ),
                )
            else:
                d = self.get(p["depth_id"])
                paths = []
                self.update(id, diffusion_model=REFERENCE_DIFFUSION_MODEL)
                from .clone_control_runtime import prepare_control
                from .clone_references import prepare_reference

                self.update(id, phase="prepare", message="正在核验深度结构控制模型")
                prepare_control(ROOT_DIR)
                self.jobs._comfy.ensure_running()
                node_info = self.jobs._comfy._get_json(
                    "/object_info/MiniMaxCloneDepthControlApply"
                )
                if "MiniMaxCloneDepthControlApply" not in node_info:
                    raise RuntimeError(
                        "深度结构控制节点已部署，请重启本机生成服务后重试"
                    )

                for person_index, person in enumerate(p["people"]):
                    prepared = []
                    for image_index, aid in enumerate(person["images"]):
                        asset = self.asset(aid, "image")
                        if p.get("auto_prompt"):
                            prepared.extend(
                                prepare_reference(
                                    self.folder(aid) / asset["file"],
                                    directory / "references",
                                    f"person-{person_index + 1}-{image_index + 1}",
                                )
                            )
                        else:
                            prepared.append(self.folder(aid) / asset["file"])
                    person["prepared_images"] = [str(path) for path in prepared]
                if sum(len(person["prepared_images"]) for person in p["people"]) > 9:
                    raise ValueError(
                        "拆分三视图后超过9张参考图，请减少每个人物的重复参考图"
                    )
                if p.get("auto_prompt"):
                    self.update(
                        id,
                        phase="appearance",
                        message="正在解析目标人物外观并规划替换指令",
                    )
                    images = []
                    for person in p["people"]:
                        asset = self.asset(person["images"][0], "image")
                        images.append(str(self.folder(asset["id"]) / asset["file"]))
                    args = directory / "appearance.json"
                    args.write_text(
                        json.dumps(
                            {
                                "reference_images": images,
                                "motion_source": str(
                                    self.folder(p["depth_id"]) / "clip.mp4"
                                ),
                                "scene_source": str(
                                    self.folder(p["depth_id"]) / "clip.mp4"
                                )
                                if d["request"]["depth_mode"] == "professional"
                                else None,
                                "directory": str(directory),
                                "gpu_layers": 99,
                            }
                        ),
                        encoding="utf-8",
                    )
                    appearance = self.gpu_work(
                        id,
                        lambda: self.run_command(
                            id,
                            [
                                sys.executable,
                                str(ROOT_DIR / "app/clone_worker.py"),
                                "analyze",
                                str(args),
                            ],
                            env,
                        ),
                    )
                    if self.canceled(id):
                        return
                    by_id = {
                        row["id"]: row["description"] for row in appearance["people"]
                    }
                    for i, person in enumerate(p["people"], 1):
                        if i not in by_id:
                            raise ValueError("人物参考图未识别到清晰主体，请更换参考图")
                        person["description"] = by_id[i]
                    observations = (
                        self.get(p["analysis_id"])["result"]["frames"]
                        if p.get("analysis_id")
                        else []
                    )
                    p["prompt"] = prompt_for(
                        p["people"],
                        d["result"]["duration"],
                        d["request"]["depth_mode"],
                        observations,
                        appearance.get("scene_description", ""),
                        appearance.get("motion_observations", []),
                    )
                    self.update(id, request=p)
                references = COMFY_INPUT_DIR / "h3_refs"
                references.mkdir(parents=True, exist_ok=True)
                for person in p["people"]:
                    for prepared in person["prepared_images"]:
                        name = f"clone-{id}-{len(paths) + 1}.png"
                        shutil.copy2(prepared, references / name)
                        paths.append("h3_refs/" + name)
                depth_name = f"clone-{id}-depth.mp4"
                from .h3_workflow import duration_to_frame_length

                width, height = RESOLUTION_PRESETS[
                    p.get("resolution", "0.2MP 16:9 - 608x352")
                ]
                self.run_command(
                    id,
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-y",
                        "-i",
                        str(self.folder(p["depth_id"]) / "depth/depth-preview.mp4"),
                        "-vf",
                        f"scale={width}:{height},tpad=stop_mode=clone:stop_duration=1",
                        "-frames:v",
                        str(duration_to_frame_length(d["result"]["duration"])),
                        "-an",
                        "-crf",
                        "0",
                        str(references / depth_name),
                    ],
                )
                videos = ["h3_refs/" + depth_name]
                data = self.archive(
                    {
                        "mode": "references",
                        "prompt": p["prompt"],
                        "duration": d["result"]["duration"],
                        "resolution": p.get("resolution", "0.2MP 16:9 - 608x352"),
                        "steps": p.get("steps", 12),
                        "seed": p.get("seed"),
                        "reference_images": paths,
                        "reference_videos": videos,
                        "depth_control": True,
                    }
                )
                job = self.jobs.create(data)
                self.update(id, h3_job_id=job.id, message="H3任务已入队", percent=0)
                while True:
                    if self.canceled(id):
                        self.jobs.cancel(job.id)
                        return
                    h3 = self.jobs.get(job.id)
                    self.update(
                        id,
                        message=h3.message,
                        percent=getattr(h3, "progress", 0),
                        phase="h3",
                    )
                    if h3.status == "done":
                        break
                    if h3.status in ("error", "canceled"):
                        raise RuntimeError(h3.error or h3.message)
                    time.sleep(0.5)
                # H3按17帧网格补齐长度，导出时恢复用户选定的精确区间长度。
                from urllib.parse import unquote

                raw = WEB_OUTPUT_DIR / Path(unquote(h3.output)).name
                trimmed = WEB_OUTPUT_DIR / f"clone-{id}.mp4"
                self.update(id, percent=0, message="正在对齐选定时长")
                self.run_command(
                    id,
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-y",
                        "-i",
                        str(raw),
                        "-t",
                        str(d["result"]["duration"]),
                        "-map",
                        "0:v",
                        "-map",
                        "0:a?",
                        "-c:v",
                        "libx264",
                        "-crf",
                        "18",
                        "-c:a",
                        "aac",
                        "-movflags",
                        "+faststart",
                        str(trimmed),
                    ],
                )
                result = {
                    "video": f"/outputs/{trimmed.name}",
                    "h3_job_id": job.id,
                    "original_video": h3.output,
                }
                if p.get("upscale"):
                    self.update(
                        id, phase="upscale", percent=0, message="准备进行2×超分"
                    )
                    src = trimmed
                    out = WEB_OUTPUT_DIR / f"clone-{id}-2x.mp4"
                    args = directory / "upscale.json"
                    args.write_text(
                        json.dumps({"source": str(src), "output": str(out)}),
                        encoding="utf-8",
                    )
                    upscale_info = self.gpu_work(
                        id,
                        lambda: self.run_command(
                            id,
                            [
                                sys.executable,
                                str(ROOT_DIR / "app/clone_worker.py"),
                                "upscale",
                                str(args),
                            ],
                            env,
                        ),
                    )
                    result["video"] = f"/outputs/{out.name}"
                    result["upscale_info"] = upscale_info
            self.update(
                id, status="done", percent=100, message="处理完成", result=result
            )
        except Exception as exc:
            LOGGER.exception("克隆任务 %s 失败", id)
            self.update(id, status="error", message=str(exc), error=str(exc))

    def cancel(self, id):
        task = self.get(id)
        if task["status"] not in FINAL:
            self.update(id, status="canceled", message="任务已取消")
            if task.get("h3_job_id"):
                self.jobs.cancel(task["h3_job_id"])
        return self.get(id)


def install_routes(app, jobs, archive):
    manager = CloneManager(jobs, archive)
    router = APIRouter(prefix="/api/clone")

    def action(fn):
        try:
            return fn()
        except (ValueError, TypeError, KeyError) as e:
            raise HTTPException(400, str(e)) from e

    def task_response(data):
        return JSONResponse(
            data,
            headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
        )

    @router.get("/config")
    def config():
        files = {
            "h3_ref2va": COMFY_DIR
            / "models/diffusion_models"
            / REFERENCE_DIFFUSION_MODEL,
            "depth": ROOT_DIR
            / "models/clone/depth/video-depth-anything-small/video_depth_anything_vits.pth",
            "qwen": ROOT_DIR / "models/clone/qwen/Qwen3-VL-4B-Q4_K_M.gguf",
            "projector": ROOT_DIR / "models/clone/qwen/mmproj.gguf",
            "llama": ROOT_DIR / "vendor/clone-llama/llama-server.exe",
            "upscale": ROOT_DIR / "models/clone/upscale/RealESRGAN_x2plus.pth",
        }
        settings = DEFAULT_CLONE_SETTINGS.copy()
        if manager.settings_path.exists():
            try:
                stored = json.loads(manager.settings_path.read_text(encoding="utf-8"))
                if isinstance(stored, dict):
                    settings.update({key: stored[key] for key in settings if key in stored})
            except (OSError, ValueError):
                pass
        if settings["depth_model"] not in DEPTH_MODELS:
            settings["depth_model"] = "small"
        files["depth"] = ROOT_DIR / "models/clone/depth" / DEPTH_MODELS[settings["depth_model"]]["file"]
        return {
            "models": {k: p.is_file() for k, p in files.items()},
            "settings": settings,
            "depth_models": [{"id": key, "label": value["label"], "license": value["license"],
                              "installed": (ROOT_DIR / "models/clone/depth" / value["file"]).is_file()}
                             for key, value in DEPTH_MODELS.items()],
            "depth_auto_install": True,
            "resolutions": list(CLONE_RESOLUTIONS),
            "min_duration": 2,
            "max_duration": 15,
            "max_images": 9,
        }

    @router.post("/settings")
    def settings(data: dict):
        if (
            data.get("depth_mode") not in ("portrait", "professional")
            or data.get("depth_model", "small") not in DEPTH_MODELS
            or data.get("resolution") not in CLONE_RESOLUTIONS
            or not isinstance(data.get("upscale"), bool)
            or not isinstance(data.get("steps"), int)
            or not 4 <= data["steps"] <= 50
            or not isinstance(data.get("seed"), str)
            or (data["seed"] and (not data["seed"].isdigit() or int(data["seed"]) < 0))
        ):
            raise HTTPException(400, "设置无效")
        manager.settings_path.parent.mkdir(parents=True, exist_ok=True)
        manager.settings_path.write_text(
            json.dumps(
                {
                    "depth_mode": data["depth_mode"],
                    "depth_model": data.get("depth_model", "small"),
                    "resolution": data["resolution"],
                    "upscale": data["upscale"],
                    "steps": data["steps"],
                    "seed": data["seed"],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return {"ok": True}

    @router.post("/assets")
    async def upload(file: Annotated[UploadFile, File()], kind: Annotated[str, Form()]):
        if kind not in ("video", "image"):
            raise HTTPException(400, "素材类型无效")
        id = uuid4().hex
        folder = manager.folder(id)
        folder.mkdir()
        path = folder / ("source.mp4" if kind == "video" else "image.png")
        size = 0
        try:
            with path.open("wb") as out:
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > (
                        1024 * 1024 * 1024 if kind == "video" else 20 * 1024 * 1024
                    ):
                        raise ValueError("视频最大1GB，参考图最大20MB")
                    out.write(chunk)
            info = {}
            if kind == "video":
                import asyncio

                info = await asyncio.to_thread(probe, path)
                if not 2 <= info["duration"] <= 7200:
                    raise ValueError("源视频时长须为2秒至2小时")
            else:
                from PIL import Image, ImageOps

                with Image.open(path) as img:
                    normalized = ImageOps.exif_transpose(img).convert("RGB")
                normalized.save(path, format="PNG")
            data = {
                "id": id,
                "name": file.filename,
                "kind": kind,
                "file": path.name,
                **info,
                "url": f"/api/clone/assets/{id}/media",
            }
            (folder / "asset.json").write_text(
                json.dumps(data, ensure_ascii=False), encoding="utf-8"
            )
            return data
        except Exception as e:
            path.unlink(missing_ok=True)
            raise HTTPException(400, str(e)) from e

    @router.get("/assets/{id}/media")
    def asset_media(id: str):
        a = action(lambda: manager.asset(id))
        return FileResponse(manager.folder(id) / a["file"])

    @router.get("/tasks")
    def tasks():
        with manager.lock:
            return task_response({
                "items": sorted(
                    copy.deepcopy(list(manager.tasks.values())),
                    key=lambda x: x["created_at"],
                    reverse=True,
                ),
                "paused": manager.paused,
            })

    @router.post("/tasks/{kind}")
    def create(kind: str, data: dict):
        return action(lambda: manager.submit(kind, data))

    @router.post("/prompt")
    def prompt(data: dict):
        action(lambda: manager.validate_generation(data))
        return {"prompt": data["prompt"]}

    @router.get("/tasks/{id}")
    def task(id: str):
        return task_response(action(lambda: manager.get(id)))

    @router.delete("/tasks/{id}")
    def cancel(id: str):
        return action(lambda: manager.cancel(id))

    @router.post("/queue")
    def pause(data: dict):
        manager.paused = bool(data.get("paused"))
        return {"paused": manager.paused}

    @router.get("/tasks/{id}/media")
    def depth_media(id: str):
        t = action(lambda: manager.get(id))
        if t["kind"] != "depth" or t["status"] != "done":
            raise HTTPException(404, "深度视频未生成")
        return FileResponse(
            manager.folder(id) / "depth/depth-preview.mp4", media_type="video/mp4"
        )

    app.include_router(router)
    return manager
