from pathlib import Path
from unittest.mock import patch

import pytest

from app.upscale_task import upscale_saved_video


def test_upscale_keeps_original_and_uses_distinct_suffix(tmp_path: Path):
    folder = tmp_path / "outputs/web"
    folder.mkdir(parents=True)
    original = folder / "cloud-h3-abc.mp4"
    original.write_bytes(b"original")

    def render(task):
        Path(task["output"]).write_bytes(b"upscaled")

    with patch("app.upscale_task.prepare_auxiliary"), patch("app.clone_worker.upscale", side_effect=render) as worker:
        result = upscale_saved_video(original.name, root=tmp_path)
        assert upscale_saved_video(original.name, root=tmp_path) == result

    assert worker.call_count == 1
    assert original.read_bytes() == b"original"
    assert result.name == "cloud-h3-abc-2x.mp4"
    assert result.read_bytes() == b"upscaled"
    assert not (folder / "cloud-h3-abc-2x.partial.mp4").exists()


def test_upscale_rejects_outside_paths_and_processed_video(tmp_path: Path):
    with pytest.raises(ValueError):
        upscale_saved_video("../other.mp4", root=tmp_path)
    folder = tmp_path / "outputs/web"
    folder.mkdir(parents=True)
    (folder / "clip-2x.mp4").write_bytes(b"processed")
    with pytest.raises(ValueError):
        upscale_saved_video("clip-2x.mp4", root=tmp_path)
