"""从魔搭下载试听所需权重；复用文件，断点续传并核对 SHA-256。"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs/music-benchmark"
MODELS = ROOT / "vendor/ComfyUI/models"
OUT.mkdir(parents=True, exist_ok=True)

SELECTION = {
    "Comfy-Org/MiniMax-Music-3": [
        ("diffusion_models/minimax_music3_dit_fp16.safetensors", MODELS),
        (
            "text_encoders/minimax_music3_text_encoder_pruned_int8_convrot.safetensors",
            MODELS,
        ),
        ("vae/minimax_music3_dav.safetensors", MODELS),
    ],
    "Comfy-Org/ace_step_1.5_ComfyUI_files": [
        (
            "split_files/diffusion_models/acestep_v1.5_xl_turbo_bf16.safetensors",
            MODELS,
            "split_files/",
        ),
        (
            "split_files/text_encoders/qwen_0.6b_ace15.safetensors",
            MODELS,
            "split_files/",
        ),
        (
            "split_files/text_encoders/qwen_1.7b_ace15.safetensors",
            MODELS,
            "split_files/",
        ),
        ("split_files/vae/ace_1.5_vae.safetensors", MODELS, "split_files/"),
    ],
    "Comfy-Org/YuE2": [("checkpoints/yue2_3b_int8_convrot.safetensors", MODELS)],
}
for repo, subdir in [
    ("HeartMuLa/HeartMuLa-oss-3B-happy-new-year", "HeartMuLa-oss-3B"),
    ("HeartMuLa/HeartCodec-oss-20260123", "HeartCodec-oss"),
    ("HeartMuLa/HeartMuLaGen", ""),
]:
    SELECTION[repo] = [("*", ROOT / "models/music/heartmula" / subdir)]


def inventory(repo):
    response = requests.get(
        f"https://modelscope.cn/api/v1/models/{repo}/repo/files",
        params={"Revision": "master", "Recursive": "true"},
        timeout=40,
    )
    response.raise_for_status()
    return {
        f["Path"]: f for f in response.json()["Data"]["Files"] if f["Type"] != "tree"
    }


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024**2), b""):
            digest.update(block)
    return digest.hexdigest()


def download(item):
    target = Path(item["target"])
    target.parent.mkdir(parents=True, exist_ok=True)
    report = (
        OUT / "downloads" / item["repo"].replace("/", "--") / (target.name + ".json")
    )
    report.parent.mkdir(parents=True, exist_ok=True)

    def state(**kwargs):
        report.write_text(
            json.dumps({**item, **kwargs}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    if target.exists() and target.stat().st_size == item["size"]:
        if sha256(target) == item["sha256"]:
            state(status="verified_reused")
            print("REUSE", target.name, flush=True)
            return
        raise RuntimeError(f"已有同名文件校验失败，保留原文件: {target}")
    part = target.with_name(target.name + ".music-download.part")
    started = time.time()
    for attempt in range(6):
        offset = part.stat().st_size if part.exists() else 0
        if offset == item["size"]:
            break
        base = (
            "https://modelscope.cn/models/" if attempt < 4 else "https://hf-mirror.com/"
        )
        revision = "master" if attempt < 4 else "main"
        url = f"{base}{item['repo']}/resolve/{revision}/{item['path']}"
        try:
            with requests.get(
                url,
                headers={"Range": f"bytes={offset}-", "Accept-Encoding": "identity"},
                stream=True,
                timeout=(30, 90),
            ) as response:
                response.raise_for_status()
                if offset and response.status_code != 206:
                    raise RuntimeError("服务端未接受断点续传")
                last_report = 0
                with part.open("ab" if offset else "wb") as stream:
                    for chunk in response.iter_content(4 * 1024**2):
                        if not chunk:
                            continue
                        stream.write(chunk)
                        offset += len(chunk)
                        if time.time() - last_report > 10:
                            state(
                                status="downloading",
                                bytes=offset,
                                elapsed=time.time() - started,
                                source=url.split("/")[2],
                            )
                            last_report = time.time()
            if part.stat().st_size != item["size"]:
                raise RuntimeError(f"大小不符: {part.stat().st_size}/{item['size']}")
            break
        except (requests.RequestException, OSError, ValueError, RuntimeError) as error:
            state(status="retry", bytes=offset, attempt=attempt + 1, error=str(error))
            print("RETRY", target.name, str(error)[:180], flush=True)
    if not part.exists() or part.stat().st_size != item["size"]:
        raise RuntimeError(f"下载未完成: {target}")
    if sha256(part) != item["sha256"]:
        state(status="checksum_failed")
        raise RuntimeError(f"SHA256 不符: {target}")
    os.replace(part, target)
    state(
        status="verified_downloaded", bytes=item["size"], elapsed=time.time() - started
    )
    print("DONE", target.name, round(time.time() - started, 1), flush=True)


def main():
    manifest = []
    for repo, selected in SELECTION.items():
        files = inventory(repo)
        for entry in selected:
            chosen, destination, *strip = entry
            paths = list(files) if chosen == "*" else [chosen]
            for path in paths:
                if chosen == "*" and not (
                    path.endswith((".json", ".safetensors"))
                    and path != "configuration.json"
                ):
                    continue
                relative = path.removeprefix(strip[0]) if strip else path
                f = files[path]
                manifest.append(
                    {
                        "repo": repo,
                        "path": path,
                        "target": str(destination / relative),
                        "size": f["Size"],
                        "sha256": f["Sha256"],
                    }
                )
    (OUT / "model-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        "TOTAL_GB",
        round(sum(x["size"] for x in manifest) / 1024**3, 2),
        "FILES",
        len(manifest),
        flush=True,
    )
    errors = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        futures = {pool.submit(download, item): item for item in manifest}
        for future in concurrent.futures.as_completed(futures):
            try:
                future.result()
            except (
                requests.RequestException,
                OSError,
                ValueError,
                RuntimeError,
            ) as error:
                errors.append(str(error))
                print("FAILED", error, flush=True)
    if errors:
        raise RuntimeError("; ".join(errors))


if __name__ == "__main__":
    main()
