// 内嵌页面由工作台检查服务；独立 Web 页面直接检查当前 API。
export async function requestApiEndpoint(apiBase, useWorkbenchBridge = false, force = false) {
  if (!useWorkbenchBridge || window.parent === window) return {apiBase};
  return requestWorkbenchService('service-endpoint-check','service-endpoint-result',10000,{force},'无法读取服务地址，请检查工作台连接');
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

function requestWorkbenchService(action, resultType, timeout, data = {}, timeoutMessage = '当前无法连接生成服务，请检查服务状态后重试。') {
  return new Promise((resolve,reject) => {
    const nonce = crypto.randomUUID();
    const finish = result => {
      clearTimeout(timer);
      window.removeEventListener('message',receive);
      result.error ? reject(new Error(result.error)) : resolve(result);
    };
    const receive = event => {
      if (event.source === window.parent && event.data?.type === resultType && event.data.nonce === nonce) finish(event.data);
    };
    const timer = setTimeout(() => finish({error:timeoutMessage}),timeout);
    window.addEventListener('message',receive);
    window.parent.postMessage({type:action,nonce,...data},'*');
  });
}

export function promptToStartGenerationService(start) {
  const dialog = document.createElement('dialog');
  dialog.className = 'generation-service-dialog';
  dialog.setAttribute('aria-label','生成服务未启动');
  dialog.innerHTML = '<h2>生成服务未启动</h2><p>启动后可继续生成，当前创作内容会保留。</p><p role="status"></p><div><button type="button" data-start>启动生成服务</button><button type="button" data-cancel autofocus>取消</button></div>';
  const startButton = dialog.querySelector('[data-start]');
  const cancelButton = dialog.querySelector('[data-cancel]');
  const status = dialog.querySelector('[role="status"]');
  return new Promise(resolve => {
    cancelButton.onclick = () => dialog.close();
    dialog.addEventListener('cancel',event => { if (startButton.disabled) event.preventDefault(); });
    startButton.onclick = async () => {
      startButton.disabled = cancelButton.disabled = true;
      status.textContent = '正在启动生成服务…';
      try { if (await start() !== false) dialog.close('started'); else status.textContent = ''; }
      catch (error) { status.textContent = error.message || String(error); }
      finally { startButton.disabled = cancelButton.disabled = false; }
    };
    dialog.addEventListener('close',() => { dialog.remove();resolve(dialog.returnValue === 'started'); },{once:true});
    (document.querySelector('#minimax-plan')||document.body).append(dialog);
    dialog.showModal();
  });
}

export async function startBrowserGenerationService(apiBase) {
  const response = await fetch(`${apiBase}/api/comfy/start`,{method:'POST',signal:AbortSignal.timeout(15000)})
    .catch(() => { throw new Error('无法连接服务主机，请在运行工作台的电脑上启动生成服务。'); });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.ok === false) throw new Error(data.detail || data.message || '请在服务主机上启动生成服务。');
}

export async function checkGenerationService(apiBase, coordinated = false) {
  try {
    const response = await fetch(`${apiBase}/api/status`, {signal:AbortSignal.timeout(5000)});
    return response.ok && (coordinated || !(await response.json()).backend_start?.manually_stopped);
  } catch { return false; }
}

export async function requestGenerationService(apiBase, useWorkbenchBridge = false, {offerStart = false} = {}) {
  if (useWorkbenchBridge && window.parent !== window) {
    try {
      const result = await requestWorkbenchService('generation-service-check','generation-service-result',10000,{offerStart});
      if (result.allowed || !offerStart) return result;
      const started = await promptToStartGenerationService(async () => {
        const response = await requestWorkbenchService('generation-service-start','generation-service-start-result',300000);
        return response.started;
      });
      return {...result,started};
    } catch (error) {
      if (offerStart) throw error;
      window.alert(error.message);
      return {allowed:false};
    }
  }
  if (await checkGenerationService(apiBase)) return {allowed:true,apiBase};
  if (offerStart) return {allowed:false,started:await promptToStartGenerationService(() => startBrowserGenerationService(apiBase))};
  window.alert('后端服务未启动，请先启动后端服务后再点击生成。');
  return {allowed:false};
}
