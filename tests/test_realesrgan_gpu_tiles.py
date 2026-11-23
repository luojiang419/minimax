"""分组不得改变原128/16裁边规则；OOM只缩批并重试未完成的块。"""
from unittest.mock import patch

import numpy as np
import pytest
import torch
import torch.nn.functional as F

from app.clone_worker import realesrgan_frame


@pytest.mark.parametrize('shape', [(48, 64), (257, 393), (320, 512)])
def test_grouped_tiles_preserve_original_edges_and_pixels(shape):
    image = np.random.default_rng(42).integers(0, 256, (*shape, 3), dtype=np.uint8)
    calls = []

    def model(x):
        calls.append(len(x))
        # 包含邻域计算，能检出边缘补块及裁边错误。
        x = F.avg_pool2d(F.pad(x, (1, 1, 1, 1), mode='replicate'), 3, 1)
        return x.repeat_interleave(2, 2).repeat_interleave(2, 3)

    h, w = shape
    expected = np.empty((h*2, w*2, 3), dtype=np.uint8)
    for y in range(0, h, 128):
        for x in range(0, w, 128):
            x0, y0 = max(0, x-16), max(0, y-16)
            tile = torch.from_numpy(image[y0:min(h,y+144), x0:min(w,x+144)].copy()).permute(2,0,1).unsqueeze(0).float()/255
            up = model(tile)[0].clamp(0,1).permute(1,2,0).numpy()
            ex, ey = min(w,x+128), min(h,y+128)
            expected[y*2:ey*2,x*2:ex*2] = (up[(y-y0)*2:(ey-y0)*2,(x-x0)*2:(ex-x0)*2]*255).round().astype(np.uint8)
    calls.clear()
    profile={'tile_batch_size':16,'gpu_pipeline':True,'memory_fallbacks':0}
    actual=realesrgan_frame(model,image,'cpu',profile)
    np.testing.assert_array_equal(actual,expected)
    if shape == (320, 512):
        assert max(calls)>1


def test_oom_retries_same_tiles_and_keeps_entire_frame():
    image=np.random.default_rng(18).integers(0,256,(384,640,3),dtype=np.uint8)
    def model(x):
        if len(x)>2:
            raise torch.cuda.OutOfMemoryError('synthetic tile batch allocation')
        return x.repeat_interleave(2,2).repeat_interleave(2,3)
    profile={'tile_batch_size':16,'gpu_pipeline':True,'memory_fallbacks':0}
    with patch('torch.cuda.empty_cache'):
        actual=realesrgan_frame(model,image,'cpu',profile)
    np.testing.assert_array_equal(actual,image.repeat(2,0).repeat(2,1))
    assert profile['tile_batch_size']==2 and profile['memory_fallbacks']==3
