"""高显存路径需保持分块融合、顺序和噪声语义，同时减少模型搬运/调用次数。"""

from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
import torch
import torch.nn.functional as F

from app.vosr_worker import select_runtime_profile
from third_party.vosr2.inference import run_vosr2
from third_party.vosr2.loader import VOSR2Model
from third_party.vosr2.tiled_vae import tiled_decode_latent, tiled_encode_latent


def test_profile_uses_free_memory_and_keeps_small_cards_compatible():
    gib = 1024**3
    large = select_runtime_profile(48 * gib, 43 * gib)
    assert large["keep_models_loaded"] and large["gpu_pipeline"]
    # 常驻负责消除搬运，默认不改变单块数值路径；批处理接口另作数学回归。
    assert large["tile_batch_size"] == 1 and large["vae_tile_batch_size"] == 1
    for total, free in [(16, 14), (48, 8)]:
        profile = select_runtime_profile(total * gib, free * gib)
        assert not profile["keep_models_loaded"] and profile["tile_batch_size"] == 1
    assert not select_runtime_profile(48 * gib, 43 * gib, "low_memory")["gpu_pipeline"]
    with pytest.raises(RuntimeError, match="空闲显存"):
        select_runtime_profile(48 * gib, 8 * gib, "resident")


def test_residency_loads_each_component_once_without_offload_or_empty_cache():
    components = [SimpleNamespace(model=Mock(), load_device="cuda") for _ in range(3)]
    model = VOSR2Model(
        *components, {"layer_dinov2b_list": [17]}, keep_models_loaded=True
    )
    with patch("torch.cuda.empty_cache") as clear:
        for _ in range(3):
            for component in components:
                model._load(component)
    clear.assert_not_called()
    for component in components:
        component.model.to.assert_called_once_with("cuda")


class ToyVAE:
    latents_mean = [0, 0, 0]
    latents_std = [1, 1, 1]

    def __init__(self):
        self.encode_batches = []
        self.decode_batches = []

    def encode(self, x):
        self.encode_batches.append(len(x))
        latent = F.avg_pool2d(x, 8)
        return SimpleNamespace(latent_dist=SimpleNamespace(mode=lambda: latent))

    def decode(self, z):
        self.decode_batches.append(len(z))
        return SimpleNamespace(sample=z.repeat_interleave(8, 2).repeat_interleave(8, 3))


@pytest.mark.parametrize("images", [1, 2])
def test_batched_vae_preserves_each_image_and_gaussian_blending(images):
    x = torch.rand(images, 3, 96, 160, generator=torch.Generator().manual_seed(17))
    old, new = ToyVAE(), ToyVAE()
    a, mean, std = tiled_encode_latent(old, x, 32, 8)
    b, m2, s2 = tiled_encode_latent(new, x, 32, 8, batch_size=4)
    torch.testing.assert_close(a, b, rtol=0, atol=1e-6)
    decoded_a = tiled_decode_latent(old, a, mean, std, 32, 8)
    decoded_b = tiled_decode_latent(new, b, m2, s2, 32, 8, batch_size=4)
    torch.testing.assert_close(decoded_a, decoded_b, rtol=0, atol=1e-6)
    assert len(new.encode_batches) < len(old.encode_batches)
    assert len(new.decode_batches) < len(old.decode_batches)
    assert max(new.encode_batches) == 4 * images


class ToyModel:
    dit_patcher = SimpleNamespace(load_device=torch.device("cpu"))

    def __init__(self):
        self.vision_calls = []
        self.dit_calls = []

    def encode_tiled(self, x, *_):
        return F.avg_pool2d(x, 8), None, None

    def vision_features(self, x):
        self.vision_calls.append(len(x))
        return [x.mean(dim=(2, 3)).unsqueeze(1)]

    def dit_velocity(self, x, _a, _b, features):
        self.dit_calls.append(len(x))
        return x[:, :3] * 0.2 + features[0].mean(dim=(1, 2)).view(-1, 1, 1, 1) * 0.1

    def decode_tiled(self, z, *_):
        return z.repeat_interleave(8, 2).repeat_interleave(8, 3).clamp(-1, 1)


@pytest.mark.parametrize("batch", [2, 4, 7])
def test_dino_dit_batching_keeps_global_noise_tile_order_and_pixels(batch):
    x = torch.rand(2, 48, 80, 3, generator=torch.Generator().manual_seed(31))
    old, new = ToyModel(), ToyModel()
    settings = dict(
        upscale=2,
        seed=42,
        color_alignment="wavelet",
        tile_size=32,
        tile_overlap=8,
        vae_tile_size=32,
        vae_tile_overlap=8,
    )
    a = run_vosr2(old, x, **settings)
    b = run_vosr2(new, x, **settings, tile_batch_size=batch, gpu_pipeline=True)
    torch.testing.assert_close(a, b, rtol=0, atol=1e-6)
    assert len(new.vision_calls) < len(old.vision_calls)
    assert len(new.dit_calls) < len(old.dit_calls)
    assert max(new.dit_calls) <= batch
