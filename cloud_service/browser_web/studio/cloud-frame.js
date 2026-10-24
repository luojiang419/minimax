// 同源云端子页面只使用主页面已验证的会话和请求适配。
if(window.parent===window){location.replace('/')}else if(window.parent.MinimaxCloudPortal){
  window.MinimaxCloudPortal=true;
  window.fetch=(...args)=>window.parent.MinimaxCloud.fetch(...args);
  document.addEventListener('DOMContentLoaded',()=>document.body.classList.add('cloud-workbench'));
}
