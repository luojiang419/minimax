"""用户自己的助手配置与 H3 编译；与平台主 Key、主机助手配置隔离。"""
from __future__ import annotations

import json
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
import httpx

from app.prompt_optimizer import _normalize_provider_base_url, _responses_body, optimize_prompt

PUBLIC_HOSTS = {
    'api.deepseek.com', 'api.moonshot.cn', 'api.moonshot.ai', 'api.minimax.cn',
    'api.minimax.io', 'api.minimaxi.com', 'api.minimax.chat', 'api.openai.com',
    'dashscope.aliyuncs.com', 'dashscope-intl.aliyuncs.com', 'api.siliconflow.cn',
    'openrouter.ai', 'open.bigmodel.cn', 'ark.cn-beijing.volces.com',
    'api.groq.com', 'generativelanguage.googleapis.com',
}
PUBLIC_FIELDS = ('id', 'name', 'baseUrl', 'apiType', 'models', 'defaultModel', 'preset', 'autoModels', 'enabled')


def public_url(raw: str) -> str:
    url = _normalize_provider_base_url(raw)
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or parsed.hostname not in PUBLIC_HOSTS or parsed.port not in (None, 443):
        raise ValueError('云端助手请使用列表中的官方 HTTPS 接口；本机或私有网关请在桌面端配置')
    return url


class AssistantStore:
    def __init__(self, directory: Path):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        keyfile = directory / 'assistant.key'
        try:
            fd = os.open(keyfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, 'wb') as output:
                output.write(Fernet.generate_key())
        self.cipher = Fernet(keyfile.read_bytes())
        self.dbfile = directory / 'users.sqlite3'
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS assistant_profiles (user_id TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 1, providers TEXT NOT NULL DEFAULT "[]")')
            db.execute('CREATE TABLE IF NOT EXISTS portal_items (user_id TEXT NOT NULL, name TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(user_id,name))')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.dbfile, timeout=20)
        try:
            db.execute('PRAGMA journal_mode=WAL')
            with db:
                yield db
        finally:
            db.close()

    def state(self, owner: str, name: str, value=None, *, save=False):
        if name not in {'cloud-tasks', 'upscales', 'preferences', 'hidden-works'}:
            raise ValueError('状态名称无效')
        with self.connect() as db:
            if save:
                if name in {'cloud-tasks','upscales'}:
                    if not isinstance(value,list):
                        raise ValueError('任务状态必须是列表')
                    value=value[-100:]
                encoded = json.dumps(value, ensure_ascii=False)
                if len(encoded) > 2 * 1024 * 1024 or any(word in encoded for word in ('"apiKey"', '"encryptedKey"', '"refresh_token"')):
                    raise ValueError('状态包含密钥或超过容量限制')
                db.execute('INSERT INTO portal_items(user_id,name,data) VALUES(?,?,?) ON CONFLICT(user_id,name) DO UPDATE SET data=excluded.data', (owner, name, encoded))
            row = db.execute('SELECT data FROM portal_items WHERE user_id=? AND name=?', (owner, name)).fetchone()
        return json.loads(row[0]) if row else ({} if name == 'preferences' else [])

    def upsert_task(self, owner: str, kind: str, task: dict):
        if kind not in {'cloud-tasks', 'upscales'} or not isinstance(task, dict) or not task.get('id') or task.get('ownerId', owner) != owner:
            raise ValueError('任务归属或格式无效')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT data FROM portal_items WHERE user_id=? AND name=?', (owner,kind)).fetchone()
            rows = [item for item in json.loads(row[0]) if item.get('id') != task['id']] if row else []
            rows.append({**task, 'ownerId': owner})
            encoded = json.dumps(rows[-100:], ensure_ascii=False)
            if len(encoded) > 2*1024*1024 or any(word in encoded for word in ('"apiKey"','"encryptedKey"','"refresh_token"')):
                raise ValueError('任务状态包含密钥或超过容量限制')
            db.execute('INSERT INTO portal_items(user_id,name,data) VALUES(?,?,?) ON CONFLICT(user_id,name) DO UPDATE SET data=excluded.data', (owner,kind,encoded))

    def read(self, owner: str) -> dict:
        with self.connect() as db:
            row = db.execute('SELECT enabled,providers FROM assistant_profiles WHERE user_id=?', (owner,)).fetchone()
        return {'enabled': bool(row[0]), 'providers': json.loads(row[1])} if row else {'enabled': True, 'providers': []}

    def public(self, owner: str) -> list[dict]:
        return [{**{field: item.get(field) for field in PUBLIC_FIELDS}, 'hasKey': bool(item.get('secret')),
                 'serverManaged': True} for item in self.read(owner)['providers']]

    def enabled(self, owner: str, value: bool | None = None) -> dict:
        if value is not None:
            if type(value) is not bool:
                raise ValueError('助手开关必须是布尔值')
            with self.connect() as db:
                db.execute('INSERT INTO assistant_profiles(user_id,enabled) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET enabled=excluded.enabled', (owner, int(value)))
        return {'enabled': self.read(owner)['enabled']}

    def save(self, owner: str, providers) -> list[dict]:
        if not isinstance(providers, list) or len(providers) > 20:
            raise ValueError('最多保存 20 个助手配置')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT providers FROM assistant_profiles WHERE user_id=?', (owner,)).fetchone()
            existing = {item['id']: item for item in json.loads(row[0])} if row else {}
            saved, seen = [], set()
            for item in providers:
                if not isinstance(item, dict):
                    raise ValueError('助手格式无效')
                identifier = item.get('id')
                if not isinstance(identifier, str) or not identifier or len(identifier) > 100 or identifier in seen:
                    raise ValueError('助手编号无效或重复')
                seen.add(identifier)
                base = public_url(str(item.get('baseUrl', '')))
                models = item.get('models', [])
                if not isinstance(models, list) or not 1 <= len(models) <= 1000 or any(not isinstance(x, str) or not x or len(x) > 300 for x in models):
                    raise ValueError('请获取并选择有效的模型')
                model = item.get('defaultModel')
                if model not in models:
                    raise ValueError('默认模型不在可用列表中')
                key = str(item.get('apiKey') or '').strip()
                old = existing.get(identifier, {})
                if len(key) > 8192:
                    raise ValueError('API Key 过长')
                if key:
                    secret = self.cipher.encrypt(json.dumps({'owner': owner, 'url': base, 'key': key}).encode()).decode()
                elif old.get('baseUrl') == base and old.get('secret'):
                    secret = old['secret']
                else:
                    raise ValueError('请输入 API Key；更换 URL 后须重新填写')
                saved.append({'id': identifier, 'name': str(item.get('name') or model)[:100], 'baseUrl': base,
                              'apiType': 'OpenAI Responses API' if item.get('apiType') == 'OpenAI Responses API' else 'OpenAI Chat Completions API',
                              'models': list(dict.fromkeys(models)), 'defaultModel': model, 'secret': secret,
                              'preset': str(item.get('preset') or '0')[:10], 'autoModels': item.get('autoModels', True) is not False,
                              'enabled': item.get('enabled', True) is not False})
            db.execute('INSERT INTO assistant_profiles(user_id,providers) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET providers=excluded.providers', (owner, json.dumps(saved)))
        return self.public(owner)

    def credentials(self, owner: str, request: dict) -> tuple[dict, str]:
        identifier = request.get('providerId')
        saved = next((item for item in self.read(owner)['providers'] if item['id'] == identifier), None)
        base = public_url(str(request.get('baseUrl') or (saved or {}).get('baseUrl') or ''))
        key = str(request.get('apiKey') or '').strip()
        if not key and saved:
            if base != saved['baseUrl']:
                raise ValueError('更换 URL 后须重新填写 API Key')
            try:
                secret = json.loads(self.cipher.decrypt(saved['secret'].encode()))
                if secret['owner'] != owner or secret['url'] != base:
                    raise ValueError()
                key = secret['key']
            except (InvalidToken, ValueError, KeyError):
                raise ValueError('助手 Key 无法解密，请重新保存') from None
        if not key or len(key) > 8192:
            raise ValueError('请输入当前账号自己的 API Key')
        return {**(saved or {}), **request, 'baseUrl': base}, key


class PersonalAssistant:
    def __init__(self, store: AssistantStore, *, transport: httpx.BaseTransport | None = None):
        self.store, self.transport = store, transport

    def call(self, method: str, endpoint: str, key: str, body=None):
        with httpx.Client(timeout=httpx.Timeout(180, connect=15), trust_env=False, follow_redirects=False, transport=self.transport) as client:
            try:
                result = client.request(method, endpoint, headers={'Authorization': 'Bearer '+key, 'Accept': 'application/json'}, json=body)
            except httpx.HTTPError:
                raise ValueError('AI 助手连接失败或超时，请检查厂商地址与 Key') from None
        if not result.is_success:
            raise ValueError(f'AI 助手返回 HTTP {result.status_code}，请检查 Key、额度及模型权限')
        try:
            return result.json()
        except ValueError:
            raise ValueError('AI 助手没有返回有效 JSON') from None

    def models(self, owner: str, request: dict):
        provider, key = self.store.credentials(owner, request)
        data = self.call('GET', provider['baseUrl']+'/models', key)
        models = sorted({item['id'] for item in data.get('data', []) if isinstance(item, dict) and isinstance(item.get('id'), str) and item['id']})
        return {'ok': True, 'models': models, 'normalizedBaseUrl': provider['baseUrl'], 'message': '已获取可用模型' if models else '接口未返回可用模型'}

    def completion(self, provider: dict, key: str):
        def complete(_stage, body, _multimodal):
            model = str(provider.get('model') or provider.get('defaultModel') or '')
            if not model:
                raise ValueError('请先选择模型')
            responses = provider.get('apiType') == 'OpenAI Responses API'
            payload = ({'model': model, 'input': body['messages'], 'stream': False} if _stage == 'chat' else _responses_body(body, model)) if responses else {**body, 'model': model, 'stream': False}
            if urlsplit(provider['baseUrl']).hostname == 'api.deepseek.com':
                payload['thinking'] = {'type': 'disabled'}
            value = self.call('POST', provider['baseUrl']+('/responses' if responses else '/chat/completions'), key, payload)
            if responses:
                content = '\n'.join(c.get('text', '') for item in value.get('output', []) for c in item.get('content', []) if c.get('type') == 'output_text')
            else:
                content = (value.get('choices') or [{}])[0].get('message', {}).get('content', '')
            if not isinstance(content, str) or not content.strip():
                raise ValueError('助手未返回文本，请检查所选模型')
            import re
            return re.sub(r'<think>.*?</think>', '', content, flags=re.S).strip()
        return complete

    def run(self, owner: str, command: str, args: dict):
        if command == 'get_assistant_settings':
            return self.store.enabled(owner)
        if command == 'set_assistant_enabled':
            if type(args.get('enabled')) is not bool:
                raise ValueError('助手开关必须是布尔值')
            return self.store.enabled(owner, args['enabled'])
        if command == 'save_assistant_providers':
            return self.store.save(owner, args.get('providers'))
        request = args.get('request') or {}
        if command == 'fetch_assistant_models':
            return self.models(owner, request)
        if command == 'chat_assistant_api':
            provider, key = self.store.credentials(owner, request)
            messages = request.get('messages')
            if not isinstance(messages, list) or not 1 <= len(messages) <= 40 or any(not isinstance(m, dict) or m.get('role') not in {'user', 'assistant'} or not isinstance(m.get('content'), str) or len(m['content']) > 32000 for m in messages):
                raise ValueError('对话内容无效或超过 20 轮')
            return self.completion(provider, key)('chat', {'messages': messages}, False)
        if command == 'optimize_server_prompt':
            if not self.store.enabled(owner)['enabled']:
                prompt = request.get('prompt', '')
                if not isinstance(prompt, str) or not prompt.strip():
                    raise ValueError('AI 助手已关闭，请填写提示词')
                return {'prompt': prompt, 'plan': {}, 'optimizer': {'source': 'disabled'}}
            provider, key = self.store.credentials(owner, request)
            result = optimize_prompt(request, self.completion(provider, key))
            return {**result, 'optimizer': {'source': 'personal', 'name': provider.get('name', '')}}
        raise HTTPException(404, '不支持的助手操作')
