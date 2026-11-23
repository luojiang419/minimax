import importlib.metadata
import logging
import math
import time
from dataclasses import dataclass

import torch

import comfy.model_management
import comfy.patcher_extension


LOG = logging.getLogger(__name__)

BLOCK_SIZE = 64
HEAD_DIM = 128
PRODUCER_CHUNK = 4096
VSA_CUBE = (4, 4, 4)
WRAPPER_KEY = "fast_h3_vsa"
RUNTIME_KEY = "fast_h3_vsa_runtime"
CALL_STATE_KEY = "fast_h3_vsa_call_state"
_MISSING = object()


@dataclass(frozen=True)
class VSAConfig:
    keep_ratio: float
    min_tokens: int
    strict: bool
    allow_unsupported_conditioning: bool
    verbose: bool


class VSARuntime:
    def __init__(self, config):
        self.config = config
        self.depth = 0
        self.producer_stats = {}
        self.last_summary = None
        self._reset_counts()

    def _reset_counts(self):
        self.kernel_calls = 0
        self.dense_fallbacks = 0
        self.errors = 0
        self.sequence_tokens = 0
        self.padded_tokens = 0
        self.started_at = None

    def begin_run(self):
        if self.depth == 0:
            self.producer_stats.clear()
            self._reset_counts()
            self.started_at = time.perf_counter()
        self.depth += 1

    def finish_run(self):
        self.depth -= 1
        if self.depth > 0:
            return
        elapsed = time.perf_counter() - self.started_at if self.started_at is not None else 0.0
        self.last_summary = {
            "kernel_calls": self.kernel_calls,
            "dense_fallbacks": self.dense_fallbacks,
            "errors": self.errors,
            "sequence_tokens": self.sequence_tokens,
            "padded_tokens": self.padded_tokens,
            "elapsed_seconds": elapsed,
        }
        LOG.warning(
            "[FastH3 VSA] run complete: kernel_calls=%d dense_fallbacks=%d errors=%d "
            "sequence=%d padded=%d elapsed=%.2fs",
            self.kernel_calls,
            self.dense_fallbacks,
            self.errors,
            self.sequence_tokens,
            self.padded_tokens,
            elapsed,
        )
        self.producer_stats.clear()


class VSACallState:
    def __init__(self, layout):
        self.layout = layout
        self.plans = {}
        self.rope_cache = {}

    def plan(self, device):
        key = str(device)
        plan = self.plans.get(key)
        if plan is None:
            plan = _build_vsa_plan(self.layout, device)
            self.plans[key] = plan
        return plan

    def rope(self, rope_freqs, plan):
        key = (id(rope_freqs), id(plan))
        cached = self.rope_cache.get(key)
        if cached is not None:
            return cached
        padded = rope_freqs.new_zeros((1, plan["padded_tokens"]) + tuple(rope_freqs.shape[2:]))
        padded[0, plan["inverse"]] = rope_freqs[0]
        self.rope_cache[key] = padded
        return padded


def _kitchen_backend():
    import comfy_kitchen
    from comfy_kitchen.backends import cuda

    if not callable(getattr(comfy_kitchen, "sol_attn", None)):
        raise RuntimeError("the installed comfy-kitchen build has no sol_attn API")
    if not callable(getattr(cuda, "sol_attn_chunked", None)):
        raise RuntimeError("the installed comfy-kitchen CUDA backend has no sol_attn_chunked API")
    if not getattr(cuda, "_EXT_AVAILABLE", False):
        error = getattr(cuda, "_EXT_ERROR", None)
        raise RuntimeError(f"the Comfy Kitchen native CUDA extension is unavailable: {error}")
    extension = getattr(cuda, "_C", None)
    required = ("sol_attn_plan", "sol_producer_begin", "sol_producer_chunk", "sol_attn_core")
    missing = [name for name in required if not callable(getattr(extension, name, None))]
    if missing:
        raise RuntimeError("the Comfy Kitchen native CUDA extension is missing: " + ", ".join(missing))
    return comfy_kitchen, cuda


def _model_details(model):
    diffusion_model = model.get_model_object("diffusion_model")
    blocks = getattr(diffusion_model, "blocks", None)
    if not hasattr(diffusion_model, "rope_freqs") or blocks is None:
        raise RuntimeError("FastH3 VSA requires ComfyUI's native MiniMax H3 model")
    if len(blocks) != 50:
        raise RuntimeError(f"FastH3 VSA expected 50 H3 blocks, found {len(blocks)}")
    missing = []
    bad_heads = []
    for index, block in enumerate(blocks):
        attention = getattr(block, "attn", None)
        if attention is None or not hasattr(attention, "to_gate_compress"):
            missing.append(index)
            continue
        if getattr(attention, "head_dim", None) != HEAD_DIM:
            bad_heads.append(index)
    if missing:
        raise RuntimeError(
            "FastH3 VSA gate layers are missing from blocks "
            f"{missing[:8]}{'...' if len(missing) > 8 else ''}; restart with the FastH3 core compatibility patch"
        )
    if bad_heads:
        raise RuntimeError(f"FastH3 VSA requires head_dim 128; incompatible blocks: {bad_heads[:8]}")
    return diffusion_model, blocks


def _backend_report(model):
    _kitchen_backend()
    version = importlib.metadata.version("comfy-kitchen")
    if not torch.cuda.is_available():
        raise RuntimeError("FastH3 VSA requires CUDA")
    device = torch.device(model.load_device)
    if device.type != "cuda":
        raise RuntimeError(f"FastH3 VSA requires a CUDA model device, found {device}")
    capability = torch.cuda.get_device_capability(device)
    if capability < (8, 0):
        raise RuntimeError(f"Comfy Kitchen Sol-Attn requires SM80 or newer, found SM{capability[0]}{capability[1]}")
    return version, torch.cuda.get_device_name(device), capability


def inspect_vsa_model(model):
    lines = []
    try:
        _, blocks = _model_details(model)
        lines.append(f"FastH3 gates: ready ({len(blocks)}/{len(blocks)} blocks)")
    except Exception as exc:
        lines.append(f"FastH3 gates: not ready ({exc})")
    try:
        version, device_name, capability = _backend_report(model)
        lines.append(f"Comfy Kitchen: {version}, VSA APIs present")
        lines.append(f"CUDA: {device_name}, SM{capability[0]}{capability[1]}")
    except Exception as exc:
        lines.append(f"Comfy Kitchen VSA: not ready ({exc})")
    runtime = (getattr(model, "model_options", {}) or {}).get("transformer_options", {}).get(RUNTIME_KEY)
    if isinstance(runtime, VSARuntime):
        lines.append(
            f"Patch: active, keep={runtime.config.keep_ratio * 100:.1f}%, "
            f"strict={runtime.config.strict}, min_tokens={runtime.config.min_tokens}"
        )
        if runtime.last_summary is not None:
            lines.append(f"Last run: {runtime.last_summary}")
    else:
        lines.append("Patch: not applied")
    return "\n".join(lines)


def _validate_layout(layout, allow_unsupported):
    if not hasattr(layout, "segments") or not hasattr(layout, "signature") or not hasattr(layout, "seq_len"):
        raise RuntimeError("FastH3 VSA did not receive a native MiniMax H3 PackedLayout")
    segments = list(layout.segments)
    if not segments or segments[-1][2] != "video":
        raise RuntimeError("FastH3 VSA requires the target video to be the last packed segment")
    unsupported = sorted({kind for _, _, kind in segments} - {"text", "audio", "video"})
    if unsupported and not allow_unsupported:
        raise RuntimeError(
            "the FastH3 preview checkpoint is T2VA-only; unsupported packed segments: "
            + ", ".join(unsupported)
        )


def _build_vsa_plan(layout, device):
    text_len, latent_t, latent_h, latent_w, _ = (int(value) for value in layout.signature)
    del text_len
    grid = (latent_t, latent_h // 2, latent_w // 2)
    tiles = []
    prefix_tiles = 0
    for start, stop, kind in layout.segments:
        start, stop = int(start), int(stop)
        count = stop - start
        if kind != "video":
            tile_count = math.ceil(count / BLOCK_SIZE)
            segment = torch.full((tile_count, BLOCK_SIZE), -1, dtype=torch.int64, device=device)
            segment.view(-1)[:count] = torch.arange(start, stop, dtype=torch.int64, device=device)
            tiles.append(segment)
            prefix_tiles += tile_count
            continue

        if grid[0] * grid[1] * grid[2] != count:
            raise RuntimeError(f"FastH3 VSA video segment has {count} rows but its grid is {grid}")
        cube_t, cube_h, cube_w = VSA_CUBE
        padded_t = math.ceil(grid[0] / cube_t) * cube_t
        padded_h = math.ceil(grid[1] / cube_h) * cube_h
        padded_w = math.ceil(grid[2] / cube_w) * cube_w
        padded = torch.full((padded_t, padded_h, padded_w), -1, dtype=torch.int64, device=device)
        padded[:grid[0], :grid[1], :grid[2]] = torch.arange(start, stop, dtype=torch.int64, device=device).view(grid)
        cubes = (
            padded.view(padded_t // cube_t, cube_t, padded_h // cube_h, cube_h, padded_w // cube_w, cube_w)
            .permute(0, 2, 4, 1, 3, 5)
            .reshape(-1, BLOCK_SIZE)
        )
        order = torch.argsort((cubes < 0).to(torch.int8), dim=1, stable=True)
        tiles.append(torch.gather(cubes, 1, order))

    tiled = torch.cat(tiles)
    source = tiled.flatten()
    live = source >= 0
    inverse = torch.empty(int(layout.seq_len), dtype=torch.int64, device=device)
    inverse[source[live]] = torch.nonzero(live, as_tuple=False).flatten()
    return {
        "source": source,
        "inverse": inverse,
        "block_len": (tiled >= 0).sum(dim=1).to(torch.int32),
        "prefix_tiles": prefix_tiles,
        "padded_tokens": int(source.numel()),
        "original_tokens": int(layout.seq_len),
    }


def _padded_chunk(x, plan, start, count):
    source = plan["source"][start:start + count]
    return x[source.clamp_min(0)] * (source >= 0).unsqueeze(1).to(x.dtype)


def _dense_or_error(runtime, stock_forward, reason, x, rope_freqs, transformer_options, expected=False):
    runtime.dense_fallbacks += 1
    if runtime.config.strict and not expected:
        runtime.errors += 1
        raise RuntimeError(f"FastH3 VSA could not run: {reason}")
    if runtime.config.verbose:
        LOG.warning("[FastH3 VSA] dense fallback: %s", reason)
    return stock_forward(x, rope_freqs=rope_freqs, transformer_options=transformer_options)


def _producer_forward(index, module, stock_forward, runtime, cuda_backend):
    def forward(x, rope_freqs=None, transformer_options={}):
        if x.shape[0] < runtime.config.min_tokens:
            return _dense_or_error(
                runtime,
                stock_forward,
                f"sequence {x.shape[0]} is below min_tokens={runtime.config.min_tokens}",
                x,
                rope_freqs,
                transformer_options,
                expected=True,
            )
        if x.device.type != "cuda":
            return _dense_or_error(runtime, stock_forward, "input is not on CUDA", x, rope_freqs, transformer_options)
        if x.dtype != torch.bfloat16:
            return _dense_or_error(runtime, stock_forward, f"input dtype is {x.dtype}, expected bfloat16", x, rope_freqs, transformer_options)
        if x.dim() != 2 or rope_freqs is None:
            return _dense_or_error(runtime, stock_forward, "missing H3 token rows or RoPE table", x, rope_freqs, transformer_options)

        call_state = transformer_options.get(CALL_STATE_KEY)
        if not isinstance(call_state, VSACallState):
            return _dense_or_error(runtime, stock_forward, "the H3 layout wrapper is inactive", x, rope_freqs, transformer_options)

        try:
            plan = call_state.plan(x.device)
            token_count = plan["padded_tokens"]
            heads = int(module.heads)
            head_dim = int(module.head_dim)
            gate = module.to_gate_compress
            padded_rope = call_state.rope(rope_freqs, plan)
            q_weight = comfy.model_management.cast_to(module.q_norm.weight, device=x.device)
            k_weight = comfy.model_management.cast_to(module.k_norm.weight, device=x.device)
            coarse_gate = x.new_empty((1, token_count, heads, head_dim))

            def chunks():
                for offset in range(0, token_count, PRODUCER_CHUNK):
                    padded_x = _padded_chunk(x, plan, offset, PRODUCER_CHUNK)
                    coarse_gate.view(token_count, heads * head_dim)[offset:offset + padded_x.shape[0]] = gate(padded_x)
                    yield module.qkv_proj(padded_x)

            previous = runtime.producer_stats.get((index, token_count))
            out, kmean, vscale = cuda_backend.sol_attn_chunked(
                chunks,
                token_count,
                heads,
                padded_rope,
                (q_weight, k_weight),
                kmean=None if previous is None else previous[0],
                vscale=None if previous is None else previous[1],
                topk_ratio=runtime.config.keep_ratio,
                sink_blocks=[0, plan["prefix_tiles"]],
                sink_q=[0, plan["prefix_tiles"]],
                rope_eps=module.q_norm.eps,
                tail=False,
                block_len=plan["block_len"],
                coarse_gate=coarse_gate,
            )
            runtime.producer_stats[(index, token_count)] = (kmean, vscale)
            runtime.kernel_calls += 1
            runtime.sequence_tokens = plan["original_tokens"]
            runtime.padded_tokens = token_count
            if runtime.config.verbose and runtime.kernel_calls == 1:
                LOG.warning(
                    "[FastH3 VSA] kernel active: sequence=%d padded=%d prefix_tiles=%d "
                    "video_keep=%.1f%% block=%d",
                    plan["original_tokens"],
                    token_count,
                    plan["prefix_tiles"],
                    runtime.config.keep_ratio * 100.0,
                    BLOCK_SIZE,
                )
            out = out.view(token_count, heads * head_dim)[plan["inverse"]]
            return module.out_proj(out)
        except Exception as exc:
            runtime.errors += 1
            if runtime.config.strict:
                raise RuntimeError(f"FastH3 VSA block {index} failed") from exc
            LOG.exception("[FastH3 VSA] block %d failed; using dense attention", index)
            return _dense_or_error(
                runtime,
                stock_forward,
                f"kernel error in block {index}: {exc}",
                x,
                rope_freqs,
                transformer_options,
            )

    return forward


def _runtime_from_model_options(model_options):
    return (model_options or {}).get("transformer_options", {}).get(RUNTIME_KEY)


def _outer_sample_wrapper(
    executor,
    noise,
    latent_image,
    sampler,
    sigmas,
    denoise_mask=None,
    callback=None,
    disable_pbar=False,
    seed=None,
    latent_shapes=None,
):
    runtime = _runtime_from_model_options(getattr(executor.class_obj, "model_options", None))
    if not isinstance(runtime, VSARuntime):
        return executor(
            noise,
            latent_image,
            sampler,
            sigmas,
            denoise_mask,
            callback,
            disable_pbar,
            seed,
            latent_shapes=latent_shapes,
        )
    runtime.begin_run()
    try:
        return executor(
            noise,
            latent_image,
            sampler,
            sigmas,
            denoise_mask,
            callback,
            disable_pbar,
            seed,
            latent_shapes=latent_shapes,
        )
    finally:
        runtime.finish_run()


def _diffusion_model_wrapper(
    executor,
    x,
    timestep,
    context,
    transformer_options=None,
    minimax_payload=None,
    **kwargs,
):
    options = transformer_options if transformer_options is not None else {}
    runtime = options.get(RUNTIME_KEY)
    if not isinstance(runtime, VSARuntime):
        return executor(x, timestep, context, options, minimax_payload=minimax_payload, **kwargs)
    payload = minimax_payload or {}
    layout = payload.get("layout")
    if layout is None:
        raise RuntimeError("FastH3 VSA requires the PackedLayout prepared by native MiniMax H3 conditioning")
    _validate_layout(layout, runtime.config.allow_unsupported_conditioning)

    ephemeral = runtime.depth == 0
    if ephemeral:
        runtime.begin_run()
    previous = options.get(CALL_STATE_KEY, _MISSING)
    options[CALL_STATE_KEY] = VSACallState(layout)
    try:
        return executor(x, timestep, context, options, minimax_payload=minimax_payload, **kwargs)
    finally:
        if previous is _MISSING:
            options.pop(CALL_STATE_KEY, None)
        else:
            options[CALL_STATE_KEY] = previous
        if ephemeral:
            runtime.finish_run()


def _reject_multigpu_clone(_source, _clone):
    raise RuntimeError("FastH3 VSA preview currently supports one GPU only; remove the MultiGPU node")


def apply_vsa_patch(
    model,
    *,
    keep_percent,
    min_tokens,
    strict,
    allow_unsupported_conditioning,
    verbose,
):
    if not 0.0 < keep_percent <= 100.0:
        raise ValueError("keep_percent must be in (0, 100]")
    _, cuda_backend = _kitchen_backend()
    _, blocks = _model_details(model)
    version, device_name, capability = _backend_report(model)

    if model.get_additional_models_with_key("multigpu"):
        raise RuntimeError("FastH3 VSA preview currently supports one GPU only; remove the MultiGPU node")

    conflicts = [
        name for name in getattr(model, "object_patches", {})
        if name.startswith("diffusion_model.blocks.") and name.endswith(".attn.forward")
    ]
    if conflicts:
        raise RuntimeError("remove other MiniMax H3 attention patch nodes before FastH3 VSA")
    if model.get_wrappers(comfy.patcher_extension.WrappersMP.DIFFUSION_MODEL, WRAPPER_KEY):
        raise RuntimeError("FastH3 VSA is already applied to this model")

    config = VSAConfig(
        keep_ratio=keep_percent / 100.0,
        min_tokens=min_tokens,
        strict=strict,
        allow_unsupported_conditioning=allow_unsupported_conditioning,
        verbose=verbose,
    )
    runtime = VSARuntime(config)
    patched = model.clone()
    model_options = dict(getattr(patched, "model_options", {}) or {})
    transformer_options = dict(model_options.get("transformer_options", {}) or {})
    model_options["transformer_options"] = transformer_options
    transformer_options[RUNTIME_KEY] = runtime
    patched.model_options = model_options

    patched.add_wrapper_with_key(
        comfy.patcher_extension.WrappersMP.OUTER_SAMPLE,
        WRAPPER_KEY,
        _outer_sample_wrapper,
    )
    patched.add_wrapper_with_key(
        comfy.patcher_extension.WrappersMP.DIFFUSION_MODEL,
        WRAPPER_KEY,
        _diffusion_model_wrapper,
    )
    patched.add_callback_with_key(
        comfy.patcher_extension.CallbacksMP.ON_DEEPCLONE_MULTIGPU,
        WRAPPER_KEY,
        _reject_multigpu_clone,
    )
    for index, block in enumerate(blocks):
        attention = block.attn
        path_key = f"diffusion_model.blocks.{index}.attn.forward"
        patched.add_object_patch(
            path_key,
            _producer_forward(index, attention, attention.forward, runtime, cuda_backend),
        )

    report = "\n".join(
        [
            "FastH3 VSA preflight: ready",
            f"Comfy Kitchen: {version}, native VSA APIs present",
            f"CUDA: {device_name}, SM{capability[0]}{capability[1]}",
            f"Gate layers: {len(blocks)}/{len(blocks)}",
            f"VSA: keep={keep_percent:.1f}%, sparsity={100.0 - keep_percent:.1f}%, tile={BLOCK_SIZE}",
            f"Failure mode: {'error' if strict else 'dense fallback'}",
            "Checkpoint scope: T2VA preview",
        ]
    )
    LOG.warning("[FastH3 VSA] patch ready: keep=%.1f%% blocks=%d strict=%s", keep_percent, len(blocks), strict)
    return patched, report
