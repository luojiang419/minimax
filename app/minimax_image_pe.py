"""可选 MiniMax Image T2I 本地扩写；与生图编码器分阶段运行。"""
import io
import logging
import re
import sys
import time

WORKFLOW_ID = 'minimax-image-heretic-pe'
RESOURCE_ID = 'minimax-image-heretic-pe-model'
MODEL = 'minimax-h3-image-pe-t2i-abliterated-nvfp4.safetensors'
REVISION = '5d575fc74108abb24598f5fd359cc051a57f9a72'
SHA256 = '6681cfa840a23c2371a2ef3e3cc81d77e2f285444e9a7d572451da798f48e57a'
SIZE = 17916218947


def selected(settings):
    return (settings or {}).get('workflow_id') == WORKFLOW_ID


def normalize_references(prompt):
    return re.sub(r'<Picture\s*(\d+)>|<image(\d+)>|参考图\s*(\d+)',
                  lambda match: f'<Picture {int(next(value for value in match.groups() if value))}>',
                  prompt, flags=re.IGNORECASE)


def graph(prompt, width, height, seed=0, reference_names=()):
    # 使用上游需要的思考模式，节点第一个输出只返回正文。
    system = (
        'Expand the user request into a detailed still-image generation prompt for MiniMax-H3-Image. '
        'Preserve all requested subjects, counts, colors, relationships, style and exact quoted lettering. '
        'Add coherent composition, lighting and material details without changing the request. '
        'Do not add dialogue, sound, camera motion or unrelated subjects. '
        'Return only the expanded image prompt, without reasoning, headings, JSON or explanations.'
    )
    if reference_names:
        system += (
            ' The attached images appear in upload order. Expand an image-editing instruction using the images. '
            'Use <Picture 1>, <Picture 2>, and subsequent numbered tags to identify the input images. '
            'Keep any roles assigned by the user, describe the edits to perform, and preserve unrequested details.'
        )
        prompt = normalize_references(prompt)
    nodes = {
        '1': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': MODEL, 'type': 'minimax', 'device': 'default'}},
        '10': {'class_type': 'TextGenerate', 'inputs': {
            'clip': ['1', 0], 'prompt': f'Image canvas: {width}x{height}.\nUser request: {prompt}',
            'system_prompt': system, 'max_length': 3072, 'thinking': True,
            'use_default_template': True, 'sampling_mode': 'on',
            'sampling_mode.temperature': 0.6, 'sampling_mode.top_k': 20,
            'sampling_mode.top_p': 0.95, 'sampling_mode.min_p': 0.0,
            'sampling_mode.repetition_penalty': 1.05, 'sampling_mode.seed': seed,
        }},
        '8': {'class_type': 'PreviewAny', 'inputs': {'source': ['10', 0]}},
    }
    batch = None
    for index, name in enumerate(reference_names, 1):
        image = str(20 + index)
        nodes[image] = {'class_type': 'LoadImage', 'inputs': {'image': name}}
        if batch is None:
            batch = [image, 0]
        else:
            combined = str(40 + index)
            nodes[combined] = {'class_type': 'ImageBatch', 'inputs': {'image1': batch, 'image2': [image, 0]}}
            batch = [combined, 0]
    if batch:
        nodes['10']['inputs']['image'] = batch
    return nodes


def validate_result(value, original, reference_count=0):
    from .image_prompt_optimizer import protected_texts
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 12000:
        raise ValueError('MiniMax 本地扩写结果为空或过长，未继续生图')
    value = value.strip()
    if '<think>' in value or '</think>' in value:
        raise ValueError('MiniMax 本地扩写结果包含未清理的思考内容，未继续生图')
    if any(text not in value for text in protected_texts(original)):
        raise ValueError('MiniMax 本地扩写遗漏指定画面文字，未继续生图')
    if reference_count:
        value = normalize_references(value)
        tags = set(re.findall(r'<Picture (\d+)>', value))
        required = set(re.findall(r'<Picture (\d+)>', normalize_references(original)))
        if any(not 1 <= int(tag) <= reference_count for tag in tags) or not required <= tags:
            raise ValueError('MiniMax 本地扩写改变了参考图编号，未继续生图')
    return value


def upload_reference_preview(studio, raw):
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(raw)) as original:
        image = ImageOps.exif_transpose(original).convert('RGB')
        image.thumbnail((448, 448), Image.Resampling.LANCZOS)
        canvas = Image.new('RGB', (448, 448), 'white')
        canvas.paste(image, ((448 - image.width) // 2, (448 - image.height) // 2))
        data = io.BytesIO()
        canvas.save(data, 'PNG')
    return studio.upload(data.getvalue())


def expand(studio, job, width, height, references=()):
    """调用方持有图片 GPU 锁；复用任务取消和后端错误处理。"""
    from .external_models import alias_path
    from .config import ROOT_DIR
    started = time.monotonic()
    # 自定义模型目录的资源路径由工作流快照传递；不覆盖生图 CLIP 组件。
    from .workflow_center import Center
    resource = Center(ROOT_DIR).resources(only=[RESOURCE_ID])[RESOURCE_ID]
    if not resource['ready']:
        raise ValueError('MiniMax 本地扩写模型未就绪，请补齐所选工作流资源')
    job.update(phase='prompt', message='正在使用 MiniMax PE 本地扩写提示词',
               prompt_optimizer={'source': 'minimax-heretic-pe', 'status': 'running', 'model': MODEL,
                                 'revision': REVISION, 'reference_count': len(references)})
    studio.save('jobs', job)
    try:
        names = []
        for reference in references:
            studio.check_canceled(job)
            names.append(upload_reference_preview(studio, reference))
        request = graph(job['prompt'], width, height, job.get('seed') or 0, names)
        request['1']['inputs']['clip_name'] = alias_path('text_encoders', resource['path'], ROOT_DIR)
        text = studio.execute(request, job, text_output=True)
        studio.check_canceled(job)
        text = validate_result(text, job['prompt'], len(references))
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
            studio.comfy.release_models_for_switch()
        except Exception:
            if not failed:
                raise
            logging.getLogger(__name__).exception('MiniMax PE 失败后显存释放请求未完成')
