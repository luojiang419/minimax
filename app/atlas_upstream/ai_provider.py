from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import httpx


_runtime: dict = {}


def configure_runtime(**settings) -> None:
    """由宿主注入凭据、模型与生成实现，避免复制宿主的密钥配置。"""
    _runtime.update(settings)


class ProviderError(RuntimeError):
    def __init__(self, message: str, uncertain: bool = False, code: str = ""):
        super().__init__(message)
        self.uncertain = uncertain
        self.code = code


def credential() -> str:
    loader = _runtime.get("credential")
    if loader:
        return str(loader() or "").strip()
    value = os.environ.get("SHIYING_API_KEY", "")
    if not value and os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as registry:
                value = winreg.QueryValueEx(registry, "SHIYING_API_KEY")[0]
        except OSError:
            pass
    return value.strip()


def script_path() -> Path:
    return Path(
        os.environ.get(
            "ATLAS_IMGX_SCRIPT",
            str(Path.home() / ".codex/skills/imgx/scripts/generate-images.mjs"),
        )
    )


def capabilities() -> dict:
    configured = _runtime.get("capabilities")
    if configured:
        return configured()
    return {
        "configured": bool(credential()),
        "generator_available": script_path().is_file() and bool(shutil.which("node")),
        "provider": "shiying",
        "generation_model": os.getenv(
            "ATLAS_IMAGE_MODEL", "gemini-3-pro-image-preview"
        ),
        "analysis_model": os.getenv("ATLAS_ANALYSIS_MODEL", "gemini-2.5-flash"),
        "resolution": "2K",
        "max_images": 14,
        "max_replacement_references": 10,
        "max_group_slots": 10,
        "automatic_retries": 0,
    }


def generate(prompt: str, images: list[Path], aspect: str, output: Path, settings: dict | None = None) -> Path:
    """通过 imgx 原脚本生成，不复制密钥到命令行或日志。"""
    settings = settings or {}
    generator = _runtime.get("generate")
    if generator:
        return generator(prompt, images, aspect, output, settings)
    key = credential()
    if not key or not script_path().is_file() or not shutil.which("node"):
        raise ProviderError(
            "生成服务未配置：需要 SHIYING_API_KEY、Node.js 和 imgx 脚本"
        )
    args = [
        "node",
        str(script_path()),
        "--prompt",
        prompt,
        "--aspect-ratio",
        aspect,
        "--resolution",
        settings.get("resolution", "2K"),
        "--count",
        "1",
        "--base-url",
        "https://api.tiantoken.com",
        "--retries",
        "0",
        "--timeout-ms",
        "300000",
        "--model",
        settings.get("model") or capabilities()["generation_model"],
        "--output-dir",
        str(output),
    ]
    for image in images:
        args += ["--reference-image", str(image.resolve())]
    env = {**os.environ, "SHIYING_API_KEY": key}
    try:
        process = subprocess.run(
            args,
            env=env,
            capture_output=True,
            timeout=330,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except subprocess.TimeoutExpired as error:
        raise ProviderError(
            "生成请求超时，扣费/完成状态未知；不会自动重试", True
        ) from error
    manifest = output / "manifest.json"
    if not manifest.is_file():
        raise ProviderError(
            "生成进程未返回清单；请求状态未知，请先检查服务端记录", True
        )
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if data.get("mode") != "image-to-image" or data.get("referenceImages") != [
        str(p.resolve()) for p in images
    ]:
        raise ProviderError("生成清单的参考图顺序与提交包不符")
    if data.get("resolution") != settings.get("resolution", "2K"):
        raise ProviderError("服务清单未确认所选分辨率档位")
    if process.returncode or data.get("succeeded") != 1:
        raw = str(data.get("results", [{}])[0].get("error", "服务未返回图片"))
        # 不返回完整上游响应，避免凭据、请求内容或 HTML 进入前端。
        status = re.search(r"HTTP\s+(\d{3})", raw, re.I)
        if status and int(status[1]) < 500 and int(status[1]) not in (408,):
            raise ProviderError(
                f"生成服务拒绝请求（HTTP {status[1]}），请检查配额或参数"
            )
        raise ProviderError(
            "生成请求未取得结果，完成状态未知；请核对服务端记录后决定是否重试", True
        )
    result = Path(data["results"][0]["file"]).resolve()
    if not result.is_relative_to(output.resolve()) or not result.is_file():
        raise ProviderError("生成服务返回了无效产物路径")
    return result


def analyze(
    image: Path, prompt: str, additional_images: list[Path] | None = None, *, response_schema: dict | None = None
) -> dict:
    analyzer = _runtime.get("analyze")
    if analyzer:
        if response_schema is not None:
            return analyzer(image, prompt, additional_images or [], response_schema=response_schema)
        return analyzer(image, prompt, additional_images or [])
    key = credential()
    if not key:
        raise ProviderError("未配置 SHIYING_API_KEY")
    model = capabilities()["analysis_model"]
    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"text": prompt},
                    {
                        "inlineData": {
                            "mimeType": "image/png",
                            "data": base64.b64encode(image.read_bytes()).decode(),
                        }
                    },
                ],
            }
        ],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.1,
        },
    }
    if response_schema is not None:
        payload["generationConfig"]["responseSchema"] = response_schema
    for extra in additional_images or []:
        payload["contents"][0]["parts"].append(
            {
                "inlineData": {
                    "mimeType": "image/png",
                    "data": base64.b64encode(extra.read_bytes()).decode(),
                }
            }
        )
    try:
        response = httpx.post(
            f"https://api.tiantoken.com/v1beta/models/{model}:generateContent",
            headers={"Authorization": "Bearer " + key},
            json=payload,
            timeout=120,
        )
    except httpx.HTTPError as error:
        raise ProviderError("识别服务连接失败；未自动重试") from error
    if response.status_code != 200:
        raise ProviderError(f"识别服务返回 HTTP {response.status_code}")
    try:
        text = "".join(
            p.get("text", "")
            for c in response.json().get("candidates", [])
            for p in c.get("content", {}).get("parts", [])
        )
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
        return json.loads(text)
    except (ValueError, TypeError) as error:
        raise ProviderError("识别结果不是有效 JSON，请手动框选或重试") from error
