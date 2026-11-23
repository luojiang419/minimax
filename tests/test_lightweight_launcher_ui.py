"""真实原生界面回归；使用内存绘制，不点击或捕获用户桌面。"""
from __future__ import annotations

import importlib.util
import json

import pytest
from PIL import Image, ImageChops

from tests.test_lightweight_launcher import CSC, ROOT, minimal_manifest


def test_native_views_and_svg_animation(tmp_path):
    if not CSC.exists():
        pytest.skip("需要 Windows .NET Framework")
    module_path = ROOT / "scripts/installer/render_lightweight_launcher.py"
    spec = importlib.util.spec_from_file_location("launcher_render", module_path)
    renderer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(renderer)
    manifest = tmp_path / "launcher.json"
    manifest.write_text(json.dumps(minimal_manifest()), encoding="utf-8")
    renderer.render(manifest, tmp_path / "preview")
    outputs = tmp_path / "preview"
    for theme in ("dark", "light"):
        for state in ("idle", "checking", "downloading", "paused", "ready", "celebrating", "error"):
            with Image.open(outputs / f"{state}-{theme}.png") as image:
                assert image.size == (760, 860)
    with Image.open(outputs / "animation/000.png") as first, Image.open(outputs / "animation/012.png") as later:
        region = (450, 77, 730, 270)
        difference = ImageChops.difference(first.convert("RGB").crop(region), later.convert("RGB").crop(region))
        assert difference.getbbox() is not None, "SVG 图形没有随时间变化"
    with Image.open(outputs / "ready-dark.png") as ready, Image.open(outputs / "paused-dark.png") as paused:
        assert ImageChops.difference(ready.convert("RGB"), paused.convert("RGB")).getbbox() is not None
    with Image.open(outputs / 'celebration/000.png') as first, Image.open(outputs / 'celebration/008.png') as later:
        assert ImageChops.difference(first.convert('RGB'), later.convert('RGB')).getbbox() is not None
