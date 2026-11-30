import {uploadJson,uploadText} from './media-upload.js';
import {normalizeApiBase} from './service-endpoint.js';
const ACTIVE=new Set(['running','paused','stopping']);

export class BatchExecution {
  constructor(editor,changed,status,history){Object.assign(this,{editor,changed,status,history,receipt:null,epoch:0,nodeBases:new Set(),mirroring:new Set()});}
  invoke(...args){return (globalThis.MinimaxLite?.invoke||globalThis.__TAURI__.core.invoke)(...args);}
  async endpoint(start=false){
    const supplied=this.editor.options.getBatchEndpoint?.()||{apiBase:location.origin,endpointMode:'local'};
    let base=normalizeApiBase(supplied.apiBase);
    if(supplied.endpointMode==='node'&&base)this.nodeBases.add(base);
    if(!window.MinimaxBrowser&&supplied.endpointMode!=='node'){
      const settings=await this.invoke('get_panel_settings');
      if(settings.generation_engine&&!['local','node','compute_node'].includes(settings.generation_engine))throw new Error('请切换到本地或算力节点，再开始批量生成。');
      let service=await this.invoke('service_endpoint');
      if(start){const state=await this.invoke('service_status');if(state.running===false){this.status('正在启动本地工作台服务…');await this.invoke('start_service');service=await this.invoke('service_endpoint');}}
      base=normalizeApiBase(service.web_url)||base;
    }
    if(!base)throw new Error('批量生成服务地址无效，请先连接服务');
    return base;
  }
  async request(base,path,options={}){
    const response=await fetch(base+path,{...options,headers:options.body instanceof FormData?options.headers:{'Content-Type':'application/json',...options.headers}});
    const value=await response.json().catch(()=>({}));
    if(!response.ok)throw Object.assign(new Error(value.detail||`批量服务请求失败 (${response.status})`),{status:response.status});return value;
  }
  storage(base){return 'minimax.batch-task.receipt.v1.'+base;}
  pending(base){return 'minimax.batch-task.pending.v1.'+base;}
  async connect(restore=true){
    const token=this.epoch,base=await this.endpoint();
    const capability=await this.request(base,'/api/batch-tasks/capabilities');
    if(capability.schema!=='studio.batch-tasks/v1')throw new Error('当前服务尚未支持批量任务，请更新当前节点');
    const data=await this.request(base,'/api/batch-tasks');if(token!==this.epoch)return;
    this.history(data.items||[]);
    if((typeof restore==='function'?restore():restore)&&!this.receipt){const saved=localStorage.getItem(this.storage(base)),candidate=saved||(data.items||[]).find(batch=>ACTIVE.has(batch.status))?.id;if(candidate)await this.open(candidate,base);}
    return base;
  }
  async open(identifier,base){
    const token=++this.epoch;clearTimeout(this.timer);base ||= await this.endpoint();
    const batch=await this.request(base,'/api/batch-tasks/'+encodeURIComponent(identifier));if(token!==this.epoch)return;
    this.receipt={id:batch.id,base,node:this.nodeBases.has(base)||Boolean(window.MinimaxLite)};this.acceptDraft(batch);localStorage.setItem(this.storage(base),batch.id);this.deliver(batch,base);this.watch();return batch;
  }
  acceptDraft(batch){this.revision=batch.revision||0;this.assetIds=new Set(batch.assets.map(a=>a.id));this.savedBatch=batch;}
  async saveDraft(data,start=false){
    const base=await this.endpoint(start),capability=await this.request(base,'/api/batch-tasks/capabilities');
    if(!capability.versions)throw new Error('当前节点尚未支持多版本批量任务，请更新节点服务');
    if(this.receipt&&!this.assetIds){const batch=await this.request(base,'/api/batch-tasks/'+this.receipt.id);this.acceptDraft(batch);}
    if(!this.receipt){
      const pending=localStorage.getItem(this.pending(base));
      if(pending){try{const found=await this.request(base,'/api/batch-tasks/by-request/'+pending);this.acceptDraft(found);await this.open(found.id,base);localStorage.removeItem(this.pending(base));}catch(error){if(error.status!==404)throw error;}}
    }
    const creating=!this.receipt,requestId=creating?(localStorage.getItem(this.pending(base))||crypto.randomUUID()):crypto.randomUUID();
    if(creating)localStorage.setItem(this.pending(base),requestId);
    const metadata={schema:'studio.batch-tasks/v2',request_id:requestId,draft_request_id:requestId,expected_revision:this.revision||0,auto_start:false,name:data.settings.name,mode:data.manual?'manual':'document',settings:data.settings,document_text:data.text||'',assets:data.images.map(image=>({id:image.id,name:image.name})),items:data.rows.map(row=>({key:row.key,label:row.label,prompt:row.prompt,optimized:row.optimized||'',reason:row.reason||'',references:row.references.map((r,i)=>({assetId:r.assetId,slot:r.slot||i+1,documentAlias:r.documentAlias||`图${i+1}`,purpose:r.purpose||'参考图'}))}))};
    const form=new FormData();form.append('metadata',JSON.stringify(metadata));
    for(const image of data.images){if(!creating&&this.assetIds?.has(image.id))continue;if(!image.file)throw new Error('新增参考图原始文件不可用，请重新添加');form.append('images',image.file,image.name);}
    if(data.document)form.append('document',data.document,data.document.name);
    let batch;
    try{batch=await uploadJson(base+(creating?'/api/batch-tasks':`/api/batch-tasks/${this.receipt.id}/draft`),{body:form,onProgress:p=>this.status('上传批次素材：'+uploadText(p))});}
    catch(error){
      try{const found=await this.request(base,creating?'/api/batch-tasks/by-request/'+requestId:'/api/batch-tasks/'+this.receipt.id);if(creating||found.last_draft_request===requestId)batch=found;}catch{}
      if(!batch)throw error;
    }
    this.acceptDraft(batch);localStorage.removeItem(this.pending(base));
    if(creating){this.receipt={id:batch.id,base,node:this.nodeBases.has(base)||Boolean(window.MinimaxLite)};localStorage.setItem(this.storage(base),batch.id);}
    this.deliver(batch,base);this.watch();return batch;
  }
  async enqueueVersions(keys,requestId){
    const {id,base}=this.receipt,payload={request_id:requestId,task_keys:keys,expected_revision:this.revision};let batch;
    try{batch=await this.request(base,`/api/batch-tasks/${id}/enqueue`,{method:'POST',body:JSON.stringify(payload)});}
    catch(error){
      try{const found=await this.request(base,'/api/batch-tasks/'+id);if(found.submissions?.[requestId])batch=found;}catch{}
      if(!batch)throw error;
    }
    this.deliver(batch,base);this.watch();return batch;
  }
  async submit(data,check=()=>{}){
    const base=await this.endpoint(true);check();await this.request(base,'/api/batch-tasks/capabilities');check();
    let requestId=localStorage.getItem(this.pending(base));
    if(requestId){try{const existing=await this.request(base,'/api/batch-tasks/by-request/'+encodeURIComponent(requestId));check();localStorage.removeItem(this.pending(base));return this.open(existing.id,base);}catch(error){if(error.status!==404)throw error;}}
    requestId ||= crypto.randomUUID();localStorage.setItem(this.pending(base),requestId);
    const metadata={request_id:requestId,auto_start:true,name:data.settings.name,settings:data.settings,document_text:data.text,
      assets:data.images.map(image=>({id:image.id,name:image.name})),
      items:data.rows.map(row=>({label:row.label,prompt:row.prompt,reason:row.reason,references:row.references.map(binding=>({assetId:binding.assetId,documentAlias:binding.documentAlias,purpose:binding.purpose})),optimized:row.optimized||''}))};
    const body=new FormData();body.append('metadata',JSON.stringify(metadata));for(const image of data.images){if(!image.file)throw new Error('原始图片不可用，请重新导入素材');body.append('images',image.file,image.name);}
    if(data.document)body.append('document',data.document,data.document.name);
    this.controller=new AbortController();
    let batch;
    try{batch=await uploadJson(base+'/api/batch-tasks',{body,signal:this.controller.signal,onProgress:progress=>this.status('上传批次素材：'+uploadText(progress))});}
    catch(error){
      // 传输返回前服务可能已接收；按持久提交标识确认，绝不换 ID 重发。
      try{batch=await this.request(base,'/api/batch-tasks/by-request/'+requestId);}catch{}
      if(!batch)throw error;
    }
    check();localStorage.removeItem(this.pending(base));return this.open(batch.id,base);
  }
  async control(action){
    const receipt=this.receipt;if(!receipt)throw new Error('尚未提交批次');
    const batch=await this.request(receipt.base,`/api/batch-tasks/${receipt.id}/${action}`,{method:'POST',body:'{}'});
    this.deliver(batch,receipt.base);this.watch();return batch;
  }
  watch(){
    clearTimeout(this.timer);const receipt=this.receipt,token=this.epoch;if(!receipt)return;
    this.timer=setTimeout(async()=>{try{const batch=await this.request(receipt.base,'/api/batch-tasks/'+receipt.id);if(token!==this.epoch)return;this.deliver(batch,receipt.base);if(ACTIVE.has(batch.status))this.watch();}catch(error){if(token===this.epoch){this.status('读取批次进度失败：'+error.message,true);this.watch();}}},1600);
  }
  deliver(batch,base){
    const key='minimax.batch-mirror.v1.'+base+'.'+batch.id;let saved;try{saved=JSON.parse(localStorage.getItem(key)||'null');}catch{saved=null;}
    if(saved?.updated===batch.updated_at)batch.local_directory=saved.path;
    this.changed(batch,base);
    if(window.MinimaxBrowser||!this.receipt?.node||!['completed','partial_failed','stopped'].includes(batch.status)||!batch.completed||batch.local_directory||this.mirroring.has(batch.id))return;
    this.mirroring.add(batch.id);this.status('批次已生成，正在自动保存到本机批量任务目录…');
    this.invoke('sync_batch_archive',{baseUrl:base,batchId:batch.id}).then(result=>{
      localStorage.setItem(key,JSON.stringify({updated:batch.updated_at,path:result.path}));
      if(this.receipt?.id===batch.id)this.changed({...batch,local_directory:result.path},base);
    }).catch(error=>this.status('本机保存失败，云端文件已保留：'+(error.message||error),true)).finally(()=>this.mirroring.delete(batch.id));
  }
  detach(){this.epoch++;clearTimeout(this.timer);if(this.receipt)localStorage.removeItem(this.storage(this.receipt.base));this.receipt=null;this.assetIds=null;this.revision=0;this.savedBatch=null;}
  url(path){if(!this.receipt)return '';return this.receipt.base+'/api/batch-tasks/'+this.receipt.id+path;}
  file(path){return this.url('/file?path='+encodeURIComponent(path));}
  async download(){
    if(!this.receipt)throw new Error('请先提交或选择已保存的批次');this.status('正在打包批次文件…');
    const response=await fetch(this.url('/archive.zip'));if(!response.ok)throw new Error('批次打包失败，请稍后重试');
    if(window.MinimaxLite){await window.MinimaxLite.saveBlob(await response.blob(),(this.folder||'批量任务')+'.zip');this.status('批次文件已保存到本机。');return;}
    const url=URL.createObjectURL(await response.blob()),link=document.createElement('a');link.href=url;link.download=(this.folder||'批量任务')+'.zip';link.click();setTimeout(()=>URL.revokeObjectURL(url),60000);this.status('批次文件已打包，正在保存。');
  }
}
