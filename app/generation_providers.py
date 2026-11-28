from __future__ import annotations

import base64
from threading import Lock
from time import monotonic, sleep
from typing import Literal
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, HttpUrl, JsonValue, StrictBool, StrictFloat, StrictInt, StrictStr, model_validator

from .browser_settings import read_json, write_json
from .qwen_keys import check_management_request, protect_key

Scalar = StrictBool | StrictInt | StrictFloat | StrictStr
Kind = Literal['image', 'video']
ProfileKind = Literal['image', 'video', 'voice']


class Parameter(BaseModel):
    key: str = Field(pattern=r'^[A-Za-z_][A-Za-z0-9_]*$')
    label: str = Field(min_length=1)
    type: Literal['text', 'number', 'integer', 'select', 'boolean']
    default: Scalar | None = None
    options: list[Scalar] = Field(default_factory=list)
    min: float | None = None
    max: float | None = None
    required: bool = False

    @model_validator(mode='after')
    def check_definition(self):
        if self.type == 'select' and not self.options:
            raise ValueError(f'{self.label}需要至少一个选项')
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(f'{self.label}的最小值超过最大值')
        if self.default is not None:
            self.value(self.default)
        return self

    def value(self, value):
        correct = {
            'number': type(value) in (int, float),
            'integer': type(value) is int,
            'boolean': type(value) is bool,
            'text': type(value) is str,
            'select': any(type(value) is type(option) and value == option for option in self.options),
        }
        if not correct[self.type]:
            raise ValueError(f'{self.label}的值不符合配置')
        if self.type in ('number', 'integer') and (self.min is not None and value < self.min
                                                  or self.max is not None and value > self.max):
            raise ValueError(f'{self.label}超出允许范围')
        return value


class GenerationModel(BaseModel):
    id: str = Field(min_length=1)
    parameters: list[Parameter] = Field(default_factory=list)


class Profile(BaseModel):
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,80}$')
    name: str = Field(min_length=1)
    kind: ProfileKind
    protocol: Literal['openai', 'json', 'compshare'] = 'openai'
    enabled: bool = True
    preset: str = ''
    base_url: HttpUrl
    model: str = Field(min_length=1)
    parameters: list[Parameter] = Field(default_factory=list)
    models: list[GenerationModel] = Field(default_factory=list)
    submit_path: str = ''
    status_path: str = ''
    reference_key: str = Field(default='', pattern=r'^(?:[A-Za-z_][A-Za-z0-9_]*)?$')
    result_path: str = ''
    task_id_path: str = 'id'
    status_field: str = 'status'
    content_path: str = ''
    extra: dict[str, JsonValue] = Field(default_factory=dict)
    api_key: str | None = None

    @model_validator(mode='after')
    def check_contract(self):
        ids = [self.model, *(model.id for model in self.models)]
        if len(ids) != len(set(ids)):
            raise ValueError('同一平台的模型 ID 须唯一')
        for parameters in (self.parameters, *(model.parameters for model in self.models)):
            keys = [parameter.key for parameter in parameters]
            if len(keys) != len(set(keys)) or {'model', 'prompt', self.reference_key} & set(keys):
                raise ValueError('参数字段须唯一，model、prompt 和参考素材由工作台填写')
        if self.base_url.username or self.base_url.password or self.base_url.fragment or self.base_url.query:
            raise ValueError('服务地址请填写 API 基础地址，凭据填入 API Key')
        for path in (self.submit_path, self.status_path, self.content_path):
            if path and (path.startswith('//') or '://' in path):
                raise ValueError('接口路径须相对于 API 基础地址')
        if self.protocol == 'compshare' and self.kind != 'video':
            raise ValueError('优云智算 H3 用于视频生成')
        if self.protocol == 'json' and not self.submit_path:
            raise ValueError('自定义 JSON 接口需要提交路径')
        return self

    def endpoint(self, path):
        return f'{str(self.base_url).rstrip("/")}/{path.lstrip("/")}'

    def for_model(self, model_id):
        if not model_id or model_id == self.model:
            return self
        selected = next((item for item in self.models if item.id == model_id), None)
        if selected is None:
            raise ValueError('所选模型已从此 API 配置移除')
        return self.model_copy(update={'model': selected.id, 'parameters': selected.parameters})

    def payload(self, request):
        fields = {p.key: p for p in self.parameters}
        if request.parameters.keys() - fields.keys():
            raise ValueError('生成参数已变化，请重新选择模型后提交')
        body = {**self.extra, 'model': self.model, 'prompt': request.prompt.strip()}
        for name, field in fields.items():
            value = request.parameters.get(name, field.default)
            if value is None or value == '' and field.type == 'text':
                if field.required:
                    raise ValueError(f'请填写{field.label}')
            else:
                body[name] = field.value(value)
        if request.references:
            if not self.reference_key and not (self.kind == 'video' and self.protocol in {'openai', 'compshare'}):
                raise ValueError('此 API 配置未声明参考素材')
            if self.reference_key:
                body[self.reference_key] = request.references
        return body


class CapabilityRequest(BaseModel):
    id: str
    base_url: HttpUrl
    model: str = ''
    kind: ProfileKind = 'image'
    api_key: str | None = None


def model_parameters(model):
    definition = model.get('parameters', model.get('input_schema'))
    if isinstance(definition, list):
        return [Parameter.model_validate(field) for field in definition]
    if not isinstance(definition, dict):
        return None
    fields = []
    for key, item in definition.get('properties', {}).items():
        if key in {'model', 'prompt'}:
            continue
        kind = 'select' if item.get('enum') else {'string':'text', 'boolean':'boolean', 'number':'number', 'integer':'integer'}.get(item.get('type'))
        if kind:
            fields.append(Parameter(
                key=key, label=item.get('title') or key, type=kind, options=item.get('enum', []),
                default=item.get('default'), min=item.get('minimum'), max=item.get('maximum'),
                required=key in definition.get('required', []),
            ))
    return fields


class Generation(BaseModel):
    profile_id: str
    model: str | None = None
    request_id: str
    prompt: str = Field(min_length=1, max_length=12000)
    parameters: dict[str, Scalar] = Field(default_factory=dict)
    references: list[str] = Field(default_factory=list, max_length=20)


def _lookup(data, path):
    for key in path.split('.'):
        if isinstance(data, list) and key.isdecimal():
            index = int(key)
            data = data[index] if index < len(data) else None
        elif isinstance(data, dict):
            data = data.get(key)
        else:
            return None
    return data


def _checked(response):
    if not response.is_success:
        raise ValueError(f'生成服务返回 HTTP {response.status_code}')
    return response


def _media(client, item):
    if isinstance(item, dict):
        item = item.get('b64_json') or item.get('url') or item.get('video_url') or item.get('image_url')
    if not isinstance(item, str):
        raise ValueError('生成服务未返回媒体地址或 Base64 内容')
    if item.startswith(('https://', 'http://')):
        return _checked(client.get(item, follow_redirects=True)).content
    return base64.b64decode(item.partition(',')[2] if item.startswith('data:') else item, validate=True)


def _binary_response(response, kind):
    content_type = response.headers.get('content-type', '').split(';', 1)[0]
    if content_type.startswith(f'{kind}/') or content_type == 'application/octet-stream':
        return response.content
    return None


def generate(profile, key, body, references, request_id, check):
    headers = {'Idempotency-Key': request_id}
    if key:
        headers['Authorization'] = f'Bearer {key}'
    kind = profile.kind
    openai_video = profile.protocol == 'openai' and kind == 'video'
    compshare = profile.protocol == 'compshare'
    path = profile.submit_path or ('videos' if kind == 'video' else 'images/generations')
    with httpx.Client(timeout=120) as client:
        if compshare:
            content = [{'type': 'text', 'text': body['prompt']}]
            content.extend({'type': 'image_url', 'image_url': {'url': reference}, 'role': 'reference_image'}
                           for reference in references)
            payload = {name: value for name, value in body.items() if name != 'prompt'}
            response = client.post(profile.endpoint('minimax/v2/video_generation'), headers=headers,
                                   json={**payload, 'content': content})
        elif openai_video:
            if len(references) > 1:
                raise ValueError('OpenAI 兼容视频 API 支持一张参考图')
            parts = {name: (None, str(value).lower() if isinstance(value, bool) else str(value))
                     for name, value in body.items()}
            if references:
                mime, separator, raw = references[0].partition(';base64,')
                if not separator or mime not in ('data:image/png', 'data:image/jpeg', 'data:image/webp'):
                    raise ValueError('请选择 PNG、JPG 或 WebP 视频参考图')
                parts['input_reference'] = ('reference.' + mime.split('/')[-1], base64.b64decode(raw, validate=True), mime[5:])
            response = client.post(profile.endpoint(path), headers=headers, files=parts)
        else:
            response = client.post(profile.endpoint(path), headers=headers, json=body)
        response = _checked(response)
        binary = _binary_response(response, kind)
        if binary is not None:
            return [binary]
        data = response.json()
        status_path = profile.status_path or ('videos/{id}' if openai_video else '')
        content_path = profile.content_path or ('videos/{id}/content' if openai_video else '')
        result_path = profile.result_path or ('data' if kind == 'image' else 'url')
        task_id_path = profile.task_id_path
        status_field = profile.status_field
        if compshare:
            status_path = 'minimax/v2/query/video_generation/{id}'
            result_path = 'task.content.url'
            task_id_path = 'task_id'
            status_field = 'task.status'
        result = _lookup(data, result_path) or (_lookup(data, 'video_url') if kind == 'video' and not profile.result_path else None)
        identifier = _lookup(data, task_id_path)
        if result is None and identifier is not None and status_path:
            identifier = quote(str(identifier), safe='')
            deadline = monotonic() + 30 * 60
            while True:
                check()
                status = str(_lookup(data, status_field)).lower()
                if status in {'failed', 'error', 'canceled', 'cancelled', 'violation'}:
                    raise ValueError(f'生成服务任务{status}')
                result = _lookup(data, result_path) or (_lookup(data, 'video_url') if kind == 'video' and not profile.result_path else None)
                if result is not None:
                    break
                if status in {'completed', 'succeeded', 'success', 'done'}:
                    if not content_path:
                        break
                    response = _checked(client.get(profile.endpoint(content_path.replace('{id}', identifier)), headers=headers))
                    return [response.content]
                if monotonic() >= deadline:
                    raise TimeoutError('等待生成服务完成超时')
                sleep(2)
                data = _checked(client.get(profile.endpoint(status_path.replace('{id}', identifier)), headers=headers)).json()
        items = result if isinstance(result, list) else [result]
        if not items or result is None:
            raise ValueError('生成服务未返回可保存的作品')
        output = []
        for item in items:
            check()
            output.append(_media(client, item))
        return output


def install_routes(app, root, jobs, image_studio):
    router = APIRouter(prefix='/api/generation-providers', dependencies=[Depends(check_management_request)])
    path = root / 'config/generation-providers.json'
    lock = Lock()

    def get(profile_id):
        row = next((row for row in read_json(path, []) if row['id'] == profile_id), None)
        if row is None:
            raise HTTPException(404, '生成 API 配置已删除')
        return row

    @router.get('')
    def list_profiles():
        return [{**{name: value for name, value in row.items() if name != 'encrypted_key'},
                 'has_key': bool(row.get('encrypted_key'))} for row in read_json(path, [])]

    def discovery_connection(request):
        if request.base_url.username or request.base_url.password or request.base_url.query or request.base_url.fragment:
            raise HTTPException(422, '服务地址请填写 API 基础地址')
        prior = next((row for row in read_json(path, []) if row['id'] == request.id), None)
        key = request.api_key
        if key is None and prior and prior.get('encrypted_key') and prior['base_url'] == str(request.base_url):
            key = protect_key(bytes.fromhex(prior['encrypted_key']), decrypt=True).decode()
        return f'{str(request.base_url).rstrip("/")}/models', {'Authorization': f'Bearer {key}'} if key else {}

    @router.post('/models')
    def discover_models(request: CapabilityRequest):
        url, headers = discovery_connection(request)
        try:
            upstream = _checked(httpx.get(url, headers=headers, timeout=15)).json()
            models = []
            seen = set()
            for row in upstream.get('data', []):
                if not isinstance(row, dict) or not isinstance(row.get('id'), str) or row['id'] in seen:
                    continue
                kinds = row.get('output_modalities') or row.get('modalities') or []
                if not kinds:
                    kind = row.get('type') or row.get('kind')
                    kinds = [kind] if kind in {'image', 'video', 'audio', 'voice', 'text', 'chat', 'embedding'} else []
                if isinstance(kinds, str):
                    kinds = [kinds]
                wanted = {'audio', 'voice'} if request.kind == 'voice' else {request.kind}
                if kinds and wanted.isdisjoint(kinds):
                    continue
                seen.add(row['id'])
                models.append({'id': row['id'], 'parameters': model_parameters(row)})
            return {'models': models}
        except (ValueError, httpx.HTTPError) as error:
            raise HTTPException(422, f'拉取模型失败：{error}') from error

    @router.post('/capabilities')
    def capabilities(request: CapabilityRequest):
        url, headers = discovery_connection(request)
        try:
            response = httpx.get(f'{url}/{quote(request.model, safe="")}', headers=headers, timeout=15)
            if response.status_code in (404, 405):
                catalog = _checked(httpx.get(url, headers=headers, timeout=15)).json()
                model = next((row for row in catalog.get('data', []) if row.get('id') == request.model), {})
            else:
                model = _checked(response).json()
            fields = model_parameters(model)
        except (ValueError, httpx.HTTPError) as error:
            raise HTTPException(422, f'读取模型参数失败：{error}') from error
        return {'parameters': fields or [], 'has_schema': fields is not None}

    @router.put('')
    def save_profile(profile: Profile):
        with lock:
            rows = read_json(path, [])
            prior = next((row for row in rows if row['id'] == profile.id), {})
            same_service = prior.get('base_url') == str(profile.base_url) and prior.get('protocol') == profile.protocol
            encrypted = prior.get('encrypted_key', '') if same_service else ''
            if profile.api_key is not None:
                encrypted = protect_key(profile.api_key.encode()).hex() if profile.api_key else ''
            row = {**profile.model_dump(mode='json', exclude={'api_key'}), 'encrypted_key': encrypted}
            write_json(path, [item for item in rows if item['id'] != profile.id] + [row])
        return list_profiles()

    @router.delete('/{profile_id}')
    def delete_profile(profile_id: str):
        with lock:
            write_json(path, [row for row in read_json(path, []) if row['id'] != profile_id])
        return list_profiles()

    @router.post('/voice/{profile_id}/preview')
    def preview_voice(profile_id: str):
        row = get(profile_id)
        if row['kind'] != 'voice' or not row.get('enabled', True):
            raise HTTPException(422, '请选择已启用的声音服务')
        profile = Profile.model_validate(row)
        key = protect_key(bytes.fromhex(row['encrypted_key']), decrypt=True).decode() if row.get('encrypted_key') else ''
        headers = {'Authorization': f'Bearer {key}'} if key else {}
        payload = {**profile.extra, 'model': profile.model, 'input': '你好，这是一段声音服务测试。'}
        if profile.protocol == 'openai':
            payload.setdefault('voice', 'alloy')
        for parameter in profile.parameters:
            if parameter.default is not None:
                payload[parameter.key] = parameter.default
        try:
            response = _checked(httpx.post(profile.endpoint(profile.submit_path or 'audio/speech'),
                                           headers=headers, json=payload, timeout=90))
            kind = response.headers.get('content-type', 'audio/wav').split(';', 1)[0]
            if kind != 'application/octet-stream' and not kind.startswith('audio/'):
                raise ValueError('声音服务未返回音频')
            return {'audio': f'data:{kind};base64,' + base64.b64encode(response.content).decode('ascii')}
        except (ValueError, httpx.HTTPError) as error:
            raise HTTPException(422, str(error)) from error

    @router.post('/{kind}/jobs', status_code=202)
    def submit(kind: Kind, request: Generation):
        row = get(request.profile_id)
        if row['kind'] != kind:
            raise HTTPException(422, '生成 API 类型与当前创作页不一致')
        if not row.get('enabled', True):
            raise HTTPException(422, '此生成 API 已停用')
        try:
            profile = Profile.model_validate(row).for_model(request.model)
            body = profile.payload(request)
            if not body['prompt']:
                raise ValueError('请输入生成提示词')
            key = protect_key(bytes.fromhex(row['encrypted_key']), decrypt=True).decode() if row.get('encrypted_key') else ''
            def perform(check):
                return generate(profile, key, body, request.references, request.request_id, check)

            if kind == 'image':
                return image_studio.create_provider_job(profile, request, body, perform)
            return jobs.create_provider_job(profile, request, body, perform)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    app.include_router(router)
