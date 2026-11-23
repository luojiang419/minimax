// 仅供本机浏览器演示：图片、视频、队列和作品均调用真实 H3 API。
// 系统设置、更新、账号和磁盘管理仍由桌面程序处理。
(() => {
  const api = async (path, options={}) => {
    const response = await fetch(path, options);
    const value = await response.json();
    if (!response.ok) throw new Error(value.detail || `请求失败 ${response.status}`);
    return value;
  };
  const service = async () => { await api('/api/node-info'); return {running:true,web_url:location.origin,message:'本机浏览器演示 · 图片与视频使用真实共用后端',managed:false}; };
  const invoke = async (command, args={}) => {
    if (command === 'service_status') return service();
    if (command === 'api_status') return api('/api/status');
    if (command === 'system_resources') return api('/api/resources');
    if (command === 'aux_runtime_available') return true;
    if (command === 'start_service' || command === 'start_aux_service') return {status:await service()};
    if (command === 'get_panel_settings') {
      const config = await api('/api/config');
      return {generation_engine:'local',acceleration_mode:config.acceleration_mode,nsfw_enabled:config.nsfw_enabled,nsfw_profile:config.nsfw_profile,
        default_steps:config.defaults.steps,vram_reserve_gb:config.vram_reserve_gb,preflight_enabled:true,free_gpu_cache_after_task:false,
        prestart_comfyui:false,workbench_reference_model:'fl2va',cloud_clone_reference_type:'source',reduce_motion:false,close_behavior:'hide',download_mode:'ask'};
    }
    if (command === 'list_local_works') return api('/api/works/page?' + new URLSearchParams({...args,media_type:args.mediaType || 'all'}));
    if (command === 'get_update_settings') return {policy:'disabled',networkMode:'direct',manualProxyUrl:''};
    if (command === 'cloud_h3_configured') return false;
    if (command === 'restore_workbench_state') {
      try {return JSON.parse(localStorage.getItem('minimax-browser-demo-state') || '{}');} catch {return {};}
    }
    if (command === 'persist_workbench_state') {
      let saved={};try{saved=JSON.parse(localStorage.getItem('minimax-browser-demo-state')||'{}');}catch{}
      saved[args.kind==='cloud-tasks'?'cloudTasks':'upscales']=args.data;
      localStorage.setItem('minimax-browser-demo-state',JSON.stringify(saved));return;
    }
    if (command === 'install_directory_status') { const info = await api('/_demo/info'); return {path:info.root,source:'浏览器演示'}; }
    if (command === 'storage_paths') return api('/_demo/info');
    if (command === 'free_backend_cache') return api('/api/comfy/free',{method:'POST'});
    if (command === 'open_workbench') { window.open('/image-studio/','_blank'); return; }
    if (command === 'open_canvas') { const status=await api('/api/image-studio/status');window.open(status.backend_url,'_blank');return; }
    if (command === 'download_work') {
      const link=document.createElement('a');const id=args.sourceFilename.match(/^([a-f0-9]{32})\.png$/)?.[1];link.href=id?`/api/image-studio/images/${id}/file`:'/outputs/'+encodeURIComponent(args.sourceFilename);link.download=args.suggestedFilename||args.sourceFilename;link.click();return {saved:false};
    }
    throw new Error('浏览器演示开放图片与本地视频创作；此系统操作请在桌面工作台中使用。');
  };
  window.__TAURI__ = {core:{invoke},event:{listen:async()=>()=>{}},webviewWindow:{getCurrentWebviewWindow:()=>({onDragDropEvent:async()=>()=>{}})}};
})();
