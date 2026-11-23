"""Slop 示例内嵌图：保留作者 Director/Guide 与采样核心，使用工作台文件和队列管理。"""
from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

from .moss_runtime import MossClient
from .comfy_client import ComfyError


def adapt(graph, req):
    graph = copy.deepcopy(graph)
    native = graph['104']['inputs']
    if req.depth_control:
        raise ValueError('Slop 作者 Director 工作流不支持深度控制，请切换默认 H3 工作流')
    if req.mode == 'references':
        mode = 'REF2VA'
        items = ([{'type': 'image', 'value': name, 'slot': i} for i, name in enumerate(req.reference_images)]
                 + [{'type': 'video', 'value': name, 'slot': i} for i, name in enumerate(req.reference_videos)]
                 + [{'type': 'audio', 'value': name, 'slot': i} for i, name in enumerate(req.reference_audios)])
    else:
        mode = 'FL2VA' if req.first_frame and req.last_frame else 'I2VA' if req.first_frame else 'L2VA' if req.last_frame else 'T2VA'
        items = [{'type': 'image', 'value': name, 'slot': slot} for slot, name in enumerate((req.first_frame, req.last_frame)) if name]
    graph['director'] = {'class_type': 'MiniMaxH3Director', 'inputs': {
        'mode': mode, 'prompt': req.prompt, 'external_prompt_overwrite': req.prompt,
        'width': native['width'], 'height': native['height'],
        'external_width_overwrite': native['width'], 'external_height_overwrite': native['height'],
        'duration': req.duration, 'frame_rate': 24.0, 'ref_image_size': 'match',
        'builder_state': '', 'timeline_data': json.dumps({'version': 1, 'items': items}),
        'ref2va_model' if mode == 'REF2VA' else 'fl2va_model': ['6', 0]}}
    graph['104'] = {'class_type': 'MiniMaxH3DirectorGuide', 'inputs': {
        'guide': ['director', 0], 'clip': ['13', 0], 'vae': ['11', 0], 'audio_vae': ['24', 0]}}
    graph['author_sigma'] = {'class_type': 'MiniMaxH3SigmaShift', 'inputs': {
        'model': ['director', 5], 'shift_video': 12.0, 'shift_audio': 3.0}}
    graph['author_attention'] = {'class_type': 'MiniMaxLowVRAMAttention', 'inputs': {
        'model': ['author_sigma', 0], 'head_chunks': 4}}
    graph['author_ffn'] = {'class_type': 'MiniMaxChunkFeedForward', 'inputs': {
        'model': ['author_attention', 0], 'chunks': 2, 'seq_threshold': 4096}}
    # 作者内存节点与工作台旧优化不能重复 patch 同一个 block。
    graph.pop('503', None)
    graph.pop('504', None)
    graph['16']['inputs']['model'] = ['author_ffn', 0]
    graph['9']['class_type'] = 'BasicScheduler'
    graph['9']['inputs'].update(model=['author_ffn', 0], scheduler='simple', denoise=1.0)
    graph['17']['inputs']['sampler_name'] = 'res_multistep'
    return graph


class FavoriteDirectorClient(MossClient):
    def check_h3_nodes(self, **kwargs):
        info = self._get_json('/object_info')
        names = ('MiniMaxH3Director', 'MiniMaxH3DirectorGuide', 'MiniMaxH3SigmaShift',
                 'MiniMaxLowVRAMAttention', 'MiniMaxChunkFeedForward', 'CreateVideo', 'SaveVideo')
        missing = [name for name in names if name not in info]
        return {'ok': not missing, 'missing': missing}

    def prepare_h3_models(self, prompt, emit=lambda *_: None, canceled=lambda: False):
        self.prepare_runtime(emit)
        self.ensure_running()

    def _copy_latest_video(self, prompt_id, started_at):
        from .config import WEB_OUTPUT_DIR
        base = (self.moss_root/'outputs/runtime/moss-backend/output').resolve()
        history = self._get_json('/history/'+prompt_id).get(prompt_id, {})
        for record in history.get('outputs', {}).values():
            for item in record.get('images', []) + record.get('videos', []):
                source = (base/item.get('subfolder', '')/item.get('filename', '')).resolve()
                if (item.get('type') == 'output' and source.is_relative_to(base)
                        and source.suffix.lower() in {'.mp4', '.webm', '.mov', '.mkv'} and source.is_file()):
                    WEB_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
                    target = WEB_OUTPUT_DIR/(prompt_id+source.suffix)
                    shutil.copy2(source, target)
                    return target
        raise ComfyError('Director 已结束，但本任务 history 未登记可用视频输出')

    def stage_inputs(self, req):
        from .config import COMFY_INPUT_DIR
        source_root = COMFY_INPUT_DIR.resolve()
        target_root = self.moss_root/'outputs/runtime/moss-backend/input'
        for name in [req.first_frame, req.last_frame, *req.reference_images, *req.reference_videos, *req.reference_audios]:
            if not name:
                continue
            source = (source_root/name).resolve()
            if not source.is_relative_to(source_root) or not source.is_file():
                raise ValueError('Director 素材路径无效')
            target = target_root/source.relative_to(source_root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
