"""克隆素材编译：助手优先，未配置时才使用通用编辑模板。"""

from __future__ import annotations

import base64
import io
import json
import math
import re
import subprocess

from PIL import Image, ImageOps

from . import prompt_optimizer
from .clone_depth_runtime import find_tool
from .clone_edit_contract import replacement_contract, replacement_prompt_issues
from .config import ROOT_DIR


def validate_material_request(manager, request: dict) -> list[dict]:
    if request.get("reference_mode") != "prompt_video":
        raise ValueError("统一素材克隆需要原视频提示词参考模式")
    context = manager.resolve_reference(request)
    if "output_duration" in request:
        duration = request["output_duration"]
        if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not math.isfinite(duration) or not 4 <= duration <= 30:
            raise ValueError("云端生成时长应为 4–30 秒")
    ids = request.get("reference_images", [])
    if not isinstance(ids, list) or len(ids) > 9 or any(not isinstance(aid, str) for aid in ids):
        raise ValueError("参考图片应为列表，最多 9 张")
    if len(set(ids)) != len(ids):
        raise ValueError("参考素材不能重复")
    request["reference_images"] = list(ids)
    source = manager.asset(context["source_id"], "video")
    manifest = [{"id": source["id"], "kind": "Video", "number": 1, "tag": "<Video 1>",
                 "name": source.get("name", "参考视频"), "duration": context["duration"], "role": "edit_source"}]
    for index, aid in enumerate(ids, 1):
        asset = manager.asset(aid, "image")
        manifest.append({"id": aid, "kind": "Picture", "number": index, "tag": f"<Picture {index}>",
                         "name": asset.get("name", f"参考图 {index}")})
    for key in ("prompt", "user_prompt"):
        text = request.get(key, request.get("prompt", ""))
        if not isinstance(text, str) or not text.strip():
            raise ValueError("请输入提示词，可使用 @ 引用素材并描述需求")
        limit = 7000 if key == "user_prompt" else 18000
        if len(text) > limit:
            raise ValueError(f"{key} 超过 {limit} 字符")
        validate_material_references(text, manifest)
    return manifest


def validate_material_references(text: str, manifest: list[dict]) -> None:
    if "[已移除素材：" in text:
        raise ValueError("提示词包含已移除素材，请删除失效引用或重新选择素材")
    available = {item["tag"] for item in manifest}
    for match in re.finditer(r"<(Picture|Video|Audio)\s+(\d+)>", text, re.IGNORECASE):
        kind = match[1].capitalize()
        tag = f"<{kind} {int(match[2])}>"
        if tag not in available:
            raise ValueError(f"{tag} 没有对应的已上传素材")


def _image_data(path) -> str:
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
        image.thumbnail((1536, 1536))
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _assistant_visuals(manager, request: dict, manifest: list[dict]) -> dict:
    images = []
    for item in manifest:
        if item["kind"] == "Picture":
            asset = manager.asset(item["id"], "image")
            images.append({"tag": item["tag"], "name": item["name"],
                           "dataUrl": _image_data(manager.folder(item["id"]) / asset["file"])})
    source = manager.asset(request["source_id"], "video")
    start, end = request["start"], request["end"]
    frames = []
    # 三点采样会漏掉片段内的跳跃、遮挡和切镜，导致助手把动作写成静止。
    # 在优化器的 15 帧预算内覆盖整个所选区间，而非只看首中尾。
    duration = end - start
    count = min(15, max(3, math.ceil(duration * 2) + 1))
    last = max(0, duration - .05)
    for index in range(count):
        relative = round(last * index / (count - 1), 6)
        command = [find_tool(ROOT_DIR, "ffmpeg") or "ffmpeg", "-v", "error", "-ss", str(start + relative),
                   "-i", str(manager.folder(source["id"]) / source["file"]), "-frames:v", "1",
                   "-vf", "scale=768:768:force_original_aspect_ratio=decrease", "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"]
        result = subprocess.run(command, capture_output=True, check=True, timeout=30,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if not result.stdout:
            raise ValueError("参考视频抽帧失败")
        frames.append({"tag": "<Video 1>", "name": source.get("name", "参考视频"), "timeSeconds": relative,
                       "dataUrl": "data:image/jpeg;base64," + base64.b64encode(result.stdout).decode("ascii")})
    return {"images": images, "videoFrames": frames}


def compile_material_template(request: dict, manifest: list[dict]) -> dict:
    """无助手时只拼接已知素材和需求，不猜测主体数量、外观或镜头。"""
    duration = request.get("output_duration", request["end"] - request["start"])
    definitions = ["<Video 1> is the source video to edit, supplying the original shots, framing, actions and scene."]
    retention = [("<Video 1>: partially_preserved — apply all explicit user edits first; "
                  "retain other subjects, background, subtitles, stickers, props, shot order and camera movement only where the request leaves them unchanged.")]
    for item in manifest:
        if item["kind"] != "Picture":
            continue
        subject = f"<Subject {item['number']}>"
        definitions.append(f"{subject} is the reference appearance or visual attribute from {item['tag']} selected by the user. "
                           "Apply it only to the source content named in the edit request; this definition does not add a cast member "
                           "or imply that each picture depicts a different subject.")
        retention.append(f"{subject}: attribute_transfer — transfer only the requested reference features to the indicated source content; "
                         "use the picture background or an opening/ending frame only if the user explicitly assigns that role.")
    sections = {
        "subject_definitions": "\n".join(definitions),
        "summary": f"[video editing] The target video is an edited version of <Video 1>. Produce a {duration:.3f}-second video "
                   "with only the user-requested changes. Explicit edits override only the corresponding source attributes.",
        "retention_analysis": "\n".join(retention),
        "detailed_description": "[Shot 1] Apply the user edit request below as the authoritative target, including all exclusions and preservation requirements. "
            "Use the source opening composition and action only if the user does not request a different opening. "
            "Apply the reference features according to the user's bindings, retaining the source subject count and screen positions "
            "unless explicitly changed. A reference picture may supply multiple targets or an attribute rather than a new subject. "
            "Keep the edited appearance consistent through movement, interaction and occlusion.\n"
            f"Map the {request['end']-request['start']:.3f}-second source interval uniformly to {duration:.3f} seconds, "
            "following the source shots in their original order and at their original relative cut times. Preserve each shot's camera "
            "angle, framing, camera movement or stationary camera, action timing, pose and physical contacts unless the request changes them. "
            "Do not add an unrequested camera move, shot, accessory, scene or event. Explicit camera, scene and action edits override these source defaults.\n"
            "Change only the requested appearance or rendering style. Preserve the style of unchanged content. Keep original subtitles "
            "and visible text in their original language, wording, position, size, styling and timing, unless explicitly changed or removed; retain other unchanged stickers and overlays. "
            "Match scene lighting, perspective and contact shadows, integrating the edited subject naturally into the scene. "
            "End on the source final action and composition unless the user explicitly selects another ending or reference-picture keyframe.\n"
            "User edit request (quoted verbatim; use its material tags to resolve all bindings): "
            + json.dumps(request["prompt"], ensure_ascii=False)
            + ("\nReplacement binding: replace the source person with the complete visible appearance from "
               + ", ".join(replacement_contract(request)["pictures"])
               + ", including face, hair, build and clothing unless the user explicitly preserves an attribute. "
               "The source person supplies motion and placement only, not the target identity."
               if (replacement_contract(request) or {}).get("whole_person") else ""),
        "overall_soundscape": "Follow the source scene's ambience, movement sounds and dialogue timing unless the user requests audio changes. "
                              "Do not invent dialogue or extra sound events.",
        "non_diegetic_music": "Retain the source music if present and unchanged by the request; otherwise N/A. Do not add an unrelated score.",
    }
    prompt = "\n\n".join(f"{key}\n{value}" for key, value in sections.items())
    limit = 7000 if "output_duration" in request else 18000
    if len(prompt) > limit:
        raise ValueError(f"默认模板拼接后超过 {limit} 字符，请缩短需求或减少素材；未截断提示词")
    return {"prompt": prompt,
            "plan": {"schema": "clone.material-template/v1", "duration": duration},
            "optimizer": {"source": "template", "name": "默认克隆模板"}, "manifest": manifest}


def compile_interval_window_prompt(request: dict, manifest: list[dict]) -> dict:
    """确定性编译区间契约，时间/绑定不经过助手的自由改写。"""
    plan=request['interval_edit_plan']
    if not isinstance(plan,dict) or plan.get('schema')!='studio.interval-window/v1' or plan.get('fps')!=24:
        raise ValueError('窗口编辑契约无效')
    frames=plan.get('generation_frames');edits=plan.get('edits')
    if type(frames) is not int or not 48<=frames<=360 or request['start']!=0 or abs(request['end']-frames/24)>1e-6 or not isinstance(edits,list) or not edits:
        raise ValueError('窗口编辑时长或区间无效')
    available={item['tag'] for item in manifest if item['kind']=='Picture'}
    cursor=0
    for edit in edits:
        if not isinstance(edit,dict):
            raise ValueError('窗口编辑区间无效')
        start,end=edit.get('start_frame'),edit.get('end_frame')
        if type(start) is not int or type(end) is not int or not cursor<=start<end<=frames:
            raise ValueError('窗口编辑区间越界或重叠')
        if not isinstance(edit.get('instruction'),str) or not edit['instruction'].strip() or not isinstance(edit.get('target'),str):
            raise ValueError('窗口编辑要求无效')
        if not isinstance(edit.get('preserve'),list) or any(not isinstance(value,str) for value in edit['preserve']):
            raise ValueError('窗口编辑保留项无效')
        pictures=edit.get('pictures')
        if not isinstance(pictures,list) or any(not isinstance(tag,str) or tag not in available for tag in pictures):
            raise ValueError('窗口编辑图片绑定无效')
        local_manifest=[item for item in manifest if item['tag']=='<Video 1>' or item['tag'] in pictures]
        validate_material_references('\n'.join([edit['instruction'],edit['target'],*edit['preserve']]),local_manifest)
        cursor=end
    def stamp(frame):
        milliseconds=(frame*1000+12)//24
        return f'{milliseconds//60000:02d}:{milliseconds//1000%60:02d}.{milliseconds%1000:03d}'
    replacements=[replacement_contract({'prompt':f'<Video 1> {edit["target"]}: {edit["instruction"]}'}) for edit in edits]
    person_pictures={tag for edit,contract in zip(edits,replacements) if contract and contract['whole_person']
                     for tag in edit['pictures'] if tag in contract['pictures']}
    definitions=['<Video 1> is the source video to edit, defining the original shots, camera, composition, motion and timing.']
    retention=['<Video 1>: partially_preserved - change only the specified targets inside their assigned time intervals; '
               'exclude the original identity and replaced appearance inside person-replacement intervals. '
               'The source supplies movement, placement, camera and scene, not the replacement identity. Preserve all other content and times.']
    for item in manifest:
        if item['kind']!='Picture':
            continue
        subject=f'<Subject {item["number"]}>'
        if item['tag'] in person_pictures:
            definitions.append(f'{subject} is the replacement person shown in {item["tag"]}. The face, hair, build and appearance come from this reference person. '
                               'This person takes the source actor\'s place, movement and scale; only explicitly preserved source attributes remain. Multiple views of one reference person define one actor.')
        else:
            definitions.append(f'{subject} is the requested visual content or attribute from {item["tag"]}. Its target and active times are assigned below; this does not add an actor.')
        times=', '.join(f'[{stamp(edit["start_frame"])}, {stamp(edit["end_frame"])})' for edit in edits if item['tag'] in edit['pictures'])
        retention.append(f'{subject}: '+(f'fully_preserved - preserve the reference person\'s identity at {times}, using source wardrobe only when explicitly requested; the original actor\'s identity is replaced.'
                                       if item['tag'] in person_pictures else f'attribute_transfer - transfer only the requested features at {times}; do not carry them into another interval.'))
    timeline=['[Shot 1] Follow the source shots in their original order and at their original cut times. The edit intervals below are not new shots. '
              'Use a 1:1 time mapping to the input video at 24 FPS. Each interval includes its first frame and excludes its end frame. '
              'Switch requirements and reference bindings at the specified boundaries without adding a transition. '
              'Keep source composition, subject positions, actions, lighting and camera motion unless explicitly changed by that interval. '
              'Quoted user instructions below are authoritative and preserved verbatim; they apply only inside their assigned interval.']
    cursor=0
    for edit,contract in zip(edits,replacements):
        start,end=edit['start_frame'],edit['end_frame']
        if cursor<start:
            timeline.append(f'At {stamp(cursor)}, through {stamp(start)} (end excluded), preserve <Video 1> unchanged.')
        timeline.append(f'At {stamp(start)}, through {stamp(end)} (end excluded), frames [{start}, {end}), '
                        f'input seconds [{start/24:.6f}, {end/24:.6f}): target {json.dumps(edit["target"],ensure_ascii=False)}. '
                        f'Use only these image references: {", ".join(edit["pictures"]) or "none"}. '
                        f'Apply this interval instruction: {json.dumps(edit["instruction"],ensure_ascii=False)}. '
                        f'Preserve these requested attributes: {json.dumps(edit["preserve"],ensure_ascii=False)}. '
                        'Do not apply any other interval\'s target, appearance or instruction here.')
        if contract and contract['whole_person']:
            subjects=[f'<Subject {int(re.search(r"\d+",tag)[0])}>' for tag in edit['pictures'] if tag in contract['pictures']]
            timeline.append('In this interval, the target actor is replaced by '+', '.join(subjects)+
                            '. Render the reference person\'s face, hairstyle and build on the source actor\'s movement and screen position, '
                            'including the requested appearance except any attributes explicitly preserved in the user instruction. '
                            'The visible actor is the reference person throughout this interval, not the original source identity or a mixture of the two.')
        cursor=end
    if cursor<frames:
        timeline.append(f'At {stamp(cursor)}, through {stamp(frames)} (end excluded), preserve <Video 1> unchanged.')
    sections={'subject_definitions':'\n'.join(definitions),
              'summary':f'[video editing] The target video is an edited version of <Video 1>. Produce exactly {frames/24:.6f} seconds with {len(edits)} independently timed edits.'+
                        (' Replace the specified source actors with the reference persons defined above, preserving their reference identity and the explicit source-motion constraints.' if person_pictures else ''),
              'retention_analysis':'\n'.join(retention),'detailed_description':'\n'.join(timeline),
              'overall_soundscape':'No generated audio is required; the original source soundtrack is restored during composition.',
              'non_diegetic_music':'N/A'}
    prompt='\n\n'.join(f'{key}\n{value}' for key,value in sections.items())
    if len(prompt)>18000:
        raise ValueError('窗口提示词超过 18000 字符，请缩短本窗口要求；未截断区间')
    validate_material_references(prompt,manifest)
    return {'prompt':prompt,'plan':plan,'manifest':manifest,'optimizer':{'source':'interval-contract','name':'分段时间与素材契约'}}


def compile_material_prompt(manager, request: dict) -> dict:
    manifest = validate_material_request(manager, request)
    if 'interval_edit_plan' in request:
        return compile_interval_window_prompt(request,manifest)
    prepared = {"prompt": request["prompt"], "user_prompt": request.get("user_prompt", request["prompt"]),
                "mode": "references",
                "duration": request.get("output_duration", request["end"] - request["start"]),
                "manifest": manifest, "assets": "\n".join(f"{item['tag']}：{item['name']}" for item in manifest),
                "text_only": True, "images": [], "videoFrames": []}
    # 原文仍在 user_prompt；编译使用规范化引用，避免把“图片1”别名重新传给 H3。
    # 未配置助手时不解码素材、不启动模型。
    try:
        enabled = prompt_optimizer.load_assistant_settings()['enabled'] and bool(prompt_optimizer.load_assistant_providers())
    except ValueError as exc:
        raise ValueError(f"AI 助手配置不可用，请修复配置后重试；未使用默认模板：{exc}") from exc
    if not enabled:
        return compile_material_template(request, manifest)
    try:
        result = prompt_optimizer.optimize_preferred_prompt(prepared)
        if result.get("plan", {}).get("prompt_fallback"):
            raise ValueError("AI 助手提示词未通过质检")
        if result.get("optimizer", {}).get("source") != "assistant":
            reason = result.get("optimizer", {}).get("warning") or "AI 助手未返回优化结果"
            raise ValueError(reason.replace("，已使用原始提示词", ""))
        validate_material_references(result["prompt"], manifest)
        issues = replacement_prompt_issues(result["prompt"], replacement_contract(request))
        if issues:
            raise ValueError("；".join(issues))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        raise ValueError(f"克隆提示词优化失败，请检查 AI 助手或重试；未使用默认模板：{exc}") from exc
    return {**result, "manifest": manifest}
