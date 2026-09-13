"""Run real generation acceptance cases with an installed, isolated runtime."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import time

import psutil
import requests


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("install_root", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--cases", nargs="+", default=["standard_t2v", "turbo_i2v", "sage_references", "turbo_sage_t2v", "turbo_i2v_same_ratio"])
    parser.add_argument("--timeout", type=int, default=3600)
    parser.add_argument("--triton-cache-dir", type=Path)
    args = parser.parse_args()
    root, output = args.install_root.resolve(), args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    python = root / "runtime/python/python.exe"
    ffmpeg, ffprobe = (root / "runtime/ffmpeg" / (name + ".exe") for name in ("ffmpeg", "ffprobe"))
    settings_path = root / "config/control-panel-settings.json"
    original_settings = settings_path.read_bytes()
    report = {"status": "running", "runtime": str(python), "cases": []}
    report_path = output / "generation-report.json"
    if report_path.exists():
        previous = json.loads(report_path.read_text(encoding="utf-8"))
        report["cases"] = [case for case in previous.get("cases", []) if case.get("status") == "passed"]
        report["previous_attempts"] = previous.get("previous_attempts", []) + [
            case for case in previous.get("cases", []) if case.get("status") != "passed"]

    def save_report() -> None:
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    def run_tool(command: list[str]) -> str:
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        if result.returncode:
            raise RuntimeError(f"Tool failed ({result.returncode}): {result.stderr[-4000:]}")
        return result.stdout

    session = requests.Session()
    session.trust_env = False
    base = "http://127.0.0.1:17860"

    def request(method: str, path: str, **kwargs):
        response = session.request(method, base + path, timeout=60, **kwargs)
        if not response.ok:
            raise RuntimeError(f"HTTP {response.status_code}: {response.text[:4000]}")
        return response

    for port in (17860, 18188):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", port))
    env = os.environ.copy()
    for name in list(env):
        if name.upper().startswith("MINIMAX_") or name.upper() in {"PYTHONHOME", "PYTHONPATH", "CUDA_PATH", "CUDA_HOME", "CC", "CXX", "INCLUDE", "LIB", "LIBPATH", "VCTOOLSINSTALLDIR", "VCINSTALLDIR", "WINDOWSSDKDIR"}:
            env.pop(name, None)
    env.update(MINIMAX_WEB_PORT="17860", MINIMAX_COMFY_PORT="18188", PYTHONNOUSERSITE="1")
    env["PATH"] = str(ffmpeg.parent) + os.pathsep + os.environ["SystemRoot"] + "\\System32"
    env.pop("TRITON_CACHE_DIR", None)
    if args.triton_cache_dir:
        cache_dir = str(args.triton_cache_dir.resolve())
        if not cache_dir.isascii():
            raise ValueError("Triton Windows native getenv requires an ASCII cache environment path")
        env["TRITON_CACHE_DIR"] = cache_dir
    log = (output / "service.log").open("w", encoding="utf-8")
    process = subprocess.Popen([str(python), "-s", "-X", "utf8", "-m", "app.server"], cwd=root, env=env,
                               stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        deadline = time.monotonic() + 90
        while True:
            try:
                request("GET", "/api/config")
                break
            except requests.RequestException:
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("Web startup failed")
                time.sleep(1)
        request("POST", "/api/comfy/start", json={})
        deadline = time.monotonic() + 180
        while True:
            status = request("GET", "/api/status").json()
            if status.get("ready") and status.get("h3_nodes", {}).get("ok"):
                break
            if status.get("backend_start", {}).get("state") == "error" or time.monotonic() > deadline:
                raise RuntimeError(json.dumps(status, ensure_ascii=False))
            time.sleep(2)
        print("BACKEND_READY", flush=True)
        cases = {
            "standard_t2v": ("standard", "keyframes", "0.2MP 16:9 - 608x352", (608, 352)),
            "turbo_i2v": ("turbo_8step", "keyframes", "0.2MP 9:16 - 352x608", (352, 608)),
            "sage_references": ("sage_attention", "references", "0.2MP 16:9 - 608x352", (608, 352)),
            "turbo_sage_t2v": ("turbo_8step_sage", "keyframes", "Square 512x512", (512, 512)),
            "turbo_i2v_same_ratio": ("turbo_8step", "keyframes", "0.2MP 16:9 - 608x352", (608, 352)),
        }
        for name in args.cases:
            if any(case["case"] == name and case["status"] == "passed" for case in report["cases"]):
                print(f"ALREADY_PASSED {name}", flush=True)
                continue
            acceleration, mode, resolution, size = cases[name]
            settings = json.loads(original_settings)
            settings.update(acceleration_mode=acceleration, sage_attention_enabled="sage" in acceleration,
                            nsfw_enabled=False)
            temporary = settings_path.with_suffix(".acceptance.tmp")
            temporary.write_text(json.dumps(settings), encoding="utf-8")
            temporary.replace(settings_path)
            config = request("GET", "/api/config").json()
            assert config["acceleration_mode"] == acceleration
            assert resolution in config["resolutions"], (resolution, config["resolutions"])
            payload = {"prompt": "A small blue toy robot stands on a wooden table in a bright sunlit studio. It slowly waves its right hand at the camera. Static medium shot, coherent motion, soft mechanical clicks and quiet room ambience, no music, no text.",
                       "mode": mode, "resolution": resolution, "duration": 2, "steps": 12, "seed": 2026091301 + list(cases).index(name)}
            record = {"case": name, "acceleration": acceleration, "request": payload, "status": "submitting"}
            report["cases"].append(record)
            save_report()
            if name.startswith("turbo_i2v"):
                frame = output / "reference.png"
                run_tool([str(ffmpeg), "-v", "error", "-y", "-i", str(output / "standard_t2v.mp4"), "-frames:v", "1", str(frame)])
                with frame.open("rb") as stream:
                    job = request("POST", "/api/generate-upload", data=payload, files={"first_frame": (frame.name, stream, "image/png")}).json()
            elif name == "sage_references":
                frame, video = output / "reference.png", output / "reference-25fps.mp4"
                run_tool([str(ffmpeg), "-v", "error", "-y", "-i", str(output / "standard_t2v.mp4"), "-r", "25", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(video)])
                payload["prompt"] = "Use <Picture 1> and <Video 1> as references for the same small blue toy robot. The robot slowly waves one hand in a bright studio. The camera stays still. Soft mechanical clicks, no music, no text."
                with frame.open("rb") as image_stream, video.open("rb") as video_stream:
                    job = request("POST", "/api/generate-upload", data=payload, files=[("reference_images", (frame.name, image_stream, "image/png")), ("reference_videos", (video.name, video_stream, "video/mp4"))]).json()
            else:
                job = request("POST", "/api/generate", json=payload).json()
            record.update(job_id=job["id"], status=job["status"])
            save_report()
            print(f"SUBMITTED {name} {job['id']} {acceleration}", flush=True)
            start = time.monotonic()
            last_print = 0.0
            while True:
                job = request("GET", f"/api/jobs/{job['id']}").json()
                record.update(status=job["status"], job=job)
                save_report()
                if job["status"] == "done":
                    break
                if job["status"] in {"error", "canceled", "failed"}:
                    raise RuntimeError(f"{name}: {job.get('error') or job.get('message')}")
                elapsed = time.monotonic() - start
                if elapsed > args.timeout:
                    raise TimeoutError(f"{name} exceeded {args.timeout}s")
                if elapsed - last_print >= 30:
                    print(f"PROGRESS {name} {job['status']} {elapsed:.0f}s {job.get('message')}", flush=True)
                    last_print = elapsed
                time.sleep(3)
            target = output / f"{name}.mp4"
            with request("GET", f"/api/jobs/{job['id']}/download", stream=True) as response, target.open("wb") as stream:
                for chunk in response.iter_content(1024 * 1024):
                    stream.write(chunk)
            metadata = json.loads(run_tool([str(ffprobe), "-v", "error", "-count_frames", "-show_streams", "-show_format", "-of", "json", str(target)]))
            video_stream = next(s for s in metadata["streams"] if s["codec_type"] == "video")
            assert (video_stream["width"], video_stream["height"]) == size, metadata
            assert video_stream["r_frame_rate"] in {"24/1", "24000/1000"}, metadata
            assert int(video_stream["nb_read_frames"]) >= 48, metadata
            assert 1.9 <= float(metadata["format"]["duration"]) <= 2.6, metadata
            assert any(s["codec_type"] == "audio" for s in metadata["streams"]), metadata
            run_tool([str(ffmpeg), "-v", "error", "-xerror", "-i", str(target), "-f", "null", "-"])
            record.update(status="passed", output=str(target), media=metadata, decode="passed")
            save_report()
            print(f"PASSED {name} {job.get('elapsed_seconds')}s {target.stat().st_size} bytes", flush=True)
        history = request("GET", "/api/job-history?limit=100").json()
        assert {r["job_id"] for r in report["cases"]}.issubset({j["id"] for j in history["items"]})
        for record in report["cases"]:
            downloaded = request("GET", f"/api/jobs/{record['job_id']}/download").content
            expected = Path(record["output"]).read_bytes()
            assert hashlib.sha256(downloaded).digest() == hashlib.sha256(expected).digest()
            record["redownload_sha256"] = hashlib.sha256(downloaded).hexdigest()
        report.update(status="passed", history="passed", history_downloads="passed")
        save_report()
        print("ALL_GENERATION_CASES_PASSED", flush=True)
    except Exception as exc:
        report.update(status="failed", error=str(exc))
        save_report()
        raise
    finally:
        settings_path.write_bytes(original_settings)
        try:
            descendants = psutil.Process(process.pid).children(recursive=True)
        except psutil.NoSuchProcess:
            descendants = []
        for child in reversed(descendants):
            try:
                child.terminate()
            except psutil.NoSuchProcess:
                pass
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=20)
        _, remaining = psutil.wait_procs(descendants, timeout=20)
        for child in remaining:
            child.kill()
        log.close()


if __name__ == "__main__":
    main()
