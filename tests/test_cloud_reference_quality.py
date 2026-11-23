"""HTTP 克隆通路也须保留合规原片，超限后实际转码至预算以内。"""
import shutil
from pathlib import Path
from unittest.mock import patch

from app.clone_center import cloud_reference_clip,probe

ROOT=Path(__file__).resolve().parents[1]


def test_cloud_reference_preserves_valid_original(tmp_path):
    source=tmp_path/'original.mp4'
    shutil.copyfile(ROOT/'prototypes/clone-center/assets/sample.mp4',source)
    assert cloud_reference_clip(source)==source


def test_cloud_reference_quality_transcode_and_cache(tmp_path):
    source=tmp_path/'original.mp4'
    shutil.copyfile(ROOT/'prototypes/clone-center/assets/sample.mp4',source)
    budget=512*1024
    with patch('app.clone_center.CLOUD_REFERENCE_MAX_BYTES',budget):
        output=cloud_reference_clip(source)
        assert output!=source and output.stat().st_size<=budget
        assert cloud_reference_clip(source)==output
    info=probe(output)
    assert abs(info['duration']-probe(source)['duration'])<0.15
    assert info['fps']==24 and min(info['width'],info['height'])<=720
