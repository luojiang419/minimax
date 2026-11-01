let sequence=0;
const pending=new Map();
export function command(action,args={}){
  return new Promise((resolve,reject)=>{
    const id=`models-${Date.now()}-${++sequence}`;
    const timer=setTimeout(()=>{pending.delete(id);reject(Error('模型管理请求超时，请检查服务连接'))},120000);
    pending.set(id,{resolve,reject,timer});
    parent.postMessage({type:'workflow-manager-call',id,action,args},location.origin);
  });
}
window.addEventListener('message',event=>{
  if(event.source!==parent||event.origin!==location.origin)return;
  const data=event.data||{};
  if(data.type==='workflow-manager-theme'){for(const[key,value]of Object.entries(data.variables||{}))if(/^--(bg|surface|raised|field|line|text|muted|green|red)$/.test(key))document.documentElement.style.setProperty(key,value);const light=data.colorScheme==='light';document.documentElement.style.colorScheme=light?'light':'dark';document.documentElement.classList.toggle('light-theme',light);if(light){document.documentElement.style.setProperty('--green','#37765a');document.documentElement.style.setProperty('--red','#ad4c4c')}return}
  if(data.type!=='workflow-manager-result')return;
  const request=pending.get(data.id);if(!request)return;
  pending.delete(data.id);clearTimeout(request.timer);
  data.error?request.reject(Error(data.error)):request.resolve(data.result);
});
