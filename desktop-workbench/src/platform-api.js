const invoke = window.__TAURI__?.core?.invoke || window.parent?.__TAURI__?.core?.invoke;
const ACCESS_KEY = 'minimax-platform-access';
const AUTO_KEY = 'minimax-platform-auto-login';
const USER_KEY = 'minimax-platform-user-id';
let basePromise;

async function baseUrl() {
  if (!basePromise) basePromise = invoke('platform_service_config').then(x => x.base_url);
  return basePromise;
}

async function raw(path, options = {}) {
  const base = await baseUrl();
  const headers = {...(options.headers || {})};
  if (base.startsWith('https://')) {
    let body = options.body || null;
    if (body instanceof FormData) {
      const image = body.get('image');
      const dataUrl = image instanceof Blob ? await new Promise((resolve,reject) => {
        const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(new Error('读取截图失败'));reader.readAsDataURL(image);
      }) : null;
      body = JSON.stringify({text:String(body.get('text')||''),image_data_url:dataUrl});
      path += '-json';
    }
    if (body) headers['Content-Type']='application/json';
    const response = await invoke('platform_http',{path,method:options.method||'GET',body,headers,responseType:options.responseType==='blob'?'base64':'json'});
    const data = options.responseType==='blob' && response.status<400
      ? new Blob([Uint8Array.from(atob(response.body.base64),c=>c.charCodeAt(0))],{type:response.body.mime})
      : response.body;
    if(response.status>=400){const error=new Error(typeof data?.detail==='string'?data.detail:`云服务 HTTP ${response.status}`);error.status=response.status;throw error}
    return data;
  }
  if (options.body && !(options.body instanceof FormData)) headers['Content-Type'] = 'application/json';
  const response = await fetch(base + path, {...options, headers});
  const type = response.headers.get('content-type') || '';
  const data = options.responseType==='blob' ? await response.blob() : type.includes('json') ? await response.json() : await response.text();
  if (!response.ok) { const error=new Error(typeof data?.detail === 'string' ? data.detail : `云服务 HTTP ${response.status}`); error.status=response.status; throw error; }
  return data;
}

async function refresh() {
  const token = await invoke('platform_load_refresh_token');
  if (!token) throw new Error('请先登录云端账号');
  const data = await raw('/auth/refresh', {method:'POST',body:JSON.stringify({refresh_token:token})});
  await invoke('platform_save_refresh_token', {token:data.refresh_token});
  sessionStorage.setItem(ACCESS_KEY, data.access_token);
  return data.access_token;
}

async function request(path, options = {}) {
  let token = sessionStorage.getItem(ACCESS_KEY);
  if (!token) token = await refresh();
  const headers = {...(options.headers || {}), Authorization:`Bearer ${token}`};
  try { return await raw(path, {...options,headers}); }
  catch (error) {
    if (error.status!==401) throw error;
    token = await refresh();
    return raw(path, {...options,headers:{...headers,Authorization:`Bearer ${token}`}});
  }
}

async function login(username,password,autoLogin,totpCode) {
  const data = await raw('/auth/login',{method:'POST',body:JSON.stringify({username,password,totp_code:totpCode||null})});
  await invoke('platform_save_refresh_token',{token:data.refresh_token});
  sessionStorage.setItem(ACCESS_KEY,data.access_token);
  sessionStorage.setItem(USER_KEY,data.user.id);
  localStorage.setItem(AUTO_KEY,autoLogin?'true':'false');
  return data;
}

async function rememberLogin(username,password,remember) {
  if (remember) await invoke('platform_save_login',{username,password});
  else await invoke('platform_clear_login');
}

async function rememberedLogin() { return invoke('platform_load_login'); }

async function logout() {
  const token = await invoke('platform_load_refresh_token').catch(()=>null);
  if (token) await request('/auth/logout',{method:'POST',body:JSON.stringify({refresh_token:token})}).catch(()=>{});
  await invoke('platform_clear_refresh_token');
  sessionStorage.removeItem(ACCESS_KEY);
  sessionStorage.removeItem(USER_KEY);
  localStorage.setItem(AUTO_KEY,'false');
}

async function bootstrap() {
  if (localStorage.getItem(AUTO_KEY)!=='true') return null;
  try { await refresh(); const member=await request('/me'); sessionStorage.setItem(USER_KEY,member.id); return member; } catch { return null; }
}

async function submit(payload) {
  const job = await request('/jobs',{method:'POST',headers:{'Idempotency-Key':crypto.randomUUID()},body:JSON.stringify({payload})});
  return {task_id:job.id, quoted_points:job.quoted_points};
}

async function task(taskId) {
  const job = await request(`/jobs/${encodeURIComponent(taskId)}`);
  return {task:{id:job.id,status:({succeeded:'succeeded',failed:'failed',cancelled:'cancelled',queued:'queued'})[job.status]||'running',
    resolution:job.resolution,ratio:job.ratio,duration:job.duration,archiveReady:job.archive_ready,
    content:{url:job.result_url||''},error:{message:job.error||''}}};
}

async function cancel(taskId) { return request(`/jobs/${encodeURIComponent(taskId)}/cancel`,{method:'POST'}); }
async function balance() { const wallet=await request('/wallet');return {available_points:wallet.available,reserved_points:wallet.reserved,total_points:wallet.available+wallet.reserved}; }

async function download(taskId, filename = null) {
  let token = sessionStorage.getItem(ACCESS_KEY);
  if (!token) token = await refresh();
  return invoke('platform_download_video', {jobId:taskId,token,filename});
}

export const platformApi={baseUrl,raw,request,login,logout,bootstrap,rememberLogin,rememberedLogin,submit,task,cancel,balance,download,userId:()=>sessionStorage.getItem(USER_KEY)};
