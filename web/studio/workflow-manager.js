// 正式模型管理 iframe 的同源命令桥；不上传模型权重。
export function bindWorkflowManager(root, invoke, options={}) {
  const frame=root.querySelector('.workflow-manager-frame');
  if(!frame)return {show(){},refresh:async()=>{}};
  let page='workflows',lastState=null,refreshing=null,lastPublished='';
  const groups={'workflow-custom':'workflows','workflow-models':'models','workflow-downloads':'downloads'};
  const send=data=>frame.contentWindow?.postMessage(data,location.origin);
  const theme=()=>{
    const styles=getComputedStyle(root),variables={};
    for(const key of ['bg','surface','raised','field','line','text','muted','green','red']){const value=styles.getPropertyValue('--mm-'+key).trim();if(value)variables['--'+key]=value}
    const hex=(variables['--bg']||'').replace('#',''),expanded=hex.length===3?hex.split('').map(c=>c+c).join(''):hex;
    const rgb=/^[0-9a-f]{6}$/i.test(expanded)?[0,2,4].map(i=>parseInt(expanded.slice(i,i+2),16)):[];
    const light=rgb.length===3&&(rgb[0]*.2126+rgb[1]*.7152+rgb[2]*.0722)>140;
    send({type:'workflow-manager-theme',variables,colorScheme:light?'light':'dark'});
  };
  const request=(action,args={})=>options.command?options.command(action,args):invoke('workflow_manager',{action,args});
  const publish=state=>{if(lastState&&state.revision<lastState.revision)return;lastState=state;const signature=JSON.stringify([state.defaults,state.workflows.map(w=>[w.id,w.name,w.state,w.usable])]);if(signature===lastPublished)return;lastPublished=signature;options.updated?.(state);window.dispatchEvent(new CustomEvent('workflow-library-updated',{detail:state}));};
  async function refresh(){if(refreshing)return refreshing;refreshing=request('state').then(state=>{publish(state);return state}).finally(()=>refreshing=null);return refreshing;}
  window.addEventListener('message',async event=>{
    if(event.origin!==location.origin||event.source!==frame.contentWindow)return;
    const data=event.data||{};
    if(data.type==='workflow-manager-ready'){send({type:'workflow-manager-page',page});theme();return;}
    if(data.type==='workflow-manager-navigation'&&['workflows','models','downloads'].includes(data.page)){if(page!==data.page){page=data.page;options.navigate?.(page)}return;}
    if(data.type==='workflow-manager-create'){options.create?.(data.kind);return;}
    if(data.type==='workflow-manager-updated'){refresh().catch(options.error||console.error);return;}
    if(data.type!=='workflow-manager-call'||typeof data.id!=='string')return;
    try{
      const result=data.action==='state'&&lastState&&!frame.getClientRects().length?lastState:data.action==='pick_path'?(window.MinimaxBrowser||options.remote?.()?{unsupported:true}:await invoke('pick_external_model_path',{kind:data.args?.kind})):await request(data.action,data.args||{});
      if(result?.models)publish(result);
      send({type:'workflow-manager-result',id:data.id,result});
    }catch(error){send({type:'workflow-manager-result',id:data.id,error:String(error.message||error)})}
  });
  root.addEventListener('click',event=>{const nav=event.target.closest('[data-target]')?.dataset.target;if(['workbench','image-studio','image'].includes(nav))refresh().catch(options.error||console.error)});
  frame.addEventListener('load',()=>{send({type:'workflow-manager-page',page});theme()});new MutationObserver(theme).observe(root,{attributes:true,attributeFilter:['data-theme','style']});
  return {show(group){page=groups[group]||group;if(!frame.dataset.loaded){const url=new URL(frame.dataset.src,document.baseURI);url.searchParams.set('page',page);frame.src=url.href;frame.dataset.loaded='true'}send({type:'workflow-manager-page',page});refresh().catch(options.error||console.error)},refresh,get state(){return lastState}};
}
