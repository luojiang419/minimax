"""把实际生成记录和人工视觉结论合并为可引用配置、报告及样片目录。"""
from collections import Counter
import argparse
import hashlib
import html
import json
from pathlib import Path
import shutil
import sys
import subprocess
import urllib.request

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from scripts.tasks.youyun360.quality_suite import BUILDERS

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--in-progress',action='store_true',help='生成标注为进行中的阶段报告')
args=parser.parse_args()
OUT = ROOT / 'outputs/youyun360'
suite = json.loads((OUT / 'suite.json').read_text())
pending=sorted(set(BUILDERS)-set(suite))
if not args.in_progress:assert not pending,'尚未执行的配置：'+', '.join(pending)
reviews = json.loads((ROOT / 'scripts/tasks/youyun360/quality_reviews.json').read_text(encoding='utf-8'))
references = json.loads((OUT / 'component-references.json').read_text())
inventory = json.loads((OUT / 'inventory.json').read_text())
rows, accepted = {}, {}
(OUT / 'approved-api').mkdir(exist_ok=True)
for name, item in suite.items():
    review = reviews['reviews'].get(name)
    if review is None:
        if not args.in_progress:raise AssertionError('尚未人工检查或核对失败原因：'+name)
        review = {'status': 'pending_review', 'note': item.get('error', '待人工检查')[:1200]}
    graph = json.loads((OUT / (name + '-prompt.json')).read_text())
    samplers = [{'node': key, 'class_type': node['class_type'],
        'parameters': {k: v for k, v in node['inputs'].items() if not isinstance(v, list)}}
        for key, node in graph.items() if any(t in node['class_type'] for t in
            ['Sampler', 'Scheduler', 'Guider', 'Sigmas', 'RandomNoise', 'ModelSampling', 'ModelNoiseScale', 'BlockSwap', 'CFGNorm'])
            or node['class_type'] in ['RIFE VFI','ImageScale']]
    result = item.get('result', {})
    outputs = [{k: v for k, v in o.items() if k != 'ffprobe'} for o in result.get('outputs', [])]
    for target, source in zip(outputs, result.get('outputs', [])):
        if 'ffprobe' in source:
            target['streams'] = [{k: s[k] for k in ['codec_name', 'codec_type', 'width', 'height', 'duration', 'nb_frames', 'sample_rate', 'channels'] if k in s}
                                 for s in source['ffprobe']['streams']]
    rows[name] = {'generation_status': item['status'], 'visual_review': review,
        'prompt_id': result.get('prompt_id'), 'elapsed_seconds': result.get('elapsed_seconds'),
        'components': references.get(name, []), 'sampling': samplers, 'outputs': outputs}
    if review['status'] == 'passed':
        target = OUT / 'approved-api' / (name + '.json')
        shutil.copy2(OUT / (name + '-prompt.json'), target)
        accepted[name] = {'api_prompt': str(target), 'components': references[name],
                          'sampling': samplers, 'quality_note': review['note']}
    else:
        target=OUT/'approved-api'/(name+'.json')
        if target.is_file():target.unlink()
summary = {'generated': sum(x['status'] == 'generated' for x in suite.values()),
           'expected_profiles':len(BUILDERS),'pending_profiles':pending,
           'visual_status': dict(Counter(v['visual_review']['status'] for v in rows.values())),
           'inventory_entries': inventory['count'], 'unique_existing_files': inventory['unique_files'],
           'broken_references': len(inventory['broken_references'])}
families = {
    'Qwen Image 2.1':['qwen21','qwen21-portrait','qwen21-edit'],
    'Z-Image':['zimage-turbo','zimage-turbo-portrait','zimage-turbo-portrait-framed'],
    'Krea2':['krea2-turbo','krea2-turbo-portrait','krea2-turbo-portrait-framed'],
    'MOSS':['moss-sft','moss-sft-portrait'],
    'MiniMax Image':['minimax-image','minimax-image-portrait','minimax-image-portrait-framed'],
    'H3':['h3-sage20','h3-motion','h3-ref2va','mystic-fl-flow','mystic-ref-flow','h3-lightx2v8','h3-default-public','h3-ref-turbo4-flow'],
    'FLUX.1':['flux1-schnell'],'FLUX.2 Klein':['flux2-klein'],'FLUX.3 Klein':['flux3-klein'],
    'SDXL':['sdxl','sdxl-composition'],'SD1.5':['sd15','sd15-composition'],'SD2.1':['sd21'],'SD3':['sd3'],
    'Ideogram4':['ideogram4-native'],'Chroma':['chroma'],'Anima':['anima'],
    'Boogu':['boogu'],'LongCat Image':['longcat'],'PixelDiT':['pixeldit'],'Lens':['lens'],
    'Wan2.1':['wan21'],'Wan2.2':['wan22','wan22-14b-i2v'],'LTX2.5':['ltx25','ltx25-2stage'],
    'HunyuanVideo1.5':['hunyuan15'],'Kandinsky5':['kandinsky5-native'],'Mochi':['mochi-native'],
    'Stable Video Diffusion':['svd-xt'],'HiDream-O1':['hidream-o1'],'FireRed Edit':['firered-native-edit'],
    'Stable Cascade':['stable-cascade'],'LongCat Video':['longcat-video'],'RIFE4.9':['moody-fps-native']}
family_results = {family: {name: rows[name]['visual_review']['status'] for name in names if name in rows}
                  for family,names in families.items()}
summary['families_exercised'] = sum(bool(v) for v in family_results.values())
summary['families_with_passed_case'] = sum('passed' in v.values() for v in family_results.values())
presets = json.loads((OUT/'project-preset-coverage.json').read_text())
preset_profiles={'qwen-default':['qwen21','qwen21-edit'],'h3-default':['h3-default-public'],
    'mystic-fl-flow':['mystic-fl-flow'],'mystic-ref-flow':['mystic-ref-flow'],
    'h3-ref-turbo4-flow':['h3-ref-turbo4-flow'],'minimax-image-default':['minimax-image'],
    'moody-fps':['moody-fps-native']}
for preset in presets:
    preset['exercised_profiles'] = {name:rows[name]['visual_review']['status'] for name in preset_profiles.get(preset['id'],[]) if name in rows}
    if preset['id']=='moody-fps':preset['note']='使用镜像现有Lanczos和原生RIFE4.9节点实现同类流程，不安装额外工作台运行时封装。'
report = {'date': '2026-11-29', 'state':'in_progress' if args.in_progress else 'completed',
    'scope': '模型家族代表配置及项目图片/视频场景；不逐个重复量化和旧版本权重。',
    'summary': summary, 'criteria': reviews['criteria'], 'families':family_results,'project_presets':presets,'results': rows,
    'unavailable': [
        {'family': 'Ernie Image', 'reason': '缺失配套 Ministral-3-3B 文本编码器，已检索优云公共库未找到。'},
        {'family': 'NewBie', 'reason': '缺失 jina_clip_v2 配套组件，公共库未找到。'},
        {'family': 'HiDream I1', 'reason': '主模型及专用CLIP为失效引用，公共库未找到完整组件。'},
        {'family': '项目指定新版Moody预设', 'reason': '公共库有其他Moody版本，但项目指定的MOSS/ZImage/Krea2新版权重未找到，不以旧版冒充验收。'}],
    'source_hashes': {str(p.relative_to(ROOT)).replace('\\', '/'): hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in (ROOT / 'scripts/tasks/youyun360').glob('*.py')},
    'workflow_source_hashes':{name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in [
        'app/h3_workflow.py','app/qwen_workflow.py','app/qwen_node_profile.py','app/zimage_workflow.py',
        'app/krea_workflow.py','app/minimax_image_workflow.py','app/workflow_templates/moss.json','app/config.py']},
    'backend':json.load(urllib.request.urlopen('http://127.0.0.1:6006/system_stats')),
    'comfy_commit':subprocess.check_output(['git','-C','/root/ComfyUI','rev-parse','HEAD'],text=True).strip(),
    'limitations': ['每个结论只覆盖记录的样例、种子、分辨率、步数和当前RTX4090环境，不能保证任意提示词。',
                    '未枚举全部量化/旧版变体，也未验收音频、3D、深度、所有LoRA与专用动作迁移工作流。',
                    '视频使用正常参数的短片验证，不代表长片、4K或多卡并发验收。']}
(OUT / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
(OUT / 'tested-references.json').write_text(json.dumps(accepted, ensure_ascii=False, indent=2), encoding='utf-8')
lines = ['# 优云多模型生成与画质验收', '', '状态：'+report['state'], '', '日期：2026-11-29。正常参数样例已实际生成、解码并人工检查；结论与引用配置相互对应。', '',
         '| 配置 | 效果结论 | 耗时（含加载） | 检查记录 |', '|---|---|---:|---|']
for name, item in rows.items():
    note = item['visual_review']['note'].replace('|', '/')
    lines.append(f"| {name} | {item['visual_review']['status']} | {item['elapsed_seconds'] or '-'}秒 | {note} |")
lines += ['', '仅 passed 配置进入 approved-api；limited、blocked、failed 保留证据但不进入效果通过清单。', '',
          '完整组件解析路径、参数、prompt_id、输出SHA256见 report.json；可复用API图见 approved-api/；原作品见 artifacts/。', '',
          '量化/旧版变体与未验收专用工作流不在本次通过范围。已知缺失组件见 report.json 的 unavailable。']
(OUT / '验收结果.md').write_text('\n'.join(lines), encoding='utf-8')
cards = []
for name, item in rows.items():
    outputs = item['outputs']
    if not outputs: continue
    file = Path(outputs[0]['path']).name
    media = (f'<video controls preload="metadata" src="artifacts/{html.escape(file)}"></video>' if file.endswith('.mp4') else
             f'<a href="artifacts/{html.escape(file)}"><img src="previews/{html.escape(name)}.jpg" loading="lazy"></a>')
    cards.append(f'<article><h2>{html.escape(name)}</h2><p class="{item["visual_review"]["status"]}">{html.escape(item["visual_review"]["status"])}</p>{media}<p>{html.escape(item["visual_review"]["note"])}</p></article>')
intro=f'<p>状态：{report["state"]} · 已记录{len(rows)}个样例 · 效果通过{len(accepted)}个配置。</p><p><a href="report.json">完整验收记录</a> · <a href="tested-references.json">可用引用配置</a> · <a href="approved-api/">通过的API图</a></p>'
page = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>优云多模型验收</title><style>body{font:16px system-ui;margin:30px;background:#f3f4f6;color:#18202c}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:24px}article{background:white;padding:20px;border-radius:12px}img,video{width:100%;max-height:600px;object-fit:contain}h2{font-size:20px}.passed{color:#18713c}.limited{color:#956500}.blocked,.failed{color:#b92d36}p{line-height:1.6}</style><h1>优云多模型生成与画质验收</h1><p>2026-11-29 · 正常参数 · 真实生成 · 逐项视觉检查。样例通过不代表任意提示词的效果保证。</p>'+intro+'<main>' + ''.join(cards) + '</main></html>'
(OUT / 'gallery.html').write_text(page, encoding='utf-8')
print(json.dumps(summary, ensure_ascii=False))
