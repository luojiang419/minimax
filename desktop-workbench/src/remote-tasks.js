import {cloudErrorText} from './cloud-error-zh.js';
import {abnormalTask} from './task-cleanup.js';
const TASK_KEY='minimax-remote-node-tasks-v1', SOURCE_KEY='minimax-remote-node-sources-v1';
const read=key=>{try{const rows=JSON.parse(localStorage.getItem(key)||'[]');return Array.isArray(rows)?rows:[];}catch{return [];}};
const seconds=value=>typeof value==='number'?value:Date.parse(value||'')/1000||Date.now()/1000;
export function nodeSource(base) {
  const url=new URL(base);
  if (!['http:','https:'].includes(url.protocol) || url.username || url.password || url.pathname!=='/' || url.search || url.hash) throw new Error('算力节点地址无效');
  return url.origin;
}

// 下载与状态轮询解耦；限并发、去重、失败退避，退出后依靠未完成记录恢复。
export class ResultSaveQueue {
  active=0; waiting=[]; keys=new Set(); retry=new Map();
  constructor(limit=2){this.limit=limit;}
  add(key, run) {
    if(this.keys.has(key) || (this.retry.get(key)||0)>Date.now())return;
    this.keys.add(key);this.waiting.push({key,run});this.pump();
  }
  pump(){
    while(this.active<this.limit && this.waiting.length){
      const {key,run}=this.waiting.shift();this.active++;
      Promise.resolve().then(run).then(()=>this.retry.delete(key),()=>this.retry.set(key,Date.now()+30000))
        .finally(()=>{this.keys.delete(key);this.active--;this.pump();});
    }
  }
}

export function hideLanExecutions(rows) {
  const executionIds = new Set(rows.filter(row => row.lan && row.kind !== 'clone')
    .flatMap(row => [row.id, row.execution_task_id]).filter(Boolean));
  return rows.filter(row => row.lan || row.cloud || row.pendingSubmission || (row.kind && row.kind !== 'video') || !executionIds.has(row.id));
}

export function hideArchivedVideoFiles(rows, historyBase='') {
  const files = new Map(), workIds = new Map();
  function add(index, base, key) {
    if (!index.has(base)) index.set(base, new Set());
    index.get(base).add(key);
  }
  for (const row of rows) {
    if (row.cloud) continue;
    if (row.remoteNode && row.kind === 'video' && row.localPath && row.filename && !row.archivedDeleted) {
      add(files, '', row.filename);
    }
    if (row.id.startsWith('file:')) continue;
    // 文件索引与节点任务可分别先到。按输出所属节点匹配，避免将原片再次归档成任务。
    if ((!row.kind || row.kind === 'video') && row.output?.startsWith('/outputs/')) {
      try { add(files, row.sourceBase || historyBase, decodeURIComponent(row.output.slice(9))); } catch {}
    }
    if (!row.lan || row.kind && row.kind !== 'video') continue;
    const base = row.sourceBase || historyBase;
    for (const work of row.works || []) {
      if (work.filename) add(files, base, work.filename);
      if (work.source_filename) {
        add(files, work.source_node || base, work.source_filename);
        try { add(files, work.source_node || base, decodeURIComponent(work.source_filename)); } catch {}
      }
    }
    // 旧版客户端缓存只保留归档 URL。按完整作品 ID 识别服务器生成的文件名。
    const archived = /^\/api\/lan\/works\/([a-f0-9]{32})\/file$/.exec(row.output);
    if (archived) add(workIds, base, archived[1]);
  }
  return rows.filter(row => {
    if (row.cloud || !row.id.startsWith('file:')) return true;
    const name = row.id.slice(5), base = row.sourceBase || historyBase;
    if (/^lan-upscale-input-[a-f0-9]{64}(?:\.mp4|-.+\.mp4)$/i.test(name) || files.get(base)?.has(name)) return false;
    const archive = /^(?:H3-\d{8}-\d{6}|lan)-([a-f0-9]{32})\.mp4$/i.exec(name);
    return !archive || !workIds.get(base)?.has(archive[1].toLowerCase());
  });
}

function mergeUpscale(previous, incoming, base) {
  if (!incoming) return previous?.localPath ? previous : incoming;
  const output = incoming.output?.startsWith(base + '/') ? incoming.output.slice(base.length) : incoming.output;
  const merged = {...previous, ...incoming, ...(output ? {output} : {})};
  if (output && previous?.output && output !== previous.output) {
    delete merged.localPath;
    delete merged.downloadPath;
    delete merged.localOutput;
    delete merged.filename;
    if (incoming.filename) merged.filename = incoming.filename;
  }
  return merged;
}

export class RemoteTaskArchive {
  tasks=new Map();sources=new Map();busy=false;
  constructor(invoke, fetchJson, changed=()=>{}, queue=new ResultSaveQueue()) {
    Object.assign(this,{invoke,fetchJson,changed,queue});this.restore({remoteTasks:read(TASK_KEY),nodeSources:read(SOURCE_KEY)});
  }
  restore(saved){
    for(const row of saved.remoteTasks||[])if(row?.archiveKey){
      const previous=this.tasks.get(row.archiveKey);
      const restored={...previous,...row,historyHidden:Boolean(previous?.historyHidden||row.historyHidden),localPath:row.localPath??previous?.localPath};
      if(restored.archivedDeleted)Object.assign(restored,{localPath:'',filename:'',output_available:false});
      this.tasks.set(row.archiveKey,restored);
    }
    for(const source of saved.nodeSources||[])if(source?.id)this.sources.set(source.id,source);
    this.cache();
  }
  cache(){try{localStorage.setItem(TASK_KEY,JSON.stringify(this.rows(true)));localStorage.setItem(SOURCE_KEY,JSON.stringify([...this.sources.values()]));}catch{/* 原生磁盘记录仍为主存储；浏览器配额不足不阻断任务和下载。 */}}
  async watch(base){
    base=nodeSource(base);if(this.sources.has(base))return;
    const source={id:base,since:Date.now()/1000};
    this.sources.set(base,source);this.cache();
    await this.invoke('upsert_workbench_task',{kind:'node-sources',task:source});
  }
  removeLocal(key){const row=this.tasks.get(key);if(row)this.tasks.set(key,{...row,archivedDeleted:true,localPath:'',filename:'',output_available:false,archiveError:''});this.cache();this.changed();}
  rows(includeHidden=false){return [...this.tasks.values()].filter(row=>includeHidden||!row.historyHidden).sort((a,b)=>(b.created_at||0)-(a.created_at||0));}
  async hideRecord(key) {
    const row=this.tasks.get(key);
    if(!row)return;
    const hidden={...row,historyHidden:true};
    await this.invoke('upsert_workbench_task',{kind:'remote-tasks',task:hidden});
    this.tasks.set(key,hidden);this.cache();this.changed();
  }
  async clearAbnormal(base, deletedIds=[]) {
    const removed=[];
    for(const row of this.rows()) {
      if(!abnormalTask(row) && !(row.sourceBase===base && row.kind==='video' && deletedIds.includes(row.id) && !row.localPath))continue;
      const next={...row,historyHidden:true};
      await this.invoke('upsert_workbench_task',{kind:'remote-tasks',task:next});
      this.tasks.set(row.archiveKey,next);removed.push(row.archiveKey);
    }
    this.cache();this.changed();return removed;
  }
  async remember(base, kind, raw) {
    if(!raw?.id)return;
    base=nodeSource(base);
    if(raw.cluster){const existing=[...this.tasks.values()].find(row=>row.id===raw.id&&row.kind===kind&&(row.cluster||row.requestId===raw.id));if(existing)base=existing.sourceBase;}
    const archiveKey=`${base}|${kind}|${raw.id}`;
    const previous=this.tasks.get(archiveKey)||{};
    const status=({completed:'done',succeeded:'done',failed:'failed',blocked:'failed',cancelled:'canceled'})[raw.status]||raw.status||previous.status||'queued';
    const terminal=['done','failed','error','canceled'];
    // 任务ID不可变；并行历史读取的旧快照不能把终态退回排队/生成中。
    if(terminal.includes(previous.status) && ['queued','running','pending','preparing'].includes(status))return previous;
    const remoteTime=raw.updated_at == null ? null : typeof raw.updated_at==='number' ? raw.updated_at : Date.parse(raw.updated_at)/1000;
    if(Number.isFinite(remoteTime)&&Number.isFinite(previous.remote_updated_at)&&remoteTime<previous.remote_updated_at
      && (terminal.includes(previous.status)||!terminal.includes(status)))return previous;
    let output=raw.output||raw.result?.original_video||raw.result?.video||previous.output||'';
    if(kind==='image')output=raw.lan?(raw.output||raw.url):`/api/image-studio/images/${raw.id}/file`;
    if(output.startsWith(base+'/'))output=output.slice(base.length);
    if(output && !/^\/outputs\/[^/]+$|^\/api\/image-studio\/images\/[a-f0-9]{32}\/file$|^\/api\/lan\/works\/[a-f0-9-]+\/file$/.test(output))output='';
    const mediaMissing=Boolean(previous.mediaMissing&&previous.output===output&&!previous.localPath);
    const row={...previous,id:raw.id,archiveKey,sourceBase:base,remoteNode:true,kind,mediaMissing,
      status:kind==='image'?'done':status,media_type:kind==='image'?'image':'video',
      lan:raw.lan??previous.lan,device_name:raw.device_name||previous.device_name,user_name:raw.user_name||previous.user_name,
      execution_task_id:raw.execution_task_id||previous.execution_task_id,
      mode:raw.mode||previous.mode|| (kind==='clone'?'克隆创作':'references'),
      cluster:raw.cluster??previous.cluster,origin_node:raw.origin_node||previous.origin_node,
      works:raw.works?.map(({filename,source_filename,source_node})=>({filename,source_filename,source_node})) ?? previous.works,
      source_name:raw.source_name||previous.source_name,source_code:raw.source_code||previous.source_code,
      source_node:raw.source_node||previous.source_node,source_filename:raw.source_filename||previous.source_filename,
      prompt:raw.prompt||raw.request?.prompt||previous.prompt||'',userBrief:raw.userBrief||raw.user_brief||previous.userBrief,
      resolution:raw.resolution||raw.request?.resolution||previous.resolution,
      duration:raw.duration||raw.request?.output_duration||previous.duration,
      steps:raw.steps??raw.request?.steps??previous.steps,seed:raw.seed??raw.request?.seed??previous.seed,
      acceleration_mode:raw.acceleration_mode??previous.acceleration_mode,
      requestId:raw.requestId||previous.requestId,
      phase:Object.hasOwn(raw,'phase')?raw.phase:previous.phase,message:raw.message??previous.message,
      progress:raw.progress??raw.percent??previous.progress,
      sampling_timing:Object.hasOwn(raw,'sampling_timing')?raw.sampling_timing:previous.sampling_timing,
      model_preparation:Object.hasOwn(raw,'model_preparation')?raw.model_preparation:previous.model_preparation,
      started_at:raw.started_at??previous.started_at,completed_at:raw.completed_at??previous.completed_at,
      elapsed_seconds:raw.elapsed_seconds??previous.elapsed_seconds,
      run_seconds:raw.run_seconds??previous.run_seconds,running_at:raw.running_at??previous.running_at,
      jobs_ahead:raw.jobs_ahead??previous.jobs_ahead,
      remote_updated_at:Number.isFinite(remoteTime)?remoteTime:previous.remote_updated_at,
      created_at:seconds(raw.created_at||previous.created_at),output,
      upscale:Object.hasOwn(raw,'upscale') ? mergeUpscale(previous.upscale,raw.upscale,base)
        : raw.result?.upscaled_video ? mergeUpscale(previous.upscale,{status:'done',output:raw.result.upscaled_video},base) : previous.upscale,
      externalUrl:output?base+output:'', output_available:!!previous.localPath||!!output&&!previous.archivedDeleted&&!mediaMissing&&raw.output_available!==false,
      error_raw:raw.error||previous.error_raw, error:raw.error?cloudErrorText(raw.error):previous.error,
      updated_at:Date.now()/1000};
    if(JSON.stringify({...previous,updated_at:0})===JSON.stringify({...row,updated_at:0})){this.schedule(previous);return previous;}
    this.tasks.set(archiveKey,row);this.cache();
    // 先让已返回的真实状态更新画面；落盘/下载不能挡住成片展示。
    this.changed();
    await this.invoke('upsert_workbench_task',{kind:'remote-tasks',task:row});
    this.schedule(row);return row;
  }
  schedule(row){
    if(row.sourceBase===this.getLocalBase?.() || this.coordinatedIds?.has(row.id) || this.configuredHistory&&!this.configuredHistory.has(row.sourceBase))return;
    const variant = row.upscale;
    const needsVariant = variant?.status==='done' && variant.output &&
      (!variant.localPath || variant.localOutput && variant.localOutput!==variant.output);
    if(row.remoteCleaned && !row.localPath || row.historyHidden||row.status!=='done'||!row.output||row.archivedDeleted||
        row.localPath&&row.downloadPath&&!row.remoteCleanupPending&&!needsVariant)return;
    this.queue.add(row.archiveKey,async()=>{
      try {
        const transferBase=this.getTransferBase?.(row.sourceBase) || row.sourceBase;
        let retainRemote=Boolean(this.getRetainRemote?.()) || transferBase!==row.sourceBase;
        if(transferBase===row.sourceBase){
          try{
            const info=await this.fetchJson(row.sourceBase,'/api/lan/info');
            if(info.device_id && info.device_id===this.getSelfDeviceId?.())return;
            retainRemote ||= info.server_enabled===true;
          }catch{/* 旧计算节点继续使用原同步协议。 */}
        }
        const result=await this.invoke('archive_node_work',{task:{...(this.tasks.get(row.archiveKey)||row),retainRemote},
          ...(transferBase!==row.sourceBase ? {transferBase} : {})});
        const current=this.tasks.get(row.archiveKey);
        const saved={...current,localPath:result.localPath||current?.localPath,filename:result.filename||current?.filename,
          downloadPath:result.downloadPath||result.localPath||current?.downloadPath||current?.localPath,
          offline:result.offline??current?.offline,archiveError:'',mediaMissing:false,output_available:!!(result.localPath||current?.localPath||current?.output),
          remoteCleaned:result.remoteCleaned,remoteCleanupPending:result.remoteCleanupPending,remoteCleanupError:result.remoteCleanupError,
          upscale:result.upscale?.output===current?.upscale?.output ? result.upscale||current?.upscale : current?.upscale,
          historyHidden:Boolean(current?.historyHidden||result.historyHidden)};
        this.tasks.set(row.archiveKey,saved);this.cache();this.changed();
        if(saved.remoteCleanupPending)throw Object.assign(new Error(saved.remoteCleanupError||'等待云端清理确认'),{cleanupPending:true});
      }catch(error){
        if(!error.cleanupPending){
          const current=this.tasks.get(row.archiveKey);
          const missing=String(error)==='节点成片已不存在' && !current.localPath && current.output===row.output;
          const next={...current,archiveError:missing?'节点成片已不存在':cloudErrorText(error),
            ...(missing?{mediaMissing:true,output_available:false}:{})};
          this.tasks.set(row.archiveKey,next);this.cache();this.changed();
          if(missing&&!current.mediaMissing)await this.invoke('upsert_workbench_task',{kind:'remote-tasks',task:next});
        }
        throw error;
      }
    });
  }
  async sync({selfDeviceId='',localBase='',coordinatedVideo=false,coordinatedIds=new Set(),configuredHistory=null,connectedServer=''}={}){
    if(this.busy)return;this.busy=true;this.coordinatedIds=coordinatedIds;this.configuredHistory=configuredHistory;
    try {
      await Promise.all([...this.sources.values()].map(async source=>{
        const base=source.id;
        if(base===localBase || configuredHistory&&!configuredHistory.has(base))return;
        const nodeLabel=configuredHistory?.get(base);
        if(selfDeviceId && base!==connectedServer){
          try{const identity=await this.fetchJson(base,'/api/lan/info');if(identity.device_id===selfDeviceId)return;}
          catch{/* 旧计算API尚未提供LAN身份时，继续按既有来源同步。 */}
        }
        let activeVideoIds;
        const seenVideos=new Set();
        const endpoints=[['video','/api/job-history?limit=100&order=desc','items'],['video','/api/jobs','items'],['clone','/api/clone/tasks','items'],['image','/api/image-studio/images','images'],['image-job','/api/image-studio/jobs','jobs']];
        await Promise.all(endpoints.filter(([kind])=>!coordinatedVideo || kind!=='video').map(async([kind,path,key])=>{
          try {
            const result=await this.fetchJson(base,path);
            if(path==='/api/jobs'&&Array.isArray(result.items))activeVideoIds=new Set(result.items.map(row=>row.id));
            const received = result[key] || [];
            const batch = new Set(received);
            const items = kind === 'video' ? hideLanExecutions(hideArchivedVideoFiles([...this.rows(), ...received], base))
              .filter(row => batch.has(row)) : received;
            for(const raw of items){
              if(coordinatedIds.has(raw.id) || kind==='clone'&&raw.kind!=='generate')continue;
              if(kind==='video')seenVideos.add(raw.id);
              const existing=this.tasks.has(`${base}|${kind}|${raw.id}`);
              // 旧节点也可恢复；只自动归档本机连接期间产生的记录，避免复制整台节点旧作品。
              if(!nodeLabel&&!existing&&seconds(raw.created_at)<source.since-5 && ['done','completed','succeeded','failed','error','canceled','cancelled'].includes(raw.status|| (kind==='image'?'done':'')))continue;
              await this.remember(base,kind,nodeLabel?{...raw,source_name:raw.source_name||nodeLabel}:raw);
              if(kind==='image-job')for(const image of raw.images||[])await this.remember(base,'image',image);
            }
          }catch{/* 节点离线时保留本机任务和已经保存的作品。 */}
        }));
        // 旧任务超出历史页后，继续查询仍在生成或等待服务器超分的任务。
        for(const row of this.rows().filter(row=>row.sourceBase===base&&!coordinatedIds.has(row.id)&&
          (!['done','failed','error','canceled'].includes(row.status)||row.status==='done'&&!seenVideos.has(row.id)&&
            (['queued','running'].includes(row.upscale?.status) || base===connectedServer&&!row.upscale?.localPath)))){
          try{
            const raw=await this.fetchJson(base,`/api/${row.kind==='clone'?'clone/tasks':row.kind==='image-job'?'image-studio/jobs':'jobs'}/${encodeURIComponent(row.id)}`);
            await this.remember(base,row.kind,raw);
          }catch(error){
            const current=this.tasks.get(row.archiveKey);
            if(error.status===404 && row.kind==='video' && activeVideoIds && !activeVideoIds.has(row.id)
              && current===row && row.status!=='unavailable'){
              await this.remember(base,row.kind,{id:row.id,status:row.localPath?'done':'unavailable',phase:null,
                message:row.localPath?'已保存本机':'节点已无此任务记录，暂无法确认生成结果',sampling_timing:null,model_preparation:null});
            }
          }
        }
      }));
      hideLanExecutions(hideArchivedVideoFiles(this.rows())).forEach(row=>this.schedule(row));this.changed();
    }finally{this.busy=false;for(const row of this.rows())if(row.remoteCleanupPending)this.schedule(row);}
  }
}
