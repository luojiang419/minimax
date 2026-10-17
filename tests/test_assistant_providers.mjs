import test from 'node:test';
import assert from 'node:assert/strict';
import {ASSISTANT_PRESETS,normalizedAssistantUrl} from '../desktop-workbench/src/assistant-providers.js';

test('供应商预设的兼容路径不追加多余 v1，完整端点可还原', () => {
  for(const preset of ASSISTANT_PRESETS.filter(p=>p.url)) {
    const base=normalizedAssistantUrl(preset.url);
    assert.equal(normalizedAssistantUrl(`${base}/chat/completions/`),base);
    assert.equal(normalizedAssistantUrl(`${base}/models`),base);
  }
  assert.equal(normalizedAssistantUrl('api.deepseek.com/'),'https://api.deepseek.com/v1');
  assert.equal(normalizedAssistantUrl('127.0.0.1:8080'),'http://127.0.0.1:8080/v1');
  assert.throws(()=>normalizedAssistantUrl('https://example.com?api_key=secret'));
});
