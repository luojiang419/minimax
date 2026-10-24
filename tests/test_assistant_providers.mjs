import test from 'node:test';
import assert from 'node:assert/strict';
import {ASSISTANT_PRESETS,normalizedAssistantUrl,preferredAssistantModel} from '../desktop-workbench/src/assistant-providers.js';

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

test('DeepSeek 从实际模型列表优选 Flash，显式选择保持不变',()=>{
  const models=['deepseek-v4-pro','deepseek-chat','deepseek-flash'];
  assert.equal(preferredAssistantModel(models,'https://api.deepseek.com/v1'),'deepseek-flash');
  assert.equal(preferredAssistantModel(models,'https://api.deepseek.com/v1','deepseek-v4-pro'),'deepseek-v4-pro');
  assert.equal(preferredAssistantModel(['deepseek-v4-pro','deepseek-v4.1-flash'],'https://api.deepseek.com'),'deepseek-v4.1-flash');
  assert.equal(preferredAssistantModel(['available-only'],'https://api.deepseek.com'),'available-only');
  assert.equal(ASSISTANT_PRESETS.find(p=>p.name==='MiniMax').url,'https://api.minimax.cn/v1');
});
