import {SubmissionQueue} from './submission-queue.js';
import {uploadJson} from './media-upload.js';
import {requestGenerationService} from './generation-service.js';
import {INTERVAL_EXECUTION_SCHEMA} from './interval-plan.js';

export class IntervalBatchClient {
  constructor(scope,changed,endpoint=()=>null) {
    this.changed=changed;this.scope=scope;this.endpoint=endpoint;
    try{this.receipt=JSON.parse(localStorage.getItem(`minimax.interval-receipt.${scope}`)||'null');}catch{}
    this.queue=new SubmissionQueue(`interval-batches-${scope}`,(data,context)=>this.submit(data,context),()=>this.changed(this),async(_item,receipt)=>{
      this.receipt=receipt;
      try{localStorage.setItem(`minimax.interval-receipt.${scope}`,JSON.stringify(receipt));}catch{this.storageWarning='结果记录无法保存到此浏览器，请保留服务端批次编号。';}
      await this.poll();
    });
    this.queue.ready.then(async()=>{if(this.receipt)await this.queue.reconcile([this.receipt]);await this.queue.start();}).catch(error=>{this.error=error.message;this.changed(this);});
    this.timer=setInterval(()=>{if(this.receipt&&(!this.batch||!['done','error','canceled'].includes(this.batch.status)))this.poll().catch(error=>{this.error=error.message;this.changed(this);});},1000);
    if(this.receipt)this.poll().catch(()=>{});
  }
  async enqueue(data) {
    if(data.engine!=='local')throw new Error('分段批次请使用本地或算力节点 H3；云端直连暂不支持自动回拼。');
    if(data.segments.some(segment=>(segment.reference_bindings||[]).some(binding=>binding.kind==='Audio'||binding.kind==='Video'&&binding.tag!=='<Video 1>')))
      throw new Error('本次分段生成使用一个主源视频和图片，请移除额外视频或音频引用。');
    if(!data.sourceFile&&!data.sourceId&&!data.sourceUrl)throw new Error('请先添加主源视频');
    this.error='';
    try{localStorage.setItem(`minimax.interval-queue.${this.scope}`,'1');}catch{}
    await this.queue.add(data,{kind:'interval-batch',prompt:'长视频分段准备',duration:data.duration});
    this.changed(this);
  }
  async upload(file,kind,base,context) {
    const body=new FormData();body.append('file',file);body.append('kind',kind);
    await context.stage('uploading',`上传${kind==='video'?'原片':'参考图'}：${file.name}`);
    const result=await uploadJson(base+'/api/clone/assets',{body,signal:context.signal,onProgress:context.progress});
    context.check();if(!result.id)throw new Error('素材上传未返回编号');return result.id;
  }
  async submit(data,context) {
    const service=data.prepareOnly?{allowed:true,apiBase:data.apiBase}:await requestGenerationService(data.apiBase,data.serviceCheck);
    if(!service.allowed)throw new Error('生成服务尚未就绪');
    const base=service.apiBase;context.check();
    data.actualApiBase=base;
    const capabilityResponse=await fetch(base+'/api/clone/interval-batches/capabilities',{cache:'no-store',signal:context.signal});
    if(!capabilityResponse.ok)throw new Error('当前服务尚未支持单请求多区间编辑，请更新工作台服务或算力节点后重试。');
    const capabilities=await capabilityResponse.json();context.check();
    if(capabilities.execution_schema!==INTERVAL_EXECUTION_SCHEMA)
      throw new Error('当前服务尚未支持单请求多区间编辑，请更新工作台服务或算力节点后重试。');
    if(!data.uploadedSourceId){
      if(data.sourceId)data.uploadedSourceId=data.sourceId;
      else{
        let file=data.sourceFile;
        if(!file){const response=await fetch(data.sourceUrl,{signal:context.signal});if(!response.ok)throw new Error('源视频不可读取');file=new File([await response.blob()],data.sourceName||'source.mp4',{type:'video/mp4'});}
        data.uploadedSourceId=await this.upload(file,'video',base,context);
      }
      await context.stage('prepared','源片已保存，准备参考素材');
    }
    data.uploadedImages ||= {};
    const images=[];
    for(const item of data.materials){
      if(!data.uploadedImages[item.key]){
        let assetId=item.assetId,file=item.file;
        if(!assetId){if(!file){const response=await fetch(item.url,{signal:context.signal});if(!response.ok)throw new Error('参考图片不可读取');file=new File([await response.blob()],item.name||'reference.png',{type:'image/png'});}assetId=await this.upload(file,'image',base,context);}
        data.uploadedImages[item.key]=assetId;await context.stage('prepared','参考素材已保存');
      }
      images.push({key:item.key,asset_id:data.uploadedImages[item.key]});
    }
    await context.submitting();
    const response=await fetch(base+'/api/clone/interval-batches',{method:'POST',headers:{'Content-Type':'application/json'},signal:context.signal,
      body:JSON.stringify({request_id:context.requestId,execution_schema:INTERVAL_EXECUTION_SCHEMA,source_id:data.uploadedSourceId,image_assets:images,
        segments:data.segments,settings:data.settings,output:data.output,prepare_only:data.prepareOnly===true})});
    const batch=await response.json();
    if(!response.ok)throw new Error(batch.detail||'分段批次提交失败');
    return {id:batch.id,base,requestId:context.requestId,created_at:Date.now()/1000};
  }
  async poll() {
    if(!this.receipt||this.polling)return;
    this.polling=true;
    try{
      const response=await fetch(`${this.receipt.base}/api/clone/interval-batches/${encodeURIComponent(this.receipt.id)}`,{cache:'no-store'});
      const batch=await response.json();if(!response.ok)throw new Error(batch.detail||'批次状态读取失败');
      this.batch=batch;this.error='';this.changed(this);
    }finally{this.polling=false;}
  }
  async recoverSubmission(requestId) {
    await this.queue.ready;
    const item=this.queue.items.find(row=>row.id===requestId);
    if(!item||item.phase!=='submitting')return;
    const endpoint=this.endpoint();
    const base=item.data.endpointMode==='local'&&endpoint?.endpointMode==='local'?endpoint.apiBase:item.data.actualApiBase||item.data.apiBase;
    const response=await fetch(`${base}/api/clone/interval-batches/request/${encodeURIComponent(requestId)}`,{cache:'no-store'});
    const batch=await response.json();
    if(response.status===404){
      item.phase='prepared';item.message='服务端尚未创建批次，可重试准备或移除此准备记录';item.error=item.message;
      await this.queue.write(item);this.changed(this);return;
    }
    if(!response.ok)throw new Error(batch.detail||'提交结果查询失败');
    const receipt={id:batch.id,base,requestId,created_at:Date.now()/1000};
    await this.queue.reconcile([receipt]);this.changed(this);
  }
  async action(action) {
    const url=`${this.receipt.base}/api/clone/interval-batches/${encodeURIComponent(this.receipt.id)}`+(action==='retry'?'/retry':'');
    const response=await fetch(url,{method:action==='retry'?'POST':'DELETE'});const result=await response.json();
    if(!response.ok)throw new Error(result.detail||'批次操作失败');this.batch=result;this.changed(this);
  }
}
