import {currentLanState} from './lan-client.js';

const READ_COMMANDS=new Set(['workflow_center','get_upscale_settings','get_external_models','companion_integration']);
const SERVICE_COMMANDS=new Set(['service_status','service_endpoint','start_aux_service','service_runtime_available','aux_runtime_available']);

export function createNativeLanBridge(nativeInvoke,{browser=false,fetcher=(...args)=>fetch(...args),applyState=state=>{window.MinimaxLan=state;}}={}){
  const ready=browser?Promise.resolve(null):nativeInvoke('lan_client_state').then(state=>{
    if(state?.native_client)applyState(state);
    return state;
  }).catch(error=>{console.debug('Native LAN bootstrap:',error);return null;});
  const active=()=>!window.MinimaxLite&&Boolean(currentLanState()?.native_client&&currentLanState()?.server);
  const handles=name=>active()&&(READ_COMMANDS.has(name)||SERVICE_COMMANDS.has(name));
  async function endpoint(){return nativeInvoke('lan_client_endpoint');}
  async function invoke(name,args={}){
    if(name==='service_runtime_available'||name==='aux_runtime_available')return true;
    const service=await endpoint();
    if(name==='service_endpoint')return service;
    const status={running:true,managed:false,backend_running:false,web_url:service.web_url,message:'已连接局域网服务器，本机不执行生成',native_client:true};
    if(name==='service_status')return status;
    if(name==='start_aux_service')return {status};
    const request={...args};
    if(name==='workflow_center')request.request={...args.request,desktop:false};
    const response=await fetcher(service.web_url+'/api/workbench/command/'+name,{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(request),
    });
    const value=await response.json();
    if(!response.ok)throw new Error(typeof value.detail==='string'?value.detail:'服务器配置读取失败');
    return value;
  }
  return {ready,active,handles,invoke,endpoint};
}
