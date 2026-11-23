// 内嵌页面由工作台检查服务；独立 Web 页面直接检查当前 API。
export async function requestApiEndpoint(apiBase, useWorkbenchBridge = false, force = false) {
  if (!useWorkbenchBridge || window.parent === window) return {apiBase};
  return new Promise((resolve,reject) => {
    const nonce=crypto.randomUUID();
    const finish=result=>{clearTimeout(timer);window.removeEventListener('message',receive);result.error?reject(new Error(result.error)):resolve(result);};
    const receive=event=>{if(event.source===window.parent&&event.data?.type==='service-endpoint-result'&&event.data.nonce===nonce)finish(event.data);};
    const timer=setTimeout(()=>finish({error:'无法读取服务地址，请检查工作台连接'}),10000);
    window.addEventListener('message',receive);
    window.parent.postMessage({type:'service-endpoint-check',nonce,force},'*');
  });
}

// 功能页在每次请求前发现地址；仅本地只读请求允许换端口后重试一次。
export async function fetchApiResource(apiBase, path, options = {}, useWorkbenchBridge = false, applyEndpoint = () => {}) {
  const endpoint = await requestApiEndpoint(apiBase, useWorkbenchBridge, !['GET','HEAD'].includes(options.method || 'GET'));
  applyEndpoint(endpoint);
  const base = endpoint.apiBase;
  try { return await fetch(base + path, options); }
  catch (error) {
    if (!useWorkbenchBridge || endpoint.endpointMode !== 'local' ||
        !['GET','HEAD'].includes(options.method || 'GET') || options.signal?.aborted) throw error;
    const next = await requestApiEndpoint(base, true, true);
    if (next.endpointMode !== 'local' || next.apiBase === base) throw error;
    applyEndpoint(next);
    return fetch(next.apiBase + path, options);
  }
}

export async function requestGenerationService(apiBase, useWorkbenchBridge = false) {
  if (useWorkbenchBridge && window.parent !== window) {
    return new Promise(resolve => {
      const nonce = crypto.randomUUID();
      const finish = result => {
        clearTimeout(timer);
        window.removeEventListener('message', receive);
        resolve(result);
      };
      const receive = event => {
        if (event.source === window.parent && event.data?.type === 'generation-service-result' && event.data.nonce === nonce) finish(event.data);
      };
      const timer = setTimeout(() => {
        window.alert('无法确认后端服务状态，请检查服务连接后重试。');
        finish({allowed:false});
      }, 10000);
      window.addEventListener('message', receive);
      window.parent.postMessage({type:'generation-service-check',nonce}, '*');
    });
  }
  try {
    const response = await fetch(`${apiBase}/api/status`, {signal:AbortSignal.timeout(5000)});
    if (response.ok) return {allowed:true,apiBase};
  } catch {}
  window.alert('后端服务未启动，请先启动后端服务后再点击生成。');
  return {allowed:false};
}
