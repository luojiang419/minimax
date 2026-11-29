"""优云共享模型的正常参数生成验证；逐项保存 API 图、history 和输出。"""
import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from scripts.tasks.youyun359 import validate_server as runner

runner.RESULTS = ROOT / 'outputs/youyun360'
runner.RESULTS.mkdir(parents=True, exist_ok=True)
STILL = ('A realistic editorial photograph of a matte blue ceramic teapot with a curved handle and spout, '
         'one red apple and a folded beige linen napkin on an oak table beside a window. '
         'Soft morning sunlight from the left, gentle shadows, visible ceramic and wood texture, '
         'balanced composition, natural colors, detailed and sharp. No writing, no logo, no watermark.')
VIDEO = ('A realistic cinematic close shot of a matte blue ceramic teapot and one red apple on an oak '
         'table beside a sunlit window. A thin wisp of steam rises naturally from the spout while the '
         'camera slowly moves closer. Stable objects and consistent shapes, soft morning light, '
         'gentle room ambience, no speech, no music, no text, no logo.')


def qwen():
    from app.qwen_workflow import comfy_prompt
    g = comfy_prompt(STILL, 1024, 1024, 20, 36020261129, [])
    g['1'] = {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'qwen/qwen_image_2.1_int8_convrot.safetensors', 'weight_dtype': 'default'}}
    g['2']['inputs']['clip_name'] = 'qwen3vl_8b_int8_convrot.safetensors'
    g['7']['class_type'] = 'VAEDecodeTiled'
    g['7']['inputs'].update(tile_size=512, overlap=64, temporal_size=64, temporal_overlap=8)
    return g


def zimage():
    from app.zimage_workflow import comfy_prompt
    g = comfy_prompt(STILL, 1024, 1024, 9, 36020261129, [])
    g['1']['inputs']['unet_name'] = 'Zimage/z_image_turbo_bf16.safetensors'
    g['2']['inputs']['clip_name'] = 'qwen_3_4b.safetensors'
    g['3']['inputs']['vae_name'] = 'z_image_vae.safetensors'
    return g


def krea():
    from app.krea_workflow import comfy_prompt
    g = comfy_prompt(STILL, 1024, 1024, 8, 36020261129, [])
    g['1']['inputs']['unet_name'] = 'krea2/krea2_turbo_int8_convrot.safetensors'
    g['2']['inputs']['clip_name'] = 'qwen3vl_4b_bf16.safetensors'
    return g


def moss():
    g = json.loads((ROOT / 'app/workflow_templates/moss.json').read_text())
    g['761']['inputs']['unet_name'] = 'moss/moss_image_sft_int8_convrot.safetensors'
    g['627']['inputs']['text'] = STILL
    g['698']['inputs'].update(width=1024, height=1024)
    g['599']['inputs']['noise_seed'] = 36020261129
    # 原生节点已提供标准注意力，不依赖工作台额外封装节点。
    g['599']['inputs']['model'] = ['761', 0]
    del g['860']
    return g


def h3():
    from app.h3_workflow import build_prompt, sanitize_request
    g = build_prompt(sanitize_request({'mode': 'keyframes', 'prompt': VIDEO,
        'resolution': '0.5MP 16:9 - 960x544', 'duration': 3, 'steps': 20, 'seed': 36020261129}),
        acceleration_mode='sage_attention', nsfw_enabled=False)
    g['9']['class_type'] = 'BasicScheduler'
    return g


BUILDERS = {'qwen21': qwen, 'zimage-turbo': zimage, 'krea2-turbo': krea, 'moss-sft': moss, 'h3-sage20': h3}
from scripts.tasks.youyun360.additional_graphs import builders
BUILDERS.update(builders(STILL, VIDEO))
# 首轮错误配置仅留历史证据；后续使用明确命名的原生修正入口。
BUILDERS.pop('mochi')
BUILDERS.pop('kandinsky5')
BUILDERS.pop('firered-edit')
BUILDERS.pop('firered-bf16-edit')
for name in ['ideogram4','ideogram4-landscape','ideogram4-fp8-landscape']:
    BUILDERS.pop(name,None)

PORTRAIT = ('A realistic editorial photograph of an adult woman in her thirties wearing a blue cotton shirt, '
            'seated beside a window, gently holding a white ceramic mug with both hands. Waist-up portrait, '
            'natural skin texture, anatomically natural hands and fingers, relaxed expression, soft side daylight, '
            'neutral background, photographic detail, no writing, no logo, no watermark.')
MOTION = ('A realistic cinematic medium full shot of an adult woman in her thirties wearing a blue cotton shirt '
          'and beige trousers. She walks naturally for three seconds along a garden path, arms swinging gently. '
          'One continuous steady shot, consistent face and clothing, natural anatomy and gait, soft morning light, '
          'subtle footsteps and garden ambience. No speech, no music, no subtitles, no logo.')


def portrait(builder, original, replacement):
    graph = builder()
    for n in graph.values():
        for key, value in n['inputs'].items():
            if isinstance(value, str) and original in value:
                n['inputs'][key] = value.replace(original, replacement)
    return graph


for name in ['qwen21', 'zimage-turbo', 'krea2-turbo', 'moss-sft', 'minimax-image']:
    BUILDERS[name + '-portrait'] = lambda builder=BUILDERS[name]: portrait(builder, STILL, PORTRAIT)
BUILDERS['h3-motion'] = lambda: portrait(h3, VIDEO, MOTION)


def constrained_checkpoint(builder):
    g = portrait(builder, STILL, 'A photograph of exactly one blue ceramic teapot and exactly one red apple '
        'on an oak table beside a folded beige linen napkin. Soft window light, realistic textures. No other objects.')
    g['10']['inputs']['text'] = 'multiple teapots, multiple apples, extra objects, duplicate objects, blurry, distorted, text, watermark'
    return g


BUILDERS['sdxl-composition'] = lambda: constrained_checkpoint(BUILDERS['sdxl'])
BUILDERS['sd15-composition'] = lambda: constrained_checkpoint(BUILDERS['sd15'])


def reference_image():
    import shutil
    target = Path('/root/ComfyUI/input/youyun360-reference.png')
    shutil.copy2('/root/ComfyUI/output/Youyun360/krea2-turbo_00001_.png', target)
    return target.name


def qwen_edit():
    g = qwen()
    g['4']['inputs'].update(prompt='Change only the red apple in the reference image into a green apple. '
        'Preserve the blue teapot, linen, wooden table, framing and lighting.', vae=['3',0])
    g['20'] = {'class_type':'LoadImage','inputs':{'image':reference_image()}}
    g['4']['inputs']['images.image_1'] = ['20',0]
    g['6']['inputs']['latent_image'] = ['4',2]
    return g


def h3_reference():
    from app.h3_workflow import build_prompt, sanitize_request
    graph = build_prompt(sanitize_request({'mode':'references', 'reference_images':[reference_image()],
        'reference_model':'ref2va', 'prompt':'Keep the blue teapot and the red apple from <Picture 1>. '
        'Soft daylight and a gentle camera push-in, thin steam rising from the teapot. Stable object shapes, '
        'quiet room ambience, no text.', 'resolution':'0.5MP 16:9 - 960x544', 'duration':3,
        'steps':20, 'seed':36020261129}), acceleration_mode='sage_attention', nsfw_enabled=False)
    graph['9']['class_type'] = 'BasicScheduler'
    return graph


BUILDERS['qwen21-edit'] = qwen_edit
BUILDERS['h3-ref2va'] = h3_reference


def h3_loras(reference=False, mystic=True):
    graph = h3_reference() if reference else h3()
    info = runner.api('/object_info/LoraLoaderModelOnly')
    available = info['LoraLoaderModelOnly']['input']['required']['lora_name'][0]
    adapters = ([('MysticXXX_MMH3-V5-ref2va.safetensors' if reference else 'MysticXXX_MMH3-V5.safetensors', 1.0),
                 ('minimax_h3_fl2v_lightx2v_turbo_4step_v0.1_comfy_resized_avg_rank_21_bf16.safetensors', 0.75)] if mystic else
                [('minimax_h3_fl2v_lightx2v_turbo_8step_v1.0_resized_avg_rank_24_bf16.safetensors', 1.0)])
    model = ['6',0]
    for i,(filename,strength) in enumerate(adapters):
        ident = str(700+i)
        registered = next(name for name in available if Path(name).name == filename)
        graph[ident] = {'class_type':'LoraLoaderModelOnly','inputs':{'model':model,'lora_name':registered,'strength_model':strength}}
        model = [ident,0]
    graph['7']['inputs']['model'] = model
    graph['9']['inputs']['steps'] = 12 if mystic else 8
    if not mystic:
        graph['17']['inputs']['sampler_name'] = 'euler'
        graph['9']['inputs']['scheduler'] = 'beta'
    return graph


BUILDERS['mystic-fl-flow'] = lambda: h3_loras()
BUILDERS['mystic-ref-flow'] = lambda: h3_loras(reference=True)
BUILDERS['h3-lightx2v8'] = lambda: h3_loras(mystic=False)

FRAMED_PORTRAIT = ('Waist-up editorial portrait with the entire head and hair visible, generous empty space '
    'above the head, and both hands visible at the lower chest. A 30-year-old adult woman with dark brown hair '
    'wears a blue cotton shirt and holds a white ceramic mug naturally with both hands. She sits beside a '
    'window in soft side daylight. Natural adult skin texture, relaxed expression, realistic anatomy and '
    'fingers. Show the complete face and both eyes. No writing, no logo, no watermark.')
for name in ['zimage-turbo', 'krea2-turbo', 'minimax-image']:
    BUILDERS[name + '-portrait-framed'] = lambda builder=BUILDERS[name]: portrait(builder, STILL, FRAMED_PORTRAIT)


def project_acceleration(reference=False):
    g=h3_reference() if reference else h3()
    filename=('minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors' if reference else
              'minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors')
    g['701']={'class_type':'LoraLoaderModelOnly','inputs':{
        'model':['6',0],'lora_name':'Youyun360/'+filename,'strength_model':1.0}}
    g['7']['inputs']['model']=['701',0]
    g['9']['inputs'].update(steps=4 if reference else 8,scheduler='simple' if reference else 'beta')
    g['17']['inputs']['sampler_name']='euler'
    return g


BUILDERS['h3-default-public']=lambda:project_acceleration()
BUILDERS['h3-ref-turbo4-flow']=lambda:project_acceleration(reference=True)


def run(names):
    ledger_path = runner.RESULTS / 'suite.json'
    ledger = json.loads(ledger_path.read_text()) if ledger_path.exists() else {}
    for name in names:
        if ledger.get(name, {}).get('status') == 'generated':
            print('ALREADY_GENERATED', name, flush=True)
            continue
        started = time.monotonic()
        try:
            graph = BUILDERS[name]()
            for n in graph.values():
                if n['class_type'] in ['SaveImage', 'SaveVideo']:
                    n['inputs']['filename_prefix'] = 'Youyun360/' + name
            result = runner.run_graph(name, graph)
            ledger[name] = {'status': 'generated', 'result': result, 'visual_review': 'pending'}
        except Exception as error:
            ledger[name] = {'status': 'failed', 'error': str(error), 'elapsed_seconds': round(time.monotonic() - started, 2)}
            print('FAILED', name, str(error), flush=True)
        runner.write('suite.json', ledger)
    print('SUITE', json.dumps({k: v['status'] for k, v in ledger.items()}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('models', nargs='+', choices=BUILDERS)
    run(parser.parse_args().models)
