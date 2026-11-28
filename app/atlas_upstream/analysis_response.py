"""区分视觉服务故障和内容格式；只解析数据，不把返回文本当作指令。"""
from __future__ import annotations

import json
import re

from .ai_provider import ProviderError


def parse_analysis_response(response) -> dict:
    status = response.status_code
    if status in (401, 403):
        raise ProviderError("视觉定位服务鉴权失败，请检查所选平台的 API Key 或账号权限；尚未提交生图", code="analysis_auth")
    if status == 429:
        raise ProviderError("视觉定位服务当前繁忙或限流（HTTP 429），请稍后重新识别，或使用标定范围精修；尚未提交生图", code="analysis_busy")
    if status >= 500:
        raise ProviderError(f"视觉定位服务暂时不可用（HTTP {status}），请稍后重试或使用标定范围精修；尚未提交生图", code="analysis_unavailable")
    if status >= 400:
        raise ProviderError(f"视觉定位请求被服务拒绝（HTTP {status}），请检查平台配置或使用标定范围精修；尚未提交生图", code="analysis_rejected")
    try:
        payload = response.json()
    except ValueError:
        raise ProviderError("视觉定位服务返回了非 JSON 响应，请稍后重新识别或使用标定范围精修；尚未提交生图", code="analysis_invalid") from None
    if not isinstance(payload, dict):
        raise ProviderError("视觉定位响应结构异常，请重新识别或使用标定范围精修；尚未提交生图", code="analysis_invalid")
    if payload.get("error"):
        raise ProviderError("视觉定位服务返回错误，请检查平台状态后重试；尚未提交生图", code="analysis_unavailable")
    texts = []
    candidates = payload.get("candidates")
    if isinstance(candidates, list) and candidates:
        candidate = candidates[0]
        if not isinstance(candidate, dict):
            candidate = {}
        reason = candidate.get("finishReason", "")
        if isinstance(reason, str) and reason in {"SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "RECITATION"}:
            raise ProviderError("视觉定位服务未允许识别此图片，可调整图片或使用标定范围精修；尚未提交生图", code="analysis_blocked")
        content = candidate.get("content")
        parts = content.get("parts", []) if isinstance(content, dict) else []
        if isinstance(parts, list):
            texts = [p["text"] for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str) and not p.get("thought")]
    # 部分兼容网关会把视觉结果包装为 OpenAI 消息。
    elif isinstance(payload.get("choices"), list) and payload["choices"]:
        choice = payload["choices"][0]
        message = choice.get("message", {}) if isinstance(choice, dict) else {}
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, str):
            texts = [content]
        elif isinstance(content, list):
            texts = [p["text"] for p in content if isinstance(p, dict) and isinstance(p.get("text"), str)]
    text = "".join(texts).strip().lstrip("\ufeff")
    if not text:
        raise ProviderError("视觉定位未返回识别内容，请重新识别或使用标定范围精修；尚未提交生图", code="analysis_empty")
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.I | re.S)
    if fenced:
        text = fenced.group(1).strip()
    try:
        result = json.loads(text)
    except ValueError:
        # 兼容 JSON 外的简短说明，只接受唯一完整对象，歧义结果交由用户重新识别。
        start = text.find("{")
        try:
            if start < 0:
                raise ValueError()
            result, end = json.JSONDecoder().raw_decode(text[start:])
            if "{" in text[start+end:] or "{" in text[:start]:
                raise ValueError()
        except ValueError:
            raise ProviderError("视觉定位结果格式不完整，请重新识别或使用标定范围精修；尚未提交生图", code="analysis_invalid") from None
    if isinstance(result, list) and len(result) == 1:
        result = result[0]
    if not isinstance(result, dict):
        raise ProviderError("视觉定位结果不是单个对象，请重新识别或使用标定范围精修；尚未提交生图", code="analysis_invalid")
    return result
