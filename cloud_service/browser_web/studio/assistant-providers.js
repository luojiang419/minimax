export const ASSISTANT_PRESETS = [
  {name:'OpenAI 兼容（通用 URL）', url:'', model:''},
  {name:'OpenAI', url:'https://api.openai.com', model:'gpt-4.1-mini', apiType:'OpenAI Responses API'},
  {name:'DeepSeek', url:'https://api.deepseek.com/v1', model:'deepseek-flash'},
  {name:'通义千问 DashScope', url:'https://dashscope.aliyuncs.com/compatible-mode/v1', model:'qwen-plus'},
  {name:'SiliconFlow', url:'https://api.siliconflow.cn/v1', model:'deepseek-ai/DeepSeek-V3.2'},
  {name:'OpenRouter', url:'https://openrouter.ai/api/v1', model:'openai/gpt-4.1-mini'},
  {name:'智谱 GLM', url:'https://open.bigmodel.cn/api/paas/v4', model:'glm-4-flash'},
  {name:'Moonshot / Kimi', url:'https://api.moonshot.cn/v1', model:'kimi-k3.1-pro'},
  {name:'豆包 / 火山方舟', url:'https://ark.cn-beijing.volces.com/api/v3', model:''},
  {name:'Groq', url:'https://api.groq.com/openai/v1', model:'llama-3.3-70b-versatile'},
  {name:'Gemini · OpenAI 兼容', url:'https://generativelanguage.googleapis.com/v1beta/openai', model:'gemini-2.5-flash'},
  {name:'Ollama', url:'http://127.0.0.1:11434/v1', model:''},
  {name:'LM Studio', url:'http://127.0.0.1:1234/v1', model:''},
  {name:'MiniMax', url:'https://api.minimax.cn/v1', model:'MiniMax-M3.1-Flash'},
  {name:'MiniMax · 国际', url:'https://api.minimax.io/v1', model:'MiniMax-M3.1-Flash'},
];

export function activeLocalAssistant(providers) {
  return providers.find(provider => provider?.baseUrl === 'local://assistant' && provider.enabled !== false);
}

export function assistantModeProviders(providers) {
  return activeLocalAssistant(providers)
    ? providers.filter(provider => provider?.baseUrl === 'local://assistant')
    : providers.filter(provider => provider?.baseUrl !== 'local://assistant');
}

export function preferredAssistantModel(models, baseUrl, selected='') {
  const ids=[...new Set(models.filter(x=>typeof x==='string'&&x.trim()))];
  if(ids.includes(selected))return selected;
  let host='';try{host=new URL(normalizedAssistantUrl(baseUrl)).hostname}catch{}
  const preferred=host==='api.deepseek.com'?['deepseek-flash','deepseek-v4-flash']:
    host==='api.moonshot.cn'||host==='api.moonshot.ai'?['kimi-k3.1-pro','kimi-k3.1-pro-highspeed','kimi-k3','kimi-k2.5']:
    /(^|\.)minimax(?:i)?\.(cn|com|io)$/.test(host)?['MiniMax-M3.1-Flash','MiniMax-M3','MiniMax-M2.7']:[];
  for(const id of preferred)if(ids.includes(id))return id;
  if(host==='api.deepseek.com'){
    const flash=ids.filter(id=>/flash/i.test(id)).sort((a,b)=>b.localeCompare(a,undefined,{numeric:true}));
    if(flash.length)return flash[0];
  }
  const preset=ASSISTANT_PRESETS.find(item=>{try{return new URL(item.url).hostname===host}catch{return false}});
  if(preset?.model&&ids.includes(preset.model))return preset.model;
  return ids.find(id=>!/(embed|rerank|whisper|tts|speech|moderation|dall-e|image|video|bge-|stable-diffusion)/i.test(id))||ids[0]||'';
}

export function normalizedAssistantUrl(raw) {
  if (raw === 'local://assistant') return raw;
  let value = raw.trim().replace(/\/+$/, '');
  if (!value) return '';
  if (!/^https?:\/\//i.test(value)) value = `${/^(localhost|127\.|\[::1\])/i.test(value) ? 'http' : 'https'}://${value}`;
  const url = new URL(value);
  if (!['http:','https:'].includes(url.protocol) || url.username || url.password || url.search || url.hash) throw new Error('请输入不含密钥、查询参数的 HTTP 服务地址');
  const path = url.pathname.replace(/\/(responses|chat\/completions|models)\/?$/i, '').replace(/\/+$/, '');
  url.pathname = path || '/v1';
  return url.toString().replace(/\/+$/, '');
}
