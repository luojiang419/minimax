"""将原版重构视界接入工作台的图片鉴权、模型队列与作品库。"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import shutil
import threading
import time
import uuid
from contextvars import ContextVar
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from PIL import Image

from .atlas_upstream import ai_provider, edit_jobs, layer_edits, local_edits, task_history
from .atlas_upstream.submission import write_json

PREFIX = '/api/image-studio/atlas'
CONTEXT = ContextVar('minimax_atlas_context')


def current():
    return CONTEXT.get()


class AtlasWorkbench:
    def __init__(self, studio):
        self.studio = studio

    def data_root(self):
        principal = current()['principal']
        scope = hashlib.sha256((principal.id or 'local').encode()).hexdigest()[:32]
        return self.studio.directory / 'atlas' / scope

    def source(self, image_id):
        item = self.studio.get('images', image_id)
        principal = current()['principal']
        if principal.role == 'api' and item.get('key_id') != principal.id:
            raise HTTPException(404, '图片不存在')
        return item

    def open_source(self, image_id):
        source = self.source(image_id)
        if source.get('atlas_document_id'):
            return edit_jobs.document_get(source['atlas_document_id'])
        path = self.data_root() / 'sources' / f'{source["id"]}.json'
        with edit_jobs.LOCK:
            if path.is_file():
                try:
                    return edit_jobs.document_get(edit_jobs.read(path)['document_id'])
                except HTTPException as error:
                    if error.status_code != 404:
                        raise
            with self.studio.image_path(source['id']).open('rb') as stream:
                document = edit_jobs.upload_document(UploadFile(file=stream, filename=source.get('filename') or '图片.png'))
            write_json(edit_jobs.folder('documents', document['document_id']) / 'minimax-source.json', source)
            path.parent.mkdir(parents=True, exist_ok=True)
            write_json(path, {'document_id': document['document_id']})
            return document

    def capabilities(self):
        from .image_prompt_optimizer import available
        return {'configured': True, 'generator_available': True, 'provider': 'minimax',
                'generation_model': 'minimax-image', 'analysis_configured': available(),
                'analysis_model': '工作台 AI 助手', 'resolution': '2K', 'max_images': 16,
                'max_replacement_references': 10, 'max_group_slots': 8, 'automatic_retries': 0,
                'generation_options': [{'id': 'minimax', 'name': '工作台图片模型', 'configured': True,
                                        'models': ['minimax-image', 'qwen-image-2.1', 'zimage']}]}

    def validate_generation(self, provider_id, model):
        if provider_id not in {'minimax', 'shiying'} or model not in {'minimax-image', 'qwen-image-2.1', 'zimage'}:
            raise HTTPException(422, '请选择工作台支持的图片模型')
        return {'provider_id': 'minimax', 'model': model}

    def generate(self, prompt, images, aspect, output, settings):
        from .image_studio import ImageRequest
        model = settings.get('model') or 'minimax-image'
        self.validate_generation(settings.get('provider_id', 'minimax'), model)
        from .atlas_generation import compile_request, focus_canvas, restore_focus, locks_neutral_background, preserve_neutral_background
        from .image_prompt_optimizer import available, optimize_image_prompt
        output.mkdir(parents=True, exist_ok=True)
        original = images[0]
        images, contract, source_box = focus_canvas(images, settings.get('edit_contract', {}), output)
        prompt, images = compile_request(model, images, contract)
        with Image.open(images[0]) as source:
            factor = (4096 if settings.get('resolution') == '4K' else 2048) / max(source.size)
            size = 'x'.join(str(max(256, round(side * factor / 16) * 16)) for side in source.size)
        raw_images = [path.read_bytes() for path in images]
        optimized = {'optimizer': {'status': 'not_configured'}}
        if model != 'zimage' and available():
            width, height = map(int, size.split('x'))
            optimized = optimize_image_prompt(prompt, raw_images, width=width, height=height,
                                              model_family='minimax-image' if model == 'minimax-image' else 'qwen21')
            prompt = optimized['prompt']
        output.mkdir(parents=True, exist_ok=True)
        (output / 'generation-prompt.txt').write_text(prompt, encoding='utf-8')
        write_json(output / 'generation-inputs.json', {'protocol': 'clean-edit-v1', 'model': model,
                   'images': [{'name': path.name, 'sha256': hashlib.sha256(raw).hexdigest()} for path, raw in zip(images, raw_images)],
                   'source_box': source_box,
                   'optimizer': optimized['optimizer']})
        values = ['data:image/png;base64,' + base64.b64encode(raw).decode() for raw in raw_images]
        try:
            job = self.studio.create(ImageRequest(prompt=prompt, model=model, image=values, size=size,
                                                   optimize_prompt=False, extra_body={'atlas_internal': True}),
                                     current()['principal'])
        except HTTPException as error:
            raise ai_provider.ProviderError(str(error.detail)) from error
        output.mkdir(parents=True, exist_ok=True)
        write_json(output / 'minimax-job.json', {'job_id': job['id']})
        # 原版任务线程等待现有 GPU 队列；不另起推理服务或绕过显存调度。
        while job['status'] in {'queued', 'running'}:
            threading.Event().wait(.5)
            job = self.studio.get('jobs', job['id'])
        if job['status'] != 'completed' or not job.get('images'):
            raise ai_provider.ProviderError(job.get('error') or job.get('message') or '图片生成失败')
        result = output / 'generated.png'
        generated = self.studio.image_path(job['images'][-1]['id'])
        lock_background = locks_neutral_background(contract)
        if source_box or lock_background:
            with Image.open(original) as base, Image.open(generated) as patch:
                if lock_background:
                    with Image.open(images[0]) as clean:
                        patch = preserve_neutral_background(clean, patch)
                if source_box:
                    restore_focus(base, patch, source_box).save(result)
                else:
                    patch.save(result)
        else:
            shutil.copyfile(generated, result)
        return result

    def analyze(self, image, prompt, additional_images, response_schema=None):
        from .assistant_settings import load_assistant_settings
        from .image_prompt_optimizer import thumbnail
        from .prompt_optimizer import _decrypt_assistant_key, _provider_completion, load_assistant_providers
        if not load_assistant_settings()['enabled']:
            raise ai_provider.ProviderError('请先启用支持图片的 AI 助手', code='analysis_auth')
        for provider in load_assistant_providers():
            try:
                content = [{'type': 'text', 'text': prompt + '\n只返回 JSON。' +
                            (json.dumps(response_schema, ensure_ascii=False) if response_schema else '')}]
                content += [{'type': 'image_url', 'image_url': {'url': thumbnail(path.read_bytes())}}
                            for path in [image, *additional_images]]
                payload = {'model': provider['defaultModel'], 'messages': [{'role': 'user', 'content': content}],
                           'temperature': .1, 'response_format': {'type': 'json_object'}}
                completion = _provider_completion(provider, _decrypt_assistant_key(provider['encryptedKey']))
                text = completion('atlas', payload, True)
                text = re.sub(r'^\s*```(?:json)?\s*|\s*```\s*$', '', text.strip())
                return json.loads(text)
            except Exception:
                continue
        raise ai_provider.ProviderError('AI 助手未返回有效定位结果，请检查配置或选择手动操作', code='analysis_auth')

    def save_work(self, identifier, state=None):
        state = state or local_edits.read_state(identifier)
        records = local_edits.root(identifier) / 'minimax-works.json'
        if not state['active'] and not records.exists():
            return None
        path = local_edits.root(identifier) / f'composite-{state["revision"]}.png'
        if not path.is_file():
            return None
        known = edit_jobs.read(records) if records.exists() else {}
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        source_path = edit_jobs.folder('documents', identifier) / 'minimax-source.json'
        source = edit_jobs.read(source_path) if source_path.exists() else {}
        principal = current()['principal']
        work_key = f'minimax-atlas:{principal.id or "local"}:{identifier}'
        image_id = source.get('id') or next(iter(known.values()), None) or uuid.uuid5(uuid.NAMESPACE_URL, work_key).hex
        job_id = uuid.uuid5(uuid.NAMESPACE_URL, work_key + ':job').hex
        previous = source
        try:
            previous = self.studio.get('images', image_id)
        except HTTPException as error:
            if error.status_code != 404:
                raise
        # 旧版每步创建的记录退出最近任务，文件和工程历史继续保留。
        for old_id in set(known.values()) - {image_id}:
            try:
                old = self.studio.get('images', old_id)
                old['atlas_internal'] = True
                self.studio.save('images', old)
                old_job = self.studio.get('jobs', old['job_id'])
                old_job['atlas_internal'] = True
                self.studio.save('jobs', old_job)
            except HTTPException as error:
                if error.status_code != 404:
                    raise
        with Image.open(path) as image:
            width, height = image.size
        item = {**previous, 'id': image_id, 'job_id': job_id, 'filename': f'{image_id}.png',
                'url': f'/api/image-studio/images/{image_id}/file?atlas_revision={state["revision"]}', 'width': width, 'height': height,
                'prompt': '；'.join(draft['prompt'] for draft in state['drafts'].values() if draft.get('prompt')) or '局部编辑',
                'created_at': previous.get('created_at', time.time()), 'updated_at': time.time(),
                'generation_mode': '局部编辑', 'atlas_document_id': identifier,
                'atlas_revision': state['revision'], 'key_id': principal.id if principal.role == 'api' else None,
                'key_name': principal.name if principal.role == 'api' else None,
                'favorite': previous.get('favorite', False), 'atlas_internal': False}
        item.pop('local_edit', None)
        temporary = self.studio.directory / (item['filename'] + '.atlas-saving')
        shutil.copyfile(path, temporary)
        temporary.replace(self.studio.directory / item['filename'])
        self.studio.save('images', item)
        self.studio.save('jobs', {'id': job_id, 'status': 'completed', 'phase': 'completed', 'prompt': item['prompt'],
                                 'generation_mode': '局部编辑', 'created_at': item['created_at'], 'finished_at': item['updated_at'],
                                 'total': 1, 'completed': 1, 'images': [item], 'size': f'{width}x{height}',
                                 'key_id': item['key_id'], 'key_name': item['key_name']})
        known = {value: image_id for value in known}
        known[digest] = image_id
        write_json(records, known)
        return item


def install_routes(app, studio, browser_session):
    from .atlas_generation import is_color_edit
    from .config import ROOT_DIR, WEB_DIR
    from .creative_resources import install_web_recovery
    install_web_recovery(app, ROOT_DIR, WEB_DIR)
    bridge = AtlasWorkbench(studio)

    async def scope(request: Request):
        principal = browser_session.principal(request)
        token = CONTEXT.set({'bridge': bridge, 'principal': principal})
        try:
            yield principal
        finally:
            CONTEXT.reset(token)

    router = APIRouter(prefix=PREFIX, dependencies=[Depends(scope)])
    edit_jobs.configure_runtime(data_root=lambda: current()['bridge'].data_root(), prefix=PREFIX,
                                preserve_edit_geometry=is_color_edit,
                                artifact_url=lambda path: PREFIX + '/artifacts/' + path.resolve().relative_to(current()['bridge'].data_root().resolve()).as_posix(),
                                validate_generation_settings=lambda *args: current()['bridge'].validate_generation(*args),
                                on_composite=lambda identifier, state: current()['bridge'].save_work(identifier, state))
    ai_provider.configure_runtime(capabilities=lambda: current()['bridge'].capabilities(),
                                  generate=lambda *args: current()['bridge'].generate(*args),
                                  analyze=lambda *args, **kwargs: current()['bridge'].analyze(*args, **kwargs))

    @router.post('/sources/{image_id}')
    def open_source(image_id: str):
        if not re.fullmatch('[0-9a-f]{32}', image_id):
            raise HTTPException(404, '图片不存在')
        return bridge.open_source(image_id)

    @router.post('/documents/{identifier}/save-work')
    def save_work(identifier: str):
        with edit_jobs.LOCK:
            return bridge.save_work(identifier)

    @router.get('/artifacts/{name:path}')
    def artifact(name: str):
        root = bridge.data_root().resolve()
        path = (root / name).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.suffix.lower() not in {'.png', '.jpg', '.webp', '.zip'}:
            raise HTTPException(404, '素材不存在')
        return FileResponse(path, headers={'Cache-Control': 'private, no-store'})

    @router.get('/preferences')
    def preferences():
        path = bridge.data_root() / 'preferences.json'
        return edit_jobs.read(path) if path.exists() else {'defaultImageProvider': 'minimax'}

    @router.put('/preferences')
    def save_preferences(payload: dict):
        # 只保存界面选项，不复制平台密钥或修改其他工作台设置。
        value = {'defaultImageProvider': 'minimax', 'atlas': payload.get('atlas', {})}
        bridge.data_root().mkdir(parents=True, exist_ok=True)
        write_json(bridge.data_root() / 'preferences.json', value)
        return value

    @router.get('/preferences/app')
    def app_preferences():
        return {'shortcut_bindings': {}}

    for module in (edit_jobs, local_edits, layer_edits, task_history):
        router.include_router(module.router)
    app.include_router(router)
    return bridge
