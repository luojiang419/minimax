"""可选 MiniMax Image T2I 本地扩写；与生图编码器分阶段运行。"""
from pathlib import Path

WORKFLOW_ID = 'minimax-image-heretic-pe'
RESOURCE_ID = 'minimax-image-heretic-pe-model'
MODEL = 'minimax-h3-image-pe-t2i-abliterated-nvfp4.safetensors'
REVISION = '5d575fc74108abb24598f5fd359cc051a57f9a72'
SHA256 = '6681cfa840a23c2371a2ef3e3cc81d77e2f285444e9a7d572451da798f48e57a'
SIZE = 17916218947


def selected(settings):
    return (settings or {}).get('workflow_id') == WORKFLOW_ID


def graph(prompt, width, height, seed=0):
    # 仅文生图。使用后端自身 Qwen chat template，关闭 thinking，保留用户画幅及文字。
    system = (
        'Expand the user request into a detailed still-image generation prompt for MiniMax-H3-Image. '
        'Preserve all requested subjects, counts, colors, relationships, style and exact quoted lettering. '
        'Add coherent composition, lighting and material details without changing the request. '
        'Do not add dialogue, sound, camera motion or unrelated subjects. '
        'Return only the expanded image prompt, without reasoning, headings, JSON or explanations.'
    )
    return {
        '1': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': MODEL, 'type': 'minimax', 'device': 'default'}},
        '10': {'class_type': 'TextGenerate', 'inputs': {
            'clip': ['1', 0], 'prompt': f'Image canvas: {width}x{height}.\nUser request: {prompt}',
            'system_prompt': system, 'max_length': 512, 'thinking': False,
            'use_default_template': True, 'sampling_mode': 'on',
            'sampling_mode.temperature': 0.6, 'sampling_mode.top_k': 20,
            'sampling_mode.top_p': 0.95, 'sampling_mode.min_p': 0.0,
            'sampling_mode.repetition_penalty': 1.05, 'sampling_mode.seed': seed,
        }},
        '8': {'class_type': 'PreviewAny', 'inputs': {'source': ['10', 0]}},
    }


def validate_result(value, original):
    from .image_prompt_optimizer import protected_texts
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 12000:
        raise ValueError('MiniMax 本地扩写结果为空或过长，未继续生图')
    value = value.strip()
    if '<think>' in value or '</think>' in value:
        raise ValueError('MiniMax 本地扩写结果包含未清理的思考内容，未继续生图')
    if any(text not in value for text in protected_texts(original)):
        raise ValueError('MiniMax 本地扩写遗漏指定画面文字，未继续生图')
    return value


def prepare(root, emit=lambda *_: None, canceled=lambda: False):
    from .config import COMFY_DIR, ROOT_DIR
    from .clone_depth_runtime import download_verified
    from .process_lock import InterProcessLock
    from .workflow_center import Center
    root = Path(root)
    comfy = COMFY_DIR if root == ROOT_DIR else root / 'vendor/ComfyUI'
    spec = next(r for r in Center(root).catalog()['resources'] if r['id'] == RESOURCE_ID)
    with InterProcessLock(root / 'outputs/runtime/minimax-image-pe.lock', 6 * 3600, lambda: None):
        return download_verified(spec['urls'], comfy / 'models/text_encoders' / MODEL,
                                 {'size': SIZE, 'sha256': SHA256}, emit, canceled)


def expand(studio, job, width, height):
    """调用方持有图片 GPU 锁；复用任务取消和后端错误处理。"""
    from .external_models import alias_path
    from .config import ROOT_DIR
    import time
    import sys
    import logging
    started = time.monotonic()
    request = graph(job['prompt'], width, height, job.get('seed') or 0)
    # 自定义模型目录的资源路径由工作流快照传递；不覆盖生图 CLIP 组件。
    from .workflow_center import Center
    resource = Center(ROOT_DIR).resources(only=[RESOURCE_ID])[RESOURCE_ID]
    if not resource['ready']:
        raise ValueError('MiniMax 本地扩写模型未就绪，请补齐所选工作流资源')
    request['1']['inputs']['clip_name'] = alias_path('text_encoders', resource['path'], ROOT_DIR)
    job.update(phase='prompt', message='正在使用 MiniMax PE 本地扩写提示词',
               prompt_optimizer={'source': 'minimax-heretic-pe', 'status': 'running', 'model': MODEL, 'revision': REVISION})
    studio.save('jobs', job)
    try:
        text = studio.execute(request, job, text_output=True)
        studio.check_canceled(job)
        text = validate_result(text, job['prompt'])
        job.update(optimized_prompt=text, prompt_optimizer={
            **job['prompt_optimizer'], 'status': 'completed', 'seconds': round(time.monotonic() - started, 3),
            'prompt_id': job.get('prompt_id'),
        })
        studio.save('jobs', job)
    except Exception:
        job['prompt_optimizer'].update(status='failed')
        studio.save('jobs', job)
        raise
    finally:
        # PE 与生成模型串行，成功/失败/取消均释放 PE 显存。
        failed = sys.exc_info()[0] is not None
        try:
            studio.comfy._post_json('/free', b'{"unload_models":true,"free_memory":true}')
        except Exception:
            if not failed:
                raise
            logging.getLogger(__name__).exception('MiniMax PE 失败后显存释放请求未完成')
