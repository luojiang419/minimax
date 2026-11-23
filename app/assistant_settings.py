"""读取桌面、Web 与 API 共用的 AI 助手总开关。"""
from __future__ import annotations

import json
from pathlib import Path

def load_assistant_settings(path: Path | None = None) -> dict:
    if path is None:
        from .config import ASSISTANT_SETTINGS_FILE
        path = ASSISTANT_SETTINGS_FILE
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"enabled": True}
    except (OSError, ValueError) as exc:
        raise ValueError("读取 AI 助手开关失败，请在工作台重新保存设置") from exc
    if not isinstance(settings, dict) or not isinstance(settings.get("enabled", True), bool):
        raise ValueError("AI 助手开关配置无效，请在工作台重新保存设置")
    return {"enabled": settings.get("enabled", True)}
