"""规范参考音频，避免扩展名/MIME 与真实容器不符使上游读取到零时长。"""
from __future__ import annotations

import base64
import binascii
from copy import deepcopy
from pathlib import Path
import shutil
import subprocess
import tempfile

AUDIO_LIMIT = 15 * 1024 * 1024


class SubmissionRejected(RuntimeError):
    """本地预处理或上游明确拒绝，确认没有创建生成任务。"""


def prepare_submission(payload: dict) -> dict:
    audios = [item for item in payload.get("content", []) if item.get("type") == "audio_url"
              and isinstance(item.get("audio_url"), dict) and str(item["audio_url"].get("url", "")).startswith("data:")]
    if not audios:
        return payload
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SubmissionRejected("参考音频处理服务暂不可用，请稍后重试")
    prepared = deepcopy(payload)
    for item in prepared["content"]:
        if item.get("type") != "audio_url" or not str(item.get("audio_url", {}).get("url", "")).startswith("data:"):
            continue
        url = item["audio_url"]["url"]
        header, separator, encoded = url.partition(",")
        if not separator or not header.endswith(";base64") or len(encoded) > (AUDIO_LIMIT + 2) // 3 * 4:
            raise SubmissionRejected("参考音频格式无效或超过 15 MiB")
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            raise SubmissionRejected("参考音频编码无效，请重新上传音频") from None
        if not raw or len(raw) > AUDIO_LIMIT:
            raise SubmissionRejected("参考音频为空或超过 15 MiB")
        with tempfile.TemporaryDirectory(prefix="h3-audio-") as directory:
            source, output = Path(directory) / "input", Path(directory) / "reference.mp3"
            source.write_bytes(raw)
            try:
                result = subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                    "-protocol_whitelist", "file,pipe", "-format_whitelist", "mp3,wav,mov,aac,flac,ogg,matroska,webm",
                    "-i", str(source), "-map", "0:a:0", "-vn",
                    "-threads", "1", "-c:a", "libmp3lame", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                    "-map_metadata", "-1", "-fs", str(AUDIO_LIMIT + 1), str(output)],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60)
            except (OSError, subprocess.TimeoutExpired):
                raise SubmissionRejected("参考音频处理失败或超时，请更换音频后重试") from None
            if result.returncode or not output.is_file() or output.stat().st_size < 128:
                raise SubmissionRejected("无法读取参考音频，请上传可播放的 MP3、WAV 或 M4A 音频")
            if output.stat().st_size > AUDIO_LIMIT:
                raise SubmissionRejected("规范后的参考音频超过 15 MiB，请缩短音频后重试")
            item["audio_url"]["url"] = "data:audio/mpeg;base64," + base64.b64encode(output.read_bytes()).decode("ascii")
    return prepared
