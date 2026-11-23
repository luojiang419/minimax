// 仅由隔离预览服务注入，不进入正常启动路径，不连接用户的正式服务。
window.MinimaxSegmentDemo = true;
window.MinimaxBrowser = {assetBase:location.origin+'/'};
const previewService = () => ({running:true,web_url:location.origin,managed:false,message:'分段编辑隔离预览'});
window.__TAURI__ = {
  core:{invoke:async(command,args={})=>{
    if(['service_status','service_endpoint'].includes(command))return previewService();
    if(['start_service','start_aux_service'].includes(command))return {status:previewService()};
    if(command==='get_panel_settings')return {generation_engine:'local',acceleration_mode:'standard',default_steps:20,preflight_enabled:false,reduce_motion:true,workbench_reference_model:'fl2va',download_mode:'ask',cloud_clone_reference_type:'source'};
    if(command==='get_assistant_settings')return {enabled:false};
    if(command==='get_assistant_providers')return {providers:[]};
    if(command==='get_update_settings')return {policy:'disabled',networkMode:'direct'};
    if(command==='get_upscale_settings')return {settings:{engine:'realesrgan',topaz_model:'prob-4'},topaz:{ready:false},models:[],starlight:{message:'隔离预览'}};
    if(command==='cloud_h3_configured')return false;
    if(command==='aux_runtime_available')return true;
    if(command==='cloud_clone_capabilities')return {native_materials:false};
    if(['list_local_works','list_remote_works'].includes(command))return {items:[],total:0};
    if(command==='get_workbench_version')return '0.4.155';
    if(command==='restore_workbench_state')return {};
    if(command==='api_status')return {running:false,jobs:[],message:'隔离预览，未连接生成服务'};
    if(command==='system_resources')return {};
    if(command==='install_directory_status')return {path:'分段编辑隔离源码',source:'preview'};
    if(command==='storage_paths')return {output:'隔离预览不写作品',database:'仅浏览器草稿'};
    if(command.startsWith('get_')||command.startsWith('list_')||command==='persist_workbench_state')return {};
    throw new Error('此隔离演示仅开放页面操作与分段方案预览。');
  }},
  event:{listen:async()=>()=>{}},
  webviewWindow:{getCurrentWebviewWindow:()=>({onDragDropEvent:async()=>()=>{}})},
};
if(window.top===window){
  document.addEventListener('DOMContentLoaded',()=>{
    const host=document.querySelector('#minimax-plan .titlebar');
    if(!host)return;
    const badge=document.createElement('span');badge.textContent='分段编辑 · 隔离预览';badge.style.cssText='color:var(--mm-green);font-size:11px;margin-left:12px';host.append(badge);
  });
}
