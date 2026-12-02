"""片场助手沿用工作台配置，密钥只在服务端读取。"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
from fastapi import HTTPException

from .assistant_settings import load_assistant_settings
from .browser_settings import read_json
from .prompt_optimizer import _decrypt_assistant_key, _normalize_provider_base_url, shared_assistant_providers


class StageAssistant:
    def __init__(self, root: Path):
        self.root = root

    def configured(self, _owner):
        if not load_assistant_settings(self.root / 'config/assistant-settings.json')['enabled']:
            return []
        providers = [*read_json(self.root / 'config/assistant-providers.json', []),
                     *shared_assistant_providers(self.root / 'config')]
        return [provider for provider in providers if provider.get('enabled', True)
                and provider.get('id') and provider.get('defaultModel') and provider.get('baseUrl')]

    def public(self, owner):
        providers = self.configured(owner)
        names = {}
        if any(p['baseUrl'] == 'local://assistant' for p in providers):
            from .local_assistant_models import ready_models
            names = {row['id']:row['name'] for row in ready_models()}
        return {'providers': [
            {'id': p['id'], 'name': p.get('name') or p['id'],
             'default_model': names.get(p['defaultModel'],p['defaultModel']) if p['baseUrl']=='local://assistant' else p['defaultModel'],
             'chat_models': [names.get(model,model) if p['baseUrl']=='local://assistant' else model
                             for model in dict.fromkeys([p['defaultModel'], *(p.get('models') or [])])]}
            for p in providers
        ], 'default_provider_ids': {'chat': next((p['id'] for p in providers if p['baseUrl']=='local://assistant'),
                                                 providers[0]['id'] if providers else '')}}

    async def complete(self, owner, packet, publish):
        provider = next((p for p in self.configured(owner) if p['id']==packet.get('provider')), None)
        model = packet.get('model')
        if provider and provider['baseUrl']=='local://assistant':
            from .local_assistant_models import ready_models
            allowed = [provider['defaultModel'], *(provider.get('models') or [])]
            aliases = {row['name']:row['id'] for row in ready_models() if row['id'] in allowed}
            model = aliases.get(model,model)
        if not provider or model not in [provider['defaultModel'], *(provider.get('models') or [])]:
            raise HTTPException(422, '请在设置 › AI 助手启用并选择已配置的模型')
        history = packet.get('messages', [])
        if (not isinstance(history, list) or len(history) > 100
                or not all(isinstance(m, dict) and m.get('role') in {'user', 'assistant'}
                           and isinstance(m.get('content'), str) for m in history)
                or not all(isinstance(packet.get(k), str) and len(packet[k]) <= 2_000_000
                           for k in ('system_prompt','message'))):
            raise HTTPException(422, '片场助手消息格式无效')
        content = packet['message']
        if packet.get('image_parts'):
            content = [{'type':'text','text':content}, *packet['image_parts']]
        messages = [{'role':'system','content':packet['system_prompt']}, *history,
                    {'role':'user','content':content}]
        if provider['baseUrl']=='local://assistant':
            from .local_assistant_runtime import complete
            try:
                return {'text': await asyncio.to_thread(complete, model, messages, json_mode=True)}
            except (ValueError, RuntimeError) as error:
                raise HTTPException(502, str(error)) from error
        key = _decrypt_assistant_key(provider.get('encryptedKey') or '')
        return {'text': await stream_completion(provider, key, model, messages, publish)}


async def stream_completion(provider, key, model, messages, publish):
    responses = provider.get('apiType') == 'OpenAI Responses API'
    url = _normalize_provider_base_url(provider['baseUrl']) + ('/responses' if responses else '/chat/completions')
    if responses:
        inputs = []
        for message in messages:
            content = message['content']
            if isinstance(content, list):
                content = [
                    {'type':'input_image','image_url':part['image_url']['url']} if part['type']=='image_url'
                    else {'type':'input_text','text':part['text']} for part in content
                ]
            inputs.append({**message,'content':content})
        body = {'model':model, 'stream':True, 'input':inputs}
    else:
        body = {'model':model, 'stream':True, 'messages':messages}
    headers = {'Authorization': 'Bearer ' + key} if key else {}
    pieces, size = [], 0
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(180, connect=15)) as client:
            async with client.stream('POST', url, headers=headers, json=body) as response:
                if response.status_code >= 400:
                    status = response.status_code
                    raise HTTPException(status, f'片场助手接口返回 HTTP {status}，请检查模型与 API 配置')
                if 'text/event-stream' not in response.headers.get('content-type',''):
                    data = json.loads(await response.aread())
                    if responses:
                        pieces = [part['text'] for out in data.get('output',[]) for part in out.get('content',[])
                                  if part.get('type')=='output_text']
                    else:
                        pieces = [choice.get('message',{}).get('content') or '' for choice in data.get('choices',[])[:1]]
                else:
                    async for line in response.aiter_lines():
                        if not line.startswith('data:') or line[5:].strip() in ('', '[DONE]'):
                            continue
                        event = json.loads(line[5:].strip())
                        if event.get('error') or event.get('type') in {'response.failed', 'error'}:
                            raise HTTPException(502, '模型在生成过程中返回错误')
                        if responses:
                            delta = event.get('delta') if event.get('type') == 'response.output_text.delta' else None
                        else:
                            choices = event.get('choices') or []
                            delta = choices[0].get('delta',{}).get('content') if choices else None
                        if isinstance(delta, str):
                            size += len(delta)
                            if size > 150_000:
                                raise HTTPException(502, '片场助手回复过大，请拆分任务后重试')
                            pieces.append(delta)
                            await publish(delta)
    except (httpx.HTTPError, ValueError, TypeError) as error:
        raise HTTPException(502, '片场助手连接中断或响应格式无效') from error
    text = ''.join(pieces)
    if not text.strip() or len(text) > 150_000:
        raise HTTPException(502, '片场助手返回空内容或回复过大')
    return text
