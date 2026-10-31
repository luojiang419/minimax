import {BatchAssistant} from './batch-assistant.js';
import {readBatchDocument,BATCH_DOCUMENT_ACCEPT} from './batch-documents.js';
import {BatchExecution} from './batch-execution.js';
const escape=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function batchNameError(value){
  const name=value.trim();if(!name)return '请先填写批次名称';
  if(name.length>70||/[\\/:*?"<>|\x00-\x1f]/.test(name)||/[. ]$/.test(name)||/^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(name))return '批次名称不能包含路径字符、保留名称或末尾句点';return '';
}
export class BatchTasksPanel {
  constructor(editor,container){
    Object.assign(this,{editor,container,images:[],rows:[],active:false,running:false,epoch:0,text:'',detailTab:'original',assistant:new BatchAssistant()});
    const link=document.createElement('link');link.rel='stylesheet';link.href=new URL('./batch-tasks.css',import.meta.url).href;document.head.append(link);
    this.button=document.createElement('button');this.button.type='button';this.button.dataset.ieMode='batch';this.button.textContent='批量任务';this.button.setAttribute('aria-pressed','false');editor.toolbar.querySelector('.ie-mode').append(this.button);
    this.host=document.createElement('section');this.host.className='batch-task-demo';this.host.hidden=true;this.host.setAttribute('aria-label','批量任务');container.append(this.host);
    this.host.innerHTML=`<header class="bt-head"><div><strong>批量任务</strong><select class="bt-history" data-bt-history aria-label="生成批次"><option value="">新建批次</option></select><span class="bt-muted" data-bt-location></span></div><div class="bt-actions"><button type="button" data-bt-new>新建批次</button><button type="button" data-bt-archive>查看归档</button><button type="button" data-bt-pause disabled>暂停队列</button><button type="button" data-bt-stop disabled>停止</button><button type="button" data-bt-run disabled>AI匹配并优化</button><button type="button" class="bt-primary" data-bt-generate disabled>开始生成</button></div></header>
      <div class="bt-body"><aside class="bt-import"><label>批次名称<input data-bt-name maxlength="70" placeholder="例如：秋日产品短片"></label>
      <div class="bt-import-title"><strong>图片素材</strong><span class="bt-muted" data-bt-count>0 张</span><button type="button" data-bt-add-images>上传图片</button><input type="file" accept="image/*" multiple data-bt-images hidden></div>
      <div class="bt-image-list" data-bt-drop tabindex="0" role="button" aria-label="拖入或选择批次图片"><span class="bt-empty">拖入图片或点击上传<br>支持一条需求使用多张参考图</span></div>
      <div class="bt-import-title"><strong>需求文档</strong><button type="button" data-bt-add-text>上传文档</button><button type="button" data-bt-edit-text>粘贴 / 编辑</button><input type="file" accept="${BATCH_DOCUMENT_ACCEPT}" data-bt-text-file hidden></div>
      <div class="bt-text-summary" data-bt-text-summary>Word、PDF、Excel、TXT、Markdown 等</div>
      <div class="bt-validation" data-bt-validation role="status" aria-live="polite">导入后由 AI 理解分组和每张图的用途。</div></aside>
      <section class="bt-queue"><div class="bt-queue-title"><strong>需求与参考图</strong><div><span class="bt-muted" data-bt-progress>0 / 0</span><button type="button" data-bt-match disabled>仅 AI 匹配</button></div></div>
      <div class="bt-table-scroll"><table><thead><tr><th>需求</th><th>参考图</th><th>原始需求</th><th>状态</th></tr></thead><tbody data-bt-rows></tbody></table><div class="bt-empty" data-bt-empty>由 AI 识别文档需求与图片分组<br><span class="bt-muted">如 1-1、1-2、1-3 可同属需求 1，以文档说明为准</span></div></div>
      <div class="bt-detail"><div class="bt-detail-tabs" role="tablist" aria-label="提示词详情"><button type="button" role="tab" aria-selected="true" aria-controls="bt-prompt-detail" id="bt-original-tab" data-bt-tab="original">原始需求</button><button type="button" role="tab" aria-selected="false" aria-controls="bt-prompt-detail" id="bt-optimized-tab" data-bt-tab="optimized">优化提示词</button><span class="bt-muted" data-bt-selected>未选择需求</span></div><div class="bt-bindings" data-bt-bindings aria-label="参考图用途与实际引用"></div><div class="bt-prompt-detail" id="bt-prompt-detail" role="tabpanel" aria-labelledby="bt-original-tab" data-bt-detail>匹配后可查看每张图片的用途和实际引用。</div></div></section></div>
      <div class="bt-parameters" aria-label="批次统一生成参数"><span class="bt-muted">统一参数</span><label>图片用途<select data-bt-kind><option value="reference">多参考素材</option><option value="first-frame">首帧（单图）</option></select></label><label>画幅<select data-bt-aspect></select></label><label>分辨率<select data-bt-resolution></select></label><label>时长 / 秒<input type="number" min="1" max="15" step="0.5" value="5" data-bt-duration></label><label>Steps<input type="number" min="4" step="1" value="20" data-bt-steps></label></div>
      <footer class="bt-footer" hidden><div class="bt-status" data-bt-status aria-live="polite"></div></footer>`;
    this.dialog=document.createElement('dialog');this.dialog.className='bt-dialog';this.dialog.setAttribute('aria-label','批量任务详情');document.querySelector('#minimax-plan').append(this.dialog);
    this.$('[data-bt-name]').oninput=()=>this.controls();
    this.$('[data-bt-images]').onchange=event=>this.importImages([...event.target.files]);
    this.$('[data-bt-text-file]').onchange=event=>{if(event.target.files[0])this.importText(event.target.files[0]);};
    this.$('[data-bt-aspect]').onchange=()=>{this.resolutions();this.invalidateOptimizations();};
    this.host.querySelectorAll('.bt-parameters input,.bt-parameters select:not([data-bt-aspect])').forEach(input=>input.onchange=()=>this.invalidateOptimizations());
    const drop=this.$('[data-bt-drop]');drop.ondragover=event=>{event.preventDefault();drop.classList.add('bt-dragging');};drop.ondragleave=()=>drop.classList.remove('bt-dragging');
    drop.ondrop=event=>{event.preventDefault();drop.classList.remove('bt-dragging');if(!this.running&&!this.reading)this.importImages([...event.dataTransfer.files]);};
    drop.onkeydown=event=>{if(['Enter',' '].includes(event.key)&&!this.running&&!this.reading){event.preventDefault();this.$('[data-bt-images]').click();}};
    this.execution=new BatchExecution(editor,(batch,base)=>this.applyServer(batch,base),(text,error)=>this.message(text,error),items=>this.history(items));
    this.$('[data-bt-history]').onchange=event=>{if(event.target.value)this.execution.open(event.target.value).catch(error=>this.message(error.message,true));else this.newBatch();};
    this.host.addEventListener('click',event=>this.click(event));this.refreshParameters();this.rebuild();
  }
  $(selector){return this.host.querySelector(selector);}
  refreshParameters(){
    const source=this.container.querySelector('.resolution-select');this.availableResolutions=[...source.options].map(item=>({value:item.value,label:item.textContent,aspect:item.value.match(/\d+:\d+/)?.[0]||'16:9'}));
    this.$('[data-bt-aspect]').innerHTML=[...new Set(this.availableResolutions.map(item=>item.aspect))].map(value=>`<option>${escape(value)}</option>`).join('');
    this.$('[data-bt-aspect]').value=this.container.querySelector('.aspect-select')?.value||'16:9';this.resolutions(source.value);
    this.$('[data-bt-duration]').value=this.container.querySelector('.duration-input')?.value||5;this.$('[data-bt-steps]').value=this.container.querySelector('.steps-input')?.value||20;
  }
  resolutions(preferred){const select=this.$('[data-bt-resolution]'),before=preferred||select.value,items=this.availableResolutions.filter(item=>item.aspect===this.$('[data-bt-aspect]').value);select.innerHTML=items.map(item=>`<option value="${escape(item.value)}">${escape(item.label.replace(/ · \d+:\d+/,''))}</option>`).join('');select.value=items.some(item=>item.value===before)?before:items.find(item=>item.value.startsWith('0.6MP'))?.value||items[0]?.value||'';}
  show(){this.editor.setEnabled(false);this.active=true;this.host.hidden=false;this.container.classList.add('batch-task-active');this.editor.render();this.$('[data-bt-location]').textContent='';this.execution.connect(()=>!this.images.length&&!this.text&&!this.$('[data-bt-name]').value).catch(error=>this.message(error.status===404?'当前服务尚未更新批量任务，请更新或重新启动工作台服务。':error.message,true));}
  hide(){this.active=false;this.host.hidden=true;this.container.classList.remove('batch-task-active');this.dialog.close();}
  async importText(file){
    if(this.running||this.reading||this.serverView)return;this.reading=true;this.lock(true);this.message('正在读取需求文档…');
    try{const doc=await readBatchDocument(file,text=>this.message(text));this.text=doc.text;this.textName=doc.name;this.documentFile=file;this.rebuild();this.message('文档读取完成。');}
    catch(error){this.message(`读取文档失败：${error.message}`,true);}
    finally{this.reading=false;this.lock(false);this.$('[data-bt-text-file]').value='';this.controls();}
  }
  importImages(files){
    if(this.running||this.reading||this.serverView)return;const accepted=files.filter(file=>file.type.startsWith('image/')||/\.(png|jpe?g|webp|gif|bmp|avif)$/i.test(file.name));
    if(!accepted.length){this.message('请选择 PNG、JPG、WebP 等图片文件。',true);return;}
    accepted.forEach(file=>this.images.push({name:file.name,file,url:URL.createObjectURL(file),id:crypto.randomUUID()}));this.$('[data-bt-images]').value='';this.rebuild();
  }
  example(){
    if(this.running||this.reading)return;this.images.forEach(item=>URL.revokeObjectURL(item.url));this.images=[];
    for(const name of ['1-1.svg','1-2.svg','1-3.svg','2-1.svg']){
      const svg=`<svg xmlns="http://www.w3.org/2000/svg" width="240" height="160"><rect width="240" height="160" fill="#879b8b"/><rect x="88" y="30" width="64" height="90" rx="14" fill="#f0e9db"/><text x="14" y="23" font-family="sans-serif" font-size="15" fill="#fff">DEMO ${name}</text></svg>`;
      const file=new File([svg],name,{type:'image/svg+xml'});this.images.push({file,name,url:URL.createObjectURL(file),id:crypto.randomUUID()});
    }
    this.$('[data-bt-name]').value='多参考图产品短片';this.textName='示例需求';this.documentFile=null;
    this.text='需求1：固定机位展示产品。图1（1-1）作为产品外观参考，图2（1-2）作为背景参考，图3（1-3）作为灯光参考。一片落叶缓缓落在产品旁。\n\n需求2：使用2-1的产品外观，镜头缓慢推进，展现质感。';this.rebuild();
  }
  rebuild(){
    this.rows=[];this.planReady=false;this.epoch++;this.selected=null;
    this.$('[data-bt-count]').textContent=`${this.images.length} 张`;
    this.$('[data-bt-drop]').innerHTML=this.images.length?this.images.map(item=>`<div class="bt-image"><img src="${escape(item.url)}" alt="${escape(item.name)}"><span>${escape(item.name)}</span><button type="button" data-bt-remove="${item.id}" aria-label="移除 ${escape(item.name)}">×</button></div>`).join(''):'<span class="bt-empty">拖入图片或点击上传<br>支持一条需求使用多张参考图</span>';
    this.$('[data-bt-text-summary]').textContent=this.text?`${this.textName||'已粘贴文档'} · ${this.text.length} 字`:'Word、PDF、Excel、TXT、Markdown 等';
    this.$('[data-bt-validation]').textContent=this.images.length&&this.text?'素材已就绪，尚未进行 AI 匹配；修改素材后需重新匹配。':'导入图片与文档后由 AI 理解分组和用途。';this.$('[data-bt-validation]').classList.remove('bt-error');this.render();this.controls();
  }
  controls(){
    if(this.serverView){
      const state=this.serverBatch.status;
      this.$('[data-bt-run]').disabled=true;this.$('[data-bt-match]').disabled=true;
      this.$('[data-bt-generate]').disabled=this.submitting||['running','stopping','completed'].includes(state);
      this.$('[data-bt-generate]').textContent=state==='completed'?'生成完毕':state==='partial_failed'||state==='stopped'?'重试未完成':state==='paused'?'继续生成':'开始生成';
      this.$('[data-bt-pause]').disabled=!['running','paused'].includes(state);this.$('[data-bt-pause]').textContent=state==='paused'?'继续队列':'暂停队列';this.$('[data-bt-stop]').disabled=!['running','paused','ready'].includes(state);return;
    }
    const error=batchNameError(this.$('[data-bt-name]').value),disabled=this.running||this.reading||!!error||!this.images.length||!this.text.trim();
    this.$('[data-bt-run]').disabled=disabled;this.$('[data-bt-match]').disabled=disabled;
    this.$('[data-bt-generate]').disabled=disabled;this.$('[data-bt-generate]').textContent='开始生成';
  }
  invalidateOptimizations(){if(this.running)return;this.rows.forEach(row=>{row.optimized='';row.status='待优化';});this.render();this.message('统一参数已更新，提示词需重新优化。');}
  render(){
    this.$('[data-bt-rows]').innerHTML=this.rows.map(row=>`<tr data-bt-row="${escape(row.key)}" class="${row.key===this.selected?'bt-selected':''}"><td><button type="button" data-bt-select="${escape(row.key)}">${escape(row.label)}</button></td><td><button type="button" class="bt-reference-images" data-bt-select="${escape(row.key)}" aria-label="查看需求 ${escape(row.label)} 的 ${row.references.length} 张参考图">${row.references.slice(0,3).map(binding=>`<img src="${escape(binding.image.url)}" alt="${escape(binding.image.name)}">`).join('')}<span>${row.references.length} 张</span></button></td><td><button type="button" data-bt-select="${escape(row.key)}">${escape(row.prompt)}</button></td><td>${escape(row.status)}</td></tr>`).join('');
    this.$('[data-bt-empty]').hidden=!!this.rows.length;this.$('[data-bt-progress]').textContent=this.serverView?`${this.serverBatch.completed} / ${this.rows.length} 已生成`:`${this.rows.filter(row=>!!row.optimized).length} / ${this.rows.length} 已优化`;
    const row=this.rows.find(row=>row.key===this.selected);this.$('[data-bt-selected]').textContent=row?`需求 ${row.label} · ${row.references.length} 张参考图`:'未选择需求';
    this.$('[data-bt-bindings]').innerHTML=row?row.references.map(binding=>`<span><code>${escape(binding.tag)}</code> ${escape(binding.image.name)} · ${escape(binding.documentAlias)}：${escape(binding.purpose)}</span>`).join(''):'';
    this.$('[data-bt-detail]').textContent=row?((row.error?'错误：'+row.error+'\n\n':'')+(this.detailTab==='optimized'?(row.optimized||'尚未完成本条 AI 优化。'):row.prompt)):'匹配后可查看每张图片的用途和实际引用。';this.syncTabs();
  }
  message(text,error=false){const status=this.$('[data-bt-status]');status.textContent=text;status.classList.toggle('bt-error',error);status.closest('.bt-footer').hidden=!text;}
  lock(value){
    this.host.querySelectorAll('input,select:not([data-bt-history]),[data-bt-add-images],[data-bt-add-text],[data-bt-edit-text],[data-bt-remove],[data-bt-match],[data-bt-run],[data-bt-generate]').forEach(node=>node.disabled=value||this.serverView);
    this.$('[data-bt-history]').disabled=value;this.$('[data-bt-new]').disabled=value;
    this.$('[data-bt-pause]').disabled=!this.running;this.$('[data-bt-stop]').disabled=!this.running;this.$('[data-bt-drop]').setAttribute('aria-disabled',String(value));if(!value)this.controls();
  }
  settings(){return {name:this.$('[data-bt-name]').value.trim(),imageMode:this.$('[data-bt-kind]').value,resolution:this.$('[data-bt-resolution]').value,duration:Number(this.$('[data-bt-duration]').value),steps:Number(this.$('[data-bt-steps]').value)};}
  async waitPaused(check){if(this.paused){this.message('队列已暂停，当前 AI 请求的结果会保留。');await new Promise(resolve=>{this.resume=resolve;});}check();}
  async start(planOnly=false){
    if(this.running||this.reading)return;this.controls();if(this.$('[data-bt-run]').disabled)return;
    if(![...this.host.querySelectorAll('.bt-parameters input')].every(input=>input.reportValidity()))return;
    this.running=true;this.paused=false;const token=++this.epoch;this.lock(true);this.$('[data-bt-pause]').textContent='暂停队列';
    const check=()=>{if(!this.running||this.epoch!==token)throw new DOMException('批次准备已停止','AbortError');};
    try{
      if(planOnly||!this.planReady){
        this.planReady=false;this.rows=[];this.selected=null;this.render();
        this.message('AI 正在阅读文档，匹配图片分组与用途…');
        const rows=await this.assistant.plan(this.text,this.images,check);check();this.rows=rows;this.planReady=true;this.selected=rows[0].key;
        if(rows.some(row=>row.references.length>1))this.$('[data-bt-kind]').value='reference';
        this.$('[data-bt-validation]').textContent=`AI 已匹配 ${rows.length} 条需求，参考图片用途见下方详情。`;this.$('[data-bt-validation]').classList.remove('bt-error');this.render();
      }
      if(planOnly){this.message('AI 匹配完成。');return;}
      if(this.rows.some(row=>row.references.length>1))this.$('[data-bt-kind]').value='reference';
      this.snapshot=this.settings();
      for(const row of this.rows){
        await this.waitPaused(check);if(row.optimized)continue;this.selected=row.key;row.status='AI 优化中';this.detailTab='original';this.render();this.message(`AI 正在优化需求 ${row.label}，结合 ${row.references.length} 张参考图及其用途…`);
        const result=await this.assistant.optimize(row,this.snapshot,check);check();row.optimized=result.prompt;row.bindings=result.bindings;row.manifest=result.manifest;row.status='已优化';this.detailTab='optimized';this.render();
      }
      await this.waitPaused(check);this.message('AI 匹配与逐条优化已完成，图片引用已校验。');
    }catch(error){if(error.name!=='AbortError'&&token===this.epoch){const row=this.rows.find(row=>row.status==='AI 优化中');if(row)row.status='优化失败';this.message(error.message||String(error),true);this.$('[data-bt-validation]').textContent=error.message||String(error);this.$('[data-bt-validation]').classList.add('bt-error');this.render();}}
    finally{if(token===this.epoch){this.running=false;this.paused=false;this.lock(false);}}
  }
  stop(){
    if(this.serverView){this.execution.control('stop').catch(error=>this.message(error.message,true));return;}
    if(this.submitting){this.cancelGeneration=true;this.message('正在确认提交结果，确认后停止本批次。');return;}
    this.running=false;this.paused=false;this.epoch++;this.resume?.();this.resume=null;this.rows.forEach(row=>{if(row.status==='AI 优化中')row.status='已停止';});this.lock(false);this.render();this.message('已停止，已完成的优化结果保留。');
  }
  history(items){
    const selected=this.execution.receipt?.id||'';
    this.$('[data-bt-history]').innerHTML='<option value="">新建批次</option>'+items.map(batch=>`<option value="${escape(batch.id)}">${escape(batch.name)} · ${batch.completed}/${batch.total}</option>`).join('');
    if(selected)this.$('[data-bt-history]').value=selected;
  }
  applyServer(batch,base){
    this.serverView=true;this.serverBatch=batch;this.execution.folder=batch.folder;this.planReady=true;
    this.$('[data-bt-location]').textContent=batch.local_directory?'已保存本机':'';
    this.images=batch.assets.map(asset=>({...asset,url:`${base}/api/batch-tasks/${batch.id}/file?path=${encodeURIComponent(asset.path)}`}));const byId=new Map(this.images.map(image=>[image.id,image]));
    const states={pending:'等待执行',optimizing:'AI 优化中',prepared:'已优化',starting:'启动后端',submitting:'提交生成',generating:'生成中',completed:'已完成',failed:'失败',canceled:'已取消'};
    this.rows=batch.items.map(item=>({...item,status:states[item.status]||item.status,references:item.references.map(binding=>({...binding,image:byId.get(binding.assetId)}))}));
    if(!this.rows.some(row=>row.key===this.selected))this.selected=this.rows.find(row=>row.status==='生成中'||row.status==='AI 优化中')?.key||this.rows[0]?.key;
    this.text=batch.document_text;this.textName=batch.document_path?.split('/').pop()||'需求原文';this.documentFile=null;
    this.$('[data-bt-name]').value=batch.name;this.$('[data-bt-count]').textContent=`${this.images.length} 张`;
    this.$('[data-bt-drop]').innerHTML=this.images.map(image=>`<div class="bt-image"><img src="${escape(image.url)}" alt="${escape(image.name)}"><span>${escape(image.name)}</span></div>`).join('');
    this.$('[data-bt-text-summary]').textContent=this.textName+' · '+this.text.length+' 字';this.$('[data-bt-validation]').textContent=`${this.rows.length} 条需求 · 素材与文案已保存`;this.$('[data-bt-validation]').classList.remove('bt-error');
    this.$('[data-bt-kind]').value=batch.settings.imageMode;this.$('[data-bt-aspect]').value=batch.settings.resolution.match(/\d+:\d+/)?.[0]||'16:9';this.resolutions(batch.settings.resolution);this.$('[data-bt-duration]').value=batch.settings.duration;this.$('[data-bt-steps]').value=batch.settings.steps;
    const labels={ready:'批次已保存，等待开始',running:'批量任务正在执行',paused:'队列已暂停，当前生成会完成并归档',stopping:'正在停止当前批次',stopped:'批次已停止',completed:'本批次已全部生成并归档',partial_failed:'本批次有未完成任务，可核对错误后重试'};
    const active=batch.items.find(item=>!['completed','failed','canceled','pending'].includes(item.status));
    this.message(batch.error||((labels[batch.status]||batch.status)+(active?' · 需求 '+active.label+' '+(active.message||states[active.status]||active.status):'')),batch.status==='partial_failed');
    this.lock(false);this.render();this.controls();
    const select=this.$('[data-bt-history]');if(![...select.options].some(option=>option.value===batch.id))select.add(new Option(batch.name,batch.id));select.value=batch.id;
  }
  newBatch(){
    if(this.running||this.submitting)return;this.execution.detach();this.serverView=false;this.serverBatch=null;this.images.forEach(image=>URL.revokeObjectURL(image.url));this.images=[];this.text='';this.textName='';this.documentFile=null;this.$('[data-bt-name]').value='';this.message('');this.rebuild();this.lock(false);this.$('[data-bt-history]').value='';this.execution.connect(false).catch(()=>{});
  }
  async generate(){
    if(this.serverView){const action=this.serverBatch.status==='paused'?'resume':['partial_failed','stopped'].includes(this.serverBatch.status)?'retry':'start';try{await this.execution.control(action);}catch(error){this.message(error.message,true);}return;}
    if(this.running||this.reading)return;this.controls();if(this.$('[data-bt-generate]').disabled)return;
    if(![...this.host.querySelectorAll('.bt-parameters input')].every(input=>input.reportValidity()))return;
    this.running=true;this.submitting=true;this.cancelGeneration=false;const token=++this.epoch;this.lock(true);
    const check=()=>{if(!this.running||this.epoch!==token||this.cancelGeneration&&!this.uploading)throw new DOMException('已停止','AbortError');};
    try{
      if(!this.planReady){this.message('AI 正在匹配需求与参考图…');const rows=await this.assistant.plan(this.text,this.images,check);check();this.rows=rows;this.planReady=true;this.selected=rows[0].key;this.render();}
      if(this.rows.some(row=>row.references.length>1))this.$('[data-bt-kind]').value='reference';
      this.uploading=true;await this.execution.submit({settings:this.settings(),rows:this.rows,images:this.images,text:this.text,document:this.documentFile},check);
      if(this.cancelGeneration)await this.execution.control('stop');
    }catch(error){if(error.name!=='AbortError')this.message(error.message||String(error),true);else this.message('批次准备已停止。');}
    finally{this.running=false;this.submitting=false;this.uploading=false;this.lock(false);this.controls();}
  }
  syncTabs(){this.host.querySelectorAll('[data-bt-tab]').forEach(button=>button.setAttribute('aria-selected',String(button.dataset.btTab===this.detailTab)));this.$('[data-bt-detail]').setAttribute('aria-labelledby',this.detailTab==='original'?'bt-original-tab':'bt-optimized-tab');}
  openText(){
    this.dialog.classList.remove('bt-dialog-archive');
    this.dialog.setAttribute('aria-label','编辑批量需求文本');this.dialog.innerHTML='<div class="bt-dialog-head"><strong>需求文档文字</strong><button type="button" data-close aria-label="关闭">×</button></div><p>保留需求、图片称谓和各图用途，AI 将结合全文判断，不需要固定编号格式。</p><textarea aria-label="批量需求文本" spellcheck="false"></textarea><div class="bt-dialog-actions"><button type="button" data-close>取消</button><button type="button" data-save>保存文档文字</button></div>';
    this.dialog.querySelector('textarea').value=this.text;this.dialog.querySelector('[data-save]').onclick=()=>{this.text=this.dialog.querySelector('textarea').value;this.textName='已编辑需求';this.rebuild();this.dialog.close();};this.bindDialog();
  }
  openArchive(){
    if(!this.serverView){this.message('开始生成后可查看本批次归档。');return;}
    this.dialog.classList.add('bt-dialog-archive');
    this.dialog.setAttribute('aria-label','批次归档');this.dialog.innerHTML='<div class="bt-dialog-head"><strong>批次归档</strong><button type="button" data-close aria-label="关闭">×</button></div><div class="bt-dialog-content"><pre></pre><div class="bt-archive-videos"></div></div><div class="bt-dialog-actions"><button type="button" data-download>下载整批文件</button><button type="button" data-close>返回批量任务</button></div>';
    const batch=this.serverBatch;
    this.dialog.querySelector('pre').textContent=(batch.local_directory||batch.directory)+'\n\n图片/\n文档/（原文与原始文件）\n提示词/（逐条需求与优化文案）\n视频/\n'+batch.items.filter(item=>item.artifacts.video).map(item=>'  '+item.artifacts.video).join('\n')+'\n批次信息.json';
    this.dialog.querySelector('.bt-archive-videos').innerHTML=batch.items.filter(item=>item.artifacts.video).map(item=>`<div><strong>需求 ${escape(item.label)}</strong><video controls preload="metadata" src="${escape(this.execution.file(item.artifacts.video))}" aria-label="需求 ${escape(item.label)} 成片"></video></div>`).join('');
    this.dialog.querySelector('[data-download]').onclick=()=>this.execution.download().catch(error=>this.message(error.message,true));this.bindDialog();
  }
  bindDialog(){this.dialog.querySelectorAll('[data-close]').forEach(button=>button.onclick=()=>this.dialog.close());if(!this.dialog.open)this.dialog.showModal();}
  click(event){
    const button=event.target.closest('button');
    if(button?.hasAttribute('data-bt-new'))this.newBatch();else if(button?.hasAttribute('data-bt-archive'))this.openArchive();
    else if(button?.hasAttribute('data-bt-add-images'))this.$('[data-bt-images]').click();else if(button?.hasAttribute('data-bt-add-text'))this.$('[data-bt-text-file]').click();else if(button?.hasAttribute('data-bt-edit-text'))this.openText();
    else if(button?.hasAttribute('data-bt-run'))this.start();else if(button?.hasAttribute('data-bt-match'))this.start(true);
    else if(button?.hasAttribute('data-bt-generate'))this.generate();
    else if(button?.hasAttribute('data-bt-pause')){if(this.serverView){this.execution.control(this.serverBatch.status==='paused'?'resume':'pause').catch(error=>this.message(error.message,true));return;}this.paused=!this.paused;button.textContent=this.paused?'继续队列':'暂停队列';if(this.paused)this.message('队列将在当前 AI 请求结束后暂停，不提交下一条。');else{this.resume?.();this.resume=null;}}
    else if(button?.hasAttribute('data-bt-stop'))this.stop();
    else if(button?.dataset.btSelect){this.selected=button.dataset.btSelect;this.render();}else if(button?.dataset.btTab){this.detailTab=button.dataset.btTab;this.render();}
    else if(button?.dataset.btRemove&&!this.running&&!this.reading){const index=this.images.findIndex(item=>item.id===button.dataset.btRemove);if(index>=0){URL.revokeObjectURL(this.images[index].url);this.images.splice(index,1);this.rebuild();}}
    else if(!button&&event.target.closest('[data-bt-drop]')&&!this.running&&!this.reading)this.$('[data-bt-images]').click();
  }
}
