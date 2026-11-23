import gc
import json
import re
from pathlib import Path
from types import SimpleNamespace

import torch
from safetensors import safe_open

from .models.dinov2 import build_dinov2_vitl14
from .models.lightningdit import LightningDiT
from .models.qwenimage_vae2d import AutoencoderKLQwenImage2D

REQUIRED_ARGS = {
    "ae_type": "qwen",
    "dim": 1536,
    "depth": 36,
    "num_heads": 24,
    "patch_size": 2,
    "enc_type": "dinov2l",
    "enc_dim": 1024,
    "layer_dinov2b_list": [17],
    "auxiliary_time_cond": False,
    "distill_type": "onestep",
}

# DiT construction params that must be present in args.json but whose value is
# taken from the checkpoint rather than pinned by REQUIRED_ARGS.
DIT_ARG_KEYS = (
    "mlp_ratio",
    "use_qknorm",
    "use_swiglu",
    "use_rope",
    "use_rmsnorm",
    "encdim_ratio",
    "resolution",
)

# Known training-only key patterns that may be present in an EMA/distillation
# checkpoint but have no corresponding module in the inference-only LightningDiT
# above (e.g. an EMA wrapper's step counter). Extend this list, don't relax
# strict loading, if a real checkpoint surfaces another such key.
_TRAINING_ONLY_KEY_PATTERNS = (
    re.compile(r"^n_averaged$"),
    re.compile(r"^step_count$"),
    re.compile(r"^decay$"),
)
_STRIPPABLE_PREFIXES = ("module.", "_orig_mod.", "ema_model.")


class VOSR2LoadError(RuntimeError):
    """Raised for any missing file, incompatible config, or malformed state dict."""


def _load_args_json(bundle_dir: Path) -> dict:
    args_path = bundle_dir / "args.json"
    if not args_path.is_file():
        raise VOSR2LoadError(
            f"VOSR2 model bundle at {bundle_dir} is missing args.json."
        )
    with open(args_path, "r") as f:
        args = json.load(f)

    for key, expected in REQUIRED_ARGS.items():
        actual = args.get(key)
        if actual != expected:
            raise VOSR2LoadError(
                f"VOSR2 model bundle at {bundle_dir} has an incompatible config: "
                f"expected {key}={expected!r}, got {actual!r}. VOSR2 v1 supports only "
                f"the VOSR 2.0 one-step 1.4B checkpoint."
            )
    missing = [k for k in DIT_ARG_KEYS if k not in args]
    if missing:
        raise VOSR2LoadError(
            f"VOSR2 model bundle at {bundle_dir}'s args.json is missing required field(s): {missing}."
        )
    return args


def _strip_key(key: str) -> str | None:
    """Apply the prefix-stripping / drop rules to one checkpoint key.

    Returns the cleaned key, or ``None`` if this key should be dropped (a known
    training-only artifact with no corresponding module, e.g. an EMA wrapper's
    step counter).
    """
    stripped = key
    for prefix in _STRIPPABLE_PREFIXES:
        if stripped.startswith(prefix):
            stripped = stripped[len(prefix) :]
            break
    if any(pattern.match(stripped) for pattern in _TRAINING_ONLY_KEY_PATTERNS):
        return None
    return stripped


def _load_state_dict_lean(
    module: torch.nn.Module, path: Path, dtype: torch.dtype, source: Path
) -> None:
    """逐个映射并转换权重；meta 构造后以 assign=True 严格赋值，避免双份模型内存。"""
    sd: dict[str, torch.Tensor] = {}
    with safe_open(str(path), framework="pt", device="cpu") as f:
        for key in f.keys():  # noqa: SIM118 - safe_open 提供 keys()，但本身不可迭代。
            stripped = _strip_key(key)
            if stripped is None:
                continue
            sd[stripped] = f.get_tensor(key).to(dtype)

    missing, unexpected = module.load_state_dict(sd, strict=False, assign=True)
    if missing or unexpected:
        raise VOSR2LoadError(
            f"VOSR2 checkpoint at {source} does not match the expected {type(module).__name__} "
            f"architecture (missing={missing}, unexpected={unexpected})."
        )
    del sd
    gc.collect()


class VOSR2Model:
    """Runtime bundle: independently offloadable DiT/VAE/vision-encoder plus config.

    Exposes narrow operations (`vision_features`, `encode`, `denoise_one_step`,
    `decode`) rather than the raw modules, so callers never need to probe for
    capabilities on the wrapped components.
    """

    def __init__(self, dit_patcher, vae_patcher, vision_patcher, args: dict,
                 keep_models_loaded: bool = False, vae_tile_batch_size: int = 1):
        self.dit_patcher = dit_patcher
        self.vae_patcher = vae_patcher
        self.vision_patcher = vision_patcher
        self._active = None
        self.keep_models_loaded = keep_models_loaded
        self.vae_tile_batch_size = vae_tile_batch_size
        self._resident = set()
        self.args = args
        self.vision_layer_index = args["layer_dinov2b_list"][0]
        self.dinov2_size = args.get("dinov2_size", 448)

    def use_low_memory(self):
        self.keep_models_loaded = False
        self._active = None
        self._resident.clear()
        for patcher in (self.dit_patcher, self.vae_patcher, self.vision_patcher):
            patcher.model.to("cpu")
        torch.cuda.empty_cache()

    def _load(self, patcher):
        if self.keep_models_loaded:
            if id(patcher) not in self._resident:
                patcher.model.to(patcher.load_device)
                self._resident.add(id(patcher))
            return patcher.model, patcher.load_device
        if self._active is not patcher:
            if self._active is not None:
                self._active.model.to("cpu")
                torch.cuda.empty_cache()
            patcher.model.to(patcher.load_device)
            self._active = patcher
        return patcher.model, patcher.load_device

    def vision_features(self, lq_bchw_01: torch.Tensor) -> list:
        """lq_bchw_01: (B, 3, H, W) in [0, 1]. Returns a one-item list (fixed-index layer)."""
        model, device = self._load(self.vision_patcher)
        x = torch.nn.functional.interpolate(
            lq_bchw_01, size=(self.dinov2_size, self.dinov2_size), mode="bicubic"
        ).clamp(0.0, 1.0)
        mean = torch.tensor((0.485, 0.456, 0.406), device=device, dtype=x.dtype).view(
            1, 3, 1, 1
        )
        std = torch.tensor((0.229, 0.224, 0.225), device=device, dtype=x.dtype).view(
            1, 3, 1, 1
        )
        x = (x.to(device) - mean) / std
        feats = model.forward_intermediate_layer(
            x.to(model.pos_embed.dtype), self.vision_layer_index
        )
        return [feats]

    def encode(self, x_bchw_neg1_1: torch.Tensor):
        from . import tiled_vae

        model, device = self._load(self.vae_patcher)
        return tiled_vae.encode_latent(model, x_bchw_neg1_1.to(device))

    def encode_tiled(
        self, x_bchw_neg1_1: torch.Tensor, tile_size: int, tile_overlap: int
    ):
        from . import tiled_vae

        model, device = self._load(self.vae_patcher)
        return tiled_vae.encode_dispatch(
            model, x_bchw_neg1_1.to(device), tile_size, tile_overlap, self.vae_tile_batch_size
        )

    def decode(self, latent: torch.Tensor, latents_mean, latents_std) -> torch.Tensor:
        from . import tiled_vae

        model, device = self._load(self.vae_patcher)
        return tiled_vae.decode_latent(
            model, latent.to(device), latents_mean, latents_std
        )

    def decode_tiled(
        self,
        latent: torch.Tensor,
        latents_mean,
        latents_std,
        tile_size: int,
        tile_overlap: int,
    ) -> torch.Tensor:
        from . import tiled_vae

        model, device = self._load(self.vae_patcher)
        return tiled_vae.decode_dispatch(
            model, latent.to(device), latents_mean, latents_std, tile_size, tile_overlap,
            self.vae_tile_batch_size,
        )

    def dit_velocity(
        self, inp: torch.Tensor, t_cur: float, t_next: float, venc_fea: list
    ) -> torch.Tensor:
        """Single DiT forward: predicted flow velocity for `inp = cat([lq_latent, z], dim=1)`."""
        model, device = self._load(self.dit_patcher)
        compute_dtype = model.t_embedder.mlp[0].weight.dtype
        inp = inp.to(device=device, dtype=compute_dtype)
        venc_fea = [f.to(device=device, dtype=compute_dtype) for f in venc_fea]
        b = inp.shape[0]
        t_cur_t = torch.full((b,), t_cur, device=device, dtype=compute_dtype)
        t_next_t = torch.full((b,), t_next, device=device, dtype=compute_dtype)
        return model.forward_flexible(inp, t_cur_t, t_next_t, venc_fea)

    def denoise_one_step(
        self, lq_latent: torch.Tensor, noise: torch.Tensor, venc_fea: list
    ) -> torch.Tensor:
        """One Euler flow-matching update from t=1 to t=0 (VOSR2 is a one-step model)."""
        device = self.dit_patcher.load_device
        z = noise.to(device)
        u = self.dit_velocity(
            torch.cat([lq_latent.to(device), z], dim=1), 1.0, 0.0, venc_fea
        )
        return z - u


def load_vosr2(bundle_dir: Path, dtype: str = "fp16", *,
               keep_models_loaded: bool = False, vae_tile_batch_size: int = 1) -> VOSR2Model:
    args = _load_args_json(bundle_dir)
    dit_weight_path = bundle_dir / "checkpoints/ema_model.safetensors"
    vae_dir = bundle_dir / "Qwen-Image-vae-2d"
    vision_path = bundle_dir / "dinov2_vitl14_pretrain.pth"
    compute_dtype = {"fp16": torch.float16, "bf16": torch.bfloat16}[dtype]
    load_device = torch.device("cuda")
    with torch.inference_mode(False):
        base_channels = 16  # Qwen 2D VAE latent channels
        with torch.device("meta"):
            dit = LightningDiT(
                input_size=args["resolution"] // 8,
                patch_size=args["patch_size"],
                in_channels=2 * base_channels,
                out_channels=base_channels,
                hidden_size=args["dim"],
                depth=args["depth"],
                num_heads=args["num_heads"],
                mlp_ratio=args["mlp_ratio"],
                z_dims=args["enc_dim"],
                encdim_ratio=args["encdim_ratio"],
                auxiliary_time_cond=args["auxiliary_time_cond"],
                use_qknorm=args["use_qknorm"],
                use_swiglu=args["use_swiglu"],
                use_rope=args["use_rope"],
                use_rmsnorm=args["use_rmsnorm"],
                num_fused_layers=len(args["layer_dinov2b_list"]),
            )
        _load_state_dict_lean(dit, dit_weight_path, compute_dtype, dit_weight_path)
        # .to() is a no-op for tensors already at compute_dtype (everything the
        # checkpoint covered); this only touches whatever _load_state_dict_lean
        # didn't -- e.g. non-persistent buffers absent from the checkpoint.
        dit = dit.eval().to(compute_dtype)
        for p in dit.parameters():
            p.requires_grad_(False)

        with torch.device("meta"):
            vae = AutoencoderKLQwenImage2D.from_config_dict(
                json.loads((vae_dir / "config.json").read_text(encoding="utf-8"))
            )
        _load_state_dict_lean(
            vae, vae_dir / "diffusion_pytorch_model.safetensors", torch.float32, vae_dir
        )
        vae = (
            vae.eval().float()
        )  # Qwen VAE runs in fp32; see VOSR2.md "Device, dtype, and memory".
        for p in vae.parameters():
            p.requires_grad_(False)

        with torch.device("meta"):
            vision_encoder = build_dinov2_vitl14()
        state = torch.load(
            vision_path, map_location="cpu", weights_only=True, mmap=True
        )
        vision_encoder.load_state_dict(
            {key: value.to(compute_dtype) for key, value in state.items()},
            strict=True,
            assign=True,
        )
        del state
        vision_encoder = vision_encoder.eval().to(compute_dtype)
        for p in vision_encoder.parameters():
            p.requires_grad_(False)

    patchers = [
        SimpleNamespace(model=model, load_device=load_device)
        for model in (dit, vae, vision_encoder)
    ]
    return VOSR2Model(*patchers, args, keep_models_loaded, vae_tile_batch_size)
