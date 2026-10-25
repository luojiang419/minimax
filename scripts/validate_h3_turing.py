"""验证真实 H3 的 SM75/FP32 兼容计算及 INT8 权重，不提交生成任务。"""
from __future__ import annotations

import argparse
import gc
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def validate(comfy: Path, package_site: Path, checkpoints: list[Path], output: Path, all_blocks=False):
    sys.path[:0] = [str(package_site), str(comfy), str(comfy / 'custom_nodes/H3-Optimizations')]
    sys.argv = [sys.argv[0]]
    import torch
    import comfy.model_management as manager
    import comfy.ops as ops
    import comfy.supported_models as supported
    from comfy.ldm.minimax.model import DiTBlock
    from h3_optimizations.memory.config import ActivationMemoryConfig
    from h3_optimizations.memory.forward import make_forward
    from h3_optimizations.qkv.int8 import HeldConvRotINT8QKV, ConvRotINT8BindingError
    from h3_optimizations.kitchen_qkv import ChunkedKitchenQKVProjector
    from h3_optimizations import apply as optimization
    from h3_optimizations.qkv.formats import inspect_h3_linears
    from h3_optimizations.plan import H3OptimizationPlan, MemoryRequest
    from safetensors import safe_open

    device = torch.device('cuda', torch.cuda.current_device())
    results = {'gpu': torch.cuda.get_device_name(device), 'actual_capability': torch.cuda.get_device_capability(device),
               'sm75_hardware_generation_tested': False, 'selection': [], 'checkpoints': []}
    for capability, name in [((7, 5), 'RTX 2070'), ((8, 6), 'RTX 3060'), ((8, 9), 'RTX 4070'), ((12, 0), 'RTX 5070')]:
        properties = SimpleNamespace(major=capability[0], minor=capability[1], name=name)
        with patch.object(torch.cuda, 'get_device_capability', return_value=capability), \
                patch.object(torch.cuda, 'get_device_properties', return_value=properties), \
                patch.object(torch.cuda, 'is_bf16_supported', return_value=capability[0] >= 8):
            config = supported.MiniMaxH3({})
            dtype = manager.unet_dtype(device, model_params=1, supported_dtypes=config.supported_inference_dtypes)
            manual = manager.unet_manual_cast(None, device, config.supported_inference_dtypes)
            expected = torch.float32 if capability == (7, 5) else torch.bfloat16
            expected_manual = expected
            assert dtype == expected and manual == expected_manual, (capability, dtype, manual)
            with patch.object(manager.args, 'fp32_unet', True):
                assert manager.unet_dtype(device, supported_dtypes=config.supported_inference_dtypes) == torch.float32
            results['selection'].append({'capability': capability, 'dtype': str(dtype), 'manual_cast': str(manual), 'explicit_fp32_preserved': True})

    torch.manual_seed(221)
    for checkpoint in checkpoints:
        with safe_open(str(checkpoint), framework='pt', device='cpu') as archive:
            table = archive.get_tensor('adaln_t_table')
            count = max(int(key.split('.')[1]) for key in archive.keys() if key.startswith('blocks.')) + 1 if all_blocks else 1
        timestep = table[table.shape[0] // 2:table.shape[0] // 2 + 1].to(device, dtype=torch.float32)
        del table
        block_results = []
        sample = None
        for index in range(count):
            prefix = f'blocks.{index}.'
            with safe_open(str(checkpoint), framework='pt', device='cpu') as archive:
                state = {key[len(prefix):]: archive.get_tensor(key) for key in archive.keys() if key.startswith(prefix)}
            hidden = state['attn.qkv_proj.weight'].shape[1]
            inner = state['attn.qkv_proj.weight'].shape[0] // 3
            t_dim = state['adaln_proj.linear.weight'].shape[1]
            block = DiTBlock(hidden, inner // 128, 128, state['mlp.fc2.weight'].shape[1], t_dim,
                            1e-5, 1e-5, apply_silu=False, adaln_dtype=torch.float32, dtype=torch.float32,
                            device='cpu', operations=ops.mixed_precision_ops(compute_dtype=torch.float32))
            block.load_state_dict(state, strict=True)
            del state
            block.to(device)
            if sample is None:
                sample = torch.randn(48, hidden, device=device, dtype=torch.float32) * 0.1
            with torch.inference_mode():
                # 重现原始绑定拒绝，再验证策略与运行时均改走 FP32 兼容路径。
                if index == 0:
                    try:
                        with HeldConvRotINT8QKV(block.attn, sample.float()):
                            raise AssertionError('FP32 must not enter ConvRot')
                    except ConvRotINT8BindingError:
                        pass
                    projector = ChunkedKitchenQKVProjector(chunk_rows=256, stream_output=True, streamed_q=True)
                    assert projector.try_project(block.attn, sample, None, layer_index=index, transformer_options={}) is None
                    model = SimpleNamespace(model_options={}, get_model_object=lambda _:None,
                                            model=SimpleNamespace(get_dtype_inference=lambda:torch.float32))
                    attention, qkv = optimization._resolve_dense(H3OptimizationPlan(memory=MemoryRequest()), model,
                                                                 inspect_h3_linears([block]), optimization.RuntimeEnvironment.detect())
                    assert qkv.provider_id == optimization.QKV_STANDARD and attention.projector is None, qkv
                    del projector, model, attention, qkv
                forward = make_forward(block, index, ActivationMemoryConfig(chunk_rows=16))
                value = forward(sample.clone(), timestep, [(0, 16, 0), (16, 32, 1), (32, 48, 2)], None)
                assert value.dtype == torch.float32 and torch.isfinite(value).all(), (checkpoint.name, index, 'block')
                torch.cuda.synchronize(device)
                block_results.append({'index': index, 'finite': True, 'max_abs': float(value.abs().max())})
                sample = value
                print(f'{checkpoint.name} block {index + 1}/{count}: finite FP32 with INT8 weights', flush=True)
            del block, value, forward
            gc.collect()
            torch.cuda.empty_cache()
        results['checkpoints'].append({'model': checkpoint.name, 'fp32_standard_qkv_selected': True,
                                       'fp32_provider_declines_without_binding_error': True, 'memory_optimized_blocks_fp32': block_results})
        del sample, timestep
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(results, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(results, indent=2), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--comfy-dir', type=Path, required=True)
    parser.add_argument('--package-site', type=Path, required=True)
    parser.add_argument('--checkpoint', type=Path, action='append', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--all-blocks', action='store_true', help='依次验证并传递全部 Transformer 块的输出')
    args = parser.parse_args()
    validate(args.comfy_dir.resolve(), args.package_site.resolve(), [p.resolve() for p in args.checkpoint], args.output.resolve(), args.all_blocks)
