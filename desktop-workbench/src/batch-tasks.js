import {BatchAssistant} from './batch-assistant.js';
import {readBatchDocument,BATCH_DOCUMENT_ACCEPT} from './batch-documents.js';
import {BatchExecution} from './batch-execution.js';
import {loadBatchDraft,storeBatchDraft} from './batch-draft-store.js';
const escape=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function batchNameError(value){
  const name=value.trim();if(!name)return '请先填写批次名称';
  if(name.length>70||/[\\/:*?"<>|\x00-\x1f]/.test(name)||/[. ]$/.test(name)||/^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(name))return '批次名称不能包含路径字符、保留名称或末尾句点';return '';
}
class LegacyBatchTasksPanel {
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

const taskId=()=>crypto.randomUUID();
const versionFinal=new Set(['completed','failed','canceled']);
const elapsed=value=>Number.isFinite(value)?(value>=60?`${Math.floor(value/60)}分${Math.round(value%60)}秒`:`${Math.round(value)}秒`):'—';
export class BatchTasksPanel extends LegacyBatchTasksPanel {
  constructor(editor,container){
    super(editor,container);this.modern=true;this.nameLabel=this.$('[data-bt-name]').parentElement;this.nameHome=this.nameLabel.parentElement;this.nameLabel.classList.add('btv-name-label');this.dirty=false;this.editRevision=0;this.pending=0;this.tail=Promise.resolve();
    this.$('[data-bt-new]').insertAdjacentHTML('beforebegin','<button type="button" data-bt-add-task>添加任务</button>');
    this.$('[data-bt-generate]').textContent='批量生成';this.$('[data-bt-generate]').insertAdjacentHTML('afterend','<span class="bt-muted" data-bt-batch-state></span><button type="button" class="bt-primary" data-bt-download disabled>下载本批次</button>');
    this.$('.bt-queue-title strong').textContent='任务与参考图';
    this.$('.bt-table-scroll').insertAdjacentHTML('afterend','<div class="bt-manual-list" hidden></div>');
    this.$('thead tr').innerHTML='<th>任务</th><th>参考图</th><th>原始需求</th><th>生成 / 版本</th>';
    this.$('[data-bt-name]').addEventListener('input',()=>this.changed());
    this.host.addEventListener('input',event=>{const input=event.target.closest('[data-btv-editor]');if(input){const row=this.rows.find(r=>r.key===input.dataset.btvEditor);row.prompt=input.value;row.optimized='';this.changed();this.showMentions(input,row);}});
    this.host.addEventListener('change',event=>{if(event.target.dataset.btvFile){const row=this.rows.find(r=>r.key===event.target.dataset.btvFile);this.addRowImages(row,[...event.target.files]);event.target.value='';}});
    this.host.addEventListener('dragover',event=>{const card=event.target.closest('[data-btv-card]');if(card){event.preventDefault();event.dataTransfer.dropEffect='copy';card.classList.add('btv-dragging');}});
    this.host.addEventListener('dragleave',event=>{const card=event.target.closest('[data-btv-card]');if(card&&!card.contains(event.relatedTarget))card.classList.remove('btv-dragging');});
    this.host.addEventListener('drop',event=>{const card=event.target.closest('[data-btv-card]');if(card){event.preventDefault();event.stopPropagation();card.classList.remove('btv-dragging');this.addRowImages(this.rows.find(r=>r.key===card.dataset.btvCard),[...event.dataTransfer.files]);}});
    this.host.addEventListener('dblclick',event=>{const element=event.target.closest('[data-btv-video]');if(element)this.playVersion(element.dataset.btvVideo);});
    this.host.addEventListener('mousedown',event=>{if(event.target.closest('[data-btv-mention]'))event.preventDefault();});
    this.host.addEventListener('keydown',event=>this.mentionKey(event));
    this.$('[data-bt-history]').onchange=event=>this.openBatch(event.target.value);
    this.media=document.createElement('dialog');this.media.className='bt-media-viewer';document.querySelector('#minimax-plan').append(this.media);this.media.addEventListener('cancel',event=>{event.preventDefault();this.closeMedia();});
    this.render();this.controls();
  }
  async show(){
    if(!this.modern)return super.show();this.editor.setEnabled(false);this.active=true;this.host.hidden=false;this.container.classList.add('batch-task-active');this.editor.render();
    try{await this.execution.connect(()=>!this.rows.length&&!this.text);}catch(e){this.message(e.message,true);}
    if(!this.restored){this.restored=true;await this.restoreStoredDraft();}
  }
  hide(){super.hide();if(this.media?.open)this.closeMedia();}
  localKey(){return 'draft:'+String(this.editor.options.getBatchEndpoint?.()?.apiBase||location.origin);}
  capture(){return {settings:this.settings(),rows:this.rows.map(r=>({key:r.key,label:r.label,prompt:r.prompt,optimized:r.optimized||'',reason:r.reason||'',references:r.references.map(ref=>({assetId:ref.assetId,slot:ref.slot,documentAlias:ref.documentAlias,purpose:ref.purpose}))})),images:this.images.map(i=>({id:i.id,name:i.name,file:i.file,path:i.path,url:i.file?undefined:i.url,sha256:i.sha256})),text:this.text,document:this.documentFile,manual:!this.text.trim(),editRevision:this.editRevision,batchId:this.execution.receipt?.id||this.draftBatchId||null,needsSave:this.dirty};}
  async persistLocal(data){await Promise.all([storeBatchDraft(this.localKey(),data),storeBatchDraft(this.localKey()+':'+(data.batchId||'new'),data)]);}
  async restoreStoredDraft(){
    try{const id=this.execution.receipt?.id;let saved=await loadBatchDraft(this.localKey()+':'+(id||'new'));if(!saved){const last=await loadBatchDraft(this.localKey());if(last&&(!id||last.batchId===id))saved=last;}if(saved&&(!this.serverBatch||(saved.needsSave&&saved.batchId===this.serverBatch.id)))this.restoreDraft(saved);}catch(e){this.message('本机草稿读取失败：'+e.message,true);}
  }
  async openBatch(id){
    if(!id){this.newBatch();return;}if(this.pending)return;clearTimeout(this.saveTimer);await this.persistLocal(this.capture()).catch(()=>{});this.loadingBatch=true;this.dirty=false;this.controls();
    try{await this.execution.open(id);this.loadingBatch=false;await this.restoreStoredDraft();}catch(e){this.message(e.message,true);}finally{this.loadingBatch=false;this.controls();}
  }
  mergeRows(drafts,saved=this.serverBatch?.items||[],keepAll=false,preserveLabels=false){
    const byKey=new Map(saved.map(r=>[r.key,r])),byLabel=new Map(saved.map(r=>[r.label,r])),used=new Set();const images=new Map(this.images.map(i=>[i.id,i]));
    const rows=drafts.map((draft,index)=>{const label=(preserveLabels||!keepAll)&&/^任务\d{2,}$/.test(draft.label)?draft.label:`任务${String(index+1).padStart(2,'0')}`;const old=byKey.get(draft.key)||byLabel.get(label);const key=old?.key||(/^[0-9a-f-]{36}$/i.test(draft.key)?draft.key:taskId());used.add(key);if(this.selected===draft.key)this.selected=key;const authoritative=this.serverBatch?.items.find(r=>r.key===key);const row={...old,...draft,key,label:old?.label||label,versions:authoritative?.versions||old?.versions||draft.versions||[]};row.references=row.references.map((ref,n)=>this.binding(row,ref,images.get(ref.assetId)||ref.image,n));return row;});
    for(const old of saved)if(!used.has(old.key)&&(keepAll||old.versions?.length))rows.push({...old,references:old.references.map((ref,n)=>this.binding(old,ref,images.get(ref.assetId)||ref.image,n))});
    return rows;
  }
  restoreDraft(data){
    const images=new Map(this.images.map(i=>[i.id,i]));for(const i of data.images)images.set(i.id,{...images.get(i.id),...i,url:i.file?URL.createObjectURL(i.file):i.url||images.get(i.id)?.url});this.images=[...images.values()];this.draftBatchId=data.batchId;
    this.rows=this.mergeRows(data.rows);this.text=data.text||'';this.matchedText=this.text;this.documentFile=data.document;this.textName=data.document?.name||'已编辑文档';this.$('[data-bt-name]').value=data.settings.name;this.applySettings(data.settings);this.planReady=!!this.rows.length;this.dirty=!!data.needsSave&&!this.sameDraft(this.serverBatch);this.render();this.controls();
  }
  sameDraft(batch){
    if(!batch||this.documentFile||this.rows.length!==batch.items.length||this.text!==batch.document_text||this.$('[data-bt-name]').value!==batch.name)return false;
    const settings=this.settings();if(['resolution','duration','steps','imageMode'].some(key=>settings[key]!==batch.settings[key]))return false;
    const assets=new Set(batch.assets.map(i=>i.id));if(this.images.some(i=>!assets.has(i.id)))return false;
    const refs=values=>values.map(r=>[r.assetId,r.slot,r.documentAlias,r.purpose]);
    return this.rows.every(row=>{const saved=batch.items.find(i=>i.key===row.key);return saved&&row.prompt===saved.prompt&&(row.optimized||'')===(saved.optimized||'')&&JSON.stringify(refs(row.references))===JSON.stringify(refs(saved.references));});
  }
  applySettings(settings){this.$('[data-bt-kind]').value=settings.imageMode;this.$('[data-bt-aspect]').value=settings.resolution.match(/\d+:\d+/)?.[0]||'16:9';this.resolutions(settings.resolution);this.$('[data-bt-duration]').value=settings.duration;this.$('[data-bt-steps]').value=settings.steps;}
  changed(){
    if(!this.modern)return;this.dirty=true;this.editRevision++;clearTimeout(this.saveTimer);this.controls();
    this.saveTimer=setTimeout(()=>{const data=this.capture();this.persistLocal(data).catch(e=>this.message('本机草稿保存失败：'+e.message,true));if(!this.running&&!this.reading&&!batchNameError(data.settings.name)&&this.rows.length)this.saveOperation(data);},650);
  }
  binding(row,ref,image,index){const slot=ref.slot||index+1;return {...ref,image,slot,tag:`<Picture ${index+1}>`,name:`${row.label}-P${slot}${(image?.name.match(/\.[^.]+$/)?.[0]||'.png').toLowerCase()}`,documentAlias:ref.documentAlias||`图${index+1}`,purpose:ref.purpose||'参考图'};}
  normalizeRows(){
    this.rows.forEach((row,index)=>{if(!/^[0-9a-f-]{36}$/i.test(row.key))row.key=taskId();row.label=`任务${String(index+1).padStart(2,'0')}`;row.versions||=[];row.references=row.references.map((ref,n)=>this.binding(row,ref,ref.image||this.images.find(i=>i.id===ref.assetId),n));});
  }
  videoName(row,refs=row.references){const slots=refs.map((ref,i)=>ref.slot||i+1);if(!slots.length)return row.label+'.mp4';const first=Math.min(...slots),last=Math.max(...slots);return row.label+`-P${first}`+(first===last?'':`-P${last}`)+'.mp4';}
  rebuild(){if(!this.modern)return super.rebuild();this.planReady=!!this.rows.length;this.epoch++;this.render();this.controls();this.changed();}
  invalidateOptimizations(){if(!this.modern)return super.invalidateOptimizations();this.rows.forEach(r=>r.optimized='');this.changed();if(this.detailTab==='optimized')this.$('[data-bt-detail]').textContent='参数已修改，待重新优化。';}
  addTask(){
    if(this.running||this.reading||this.loadingBatch)return;
    if(!this.$('[data-bt-name]').value.trim())this.$('[data-bt-name]').value='批次-'+new Date().toLocaleString('sv-SE').replace(/[: ]/g,'-');
    const n=Math.max(0,...this.rows.map(r=>Number(r.label.replace(/\D/g,''))||0))+1;
    const row={key:taskId(),label:`任务${String(n).padStart(2,'0')}`,prompt:'',optimized:'',reason:'自主添加',references:[],versions:[]};this.rows.push(row);this.selected=row.key;this.planReady=true;this.changed();this.render();this.$(`[data-btv-editor="${row.key}"]`)?.focus();
  }
  async addRowImages(row,files){
    if(!row)return;const accepted=files.filter(f=>f.type.startsWith('image/'));
    if(!accepted.length){this.message('请选择图片文件。',true);return;}if(row.references.length+accepted.length>9){this.message('每条任务最多9张参考图。',true);return;}
    try{for(const file of accepted){const bitmap=await createImageBitmap(file);bitmap.close();const image={id:taskId(),name:file.name,file,url:URL.createObjectURL(file)};this.images.push(image);const slot=Math.max(0,...row.references.map(r=>r.slot||0),...row.versions.flatMap(v=>v.snapshot?.references.map(r=>r.slot||0)||[]))+1;row.references.push(this.binding(row,{assetId:image.id,slot},image,row.references.length));}row.optimized='';this.changed();this.render();}catch(e){this.message('无法读取参考图：'+e.message,true);}
  }
  async importText(file){
    if(!this.modern)return super.importText(file);if(this.rows.some(r=>r.versions?.length)){this.message('请新建批次导入新文档，或直接在任务卡片中修订当前任务。',true);return;}
    const saved=this.serverView;this.serverView=false;try{await super.importText(file);}finally{this.serverView=saved;}
  }
  importImages(files){
    if(!this.modern)return super.importImages(files);
    const saved=this.serverView;this.serverView=false;try{super.importImages(files);}finally{this.serverView=saved;}
  }
  renderAssets(){
    this.$('[data-bt-count]').textContent=this.images.length+' 张';this.$('[data-bt-text-summary]').textContent=this.text?`${this.textName||'需求原文'} · ${this.text.length} 字`:'Word、PDF、Excel、TXT、Markdown 等';
    this.$('[data-bt-drop]').innerHTML=this.images.length?this.images.map(image=>`<div class="btv-asset"><button type="button" data-btv-image="${image.id}" aria-label="查看 ${escape(image.name)}"><img src="${escape(image.url)}" alt="${escape(image.name)}"></button><span>${escape(image.name)}</span>${!this.planReady?`<button type="button" data-bt-remove="${image.id}" aria-label="移除 ${escape(image.name)}">×</button>`:''}</div>`).join(''):'<span class="bt-empty">拖入图片或点击上传</span>';
  }
  stateHtml(row){
    const active=row.versions?.find(v=>!versionFinal.has(v.status));const done=row.versions?.filter(v=>v.status==='completed')||[];
    if(active){const labels={pending:'等待生成',optimizing:'AI 优化中',prepared:'准备生成',starting:'启动后端',submitting:'提交生成',generating:'生成中'};const progress=Math.min(99,Math.max(0,active.progress||0));return `<div class="btv-state"><i class="btv-orb" aria-hidden="true"></i>${labels[active.status]||active.status}${active.status==='generating'?` <b>${progress}%</b>`:''}</div>${active.status==='generating'?`<div class="btv-track" role="progressbar" aria-label="${escape(row.label)}生成进度" aria-valuenow="${progress}" aria-valuemin="0" aria-valuemax="100"><i style="width:${progress}%"></i></div>`:''}<div class="bt-muted">${row.versions.filter(v=>!versionFinal.has(v.status)).length>1?'另有 '+(row.versions.filter(v=>!versionFinal.has(v.status)).length-1)+' 个版本排队':escape(active.message||'')}</div>`;}
    const failed=row.versions?.filter(v=>v.status==='failed').at(-1);
    if(failed&&row.versions.at(-1)===failed)return `<div class="bt-error">生成失败</div><div class="bt-muted">${escape(failed.error||'请核对后重试')}</div>`;
    if(done.length)return `<div class="btv-done">✓ 已完成 ${done.length} 个版本</div><div class="bt-muted">${row.status==='pending'?'修改后可追加生成 · ':''}生成耗时 ${elapsed(done.at(-1).elapsed_seconds)}</div>`;
    return `<span class="bt-muted">${row.status==='AI 优化中'?'AI 优化中':row.references.length?'等待生成':'待添加参考图'}</span>`;
  }
  render(){
    if(!this.modern)return super.render();
    this.host.classList.add('bt-cards');this.$('.bt-manual-list').hidden=false;this.$('[data-bt-match]').hidden=false;
    this.renderAssets();
    this.$('[data-bt-rows]').replaceChildren();
    const list=this.$('.bt-manual-list'),scroll=list.scrollTop;
    list.innerHTML=this.rows.map(row=>`<article class="btv-card" data-btv-card="${row.key}"><header><strong>${escape(row.label)}</strong><span>视频：${escape(this.videoName(row))}</span></header><div class="btv-editor"><textarea data-btv-editor="${row.key}" aria-label="${escape(row.label)}提示词" placeholder="填写提示词，输入 @ 引用图片">${escape(row.prompt)}</textarea><div class="btv-refs">${row.references.map((ref,n)=>`<div class="btv-ref"><button data-btv-ref="${row.key}:${n}" aria-label="查看 ${escape(ref.name)}"><img src="${escape(ref.image?.url||'')}" alt="${escape(ref.name)}"></button><span>${escape(ref.name)}</span><button data-btv-remove="${row.key}:${n}" aria-label="移除 ${escape(ref.name)}">×</button></div>`).join('')||'<span class="bt-muted">将图片拖入本卡片</span>'}</div><div class="btv-hint"><span>输入 @ 调用左侧素材 · 也可拖入图片</span><span>${row.references.length} / 9 张参考图 <button data-btv-add-image="${row.key}">添加图片</button></span></div><input type="file" accept="image/*" multiple data-btv-file="${row.key}" hidden><div class="btv-mentions" data-btv-mentions="${row.key}" role="listbox" hidden></div></div><aside class="btv-generation"><div data-btv-manual-state="${row.key}">${this.stateHtml(row)}</div><div class="btv-versions" data-btv-versions="${row.key}"></div><button class="bt-primary btv-generate" data-btv-generate="${row.key}">生成</button></aside></article>`).join('');if(!this.rows.length)list.innerHTML='<div class="bt-empty">点击添加任务，或导入文档和图片后进行 AI 匹配</div>';list.scrollTop=scroll;
    this.$('[data-bt-empty]').hidden=!!this.rows.length;const selected=this.rows.find(r=>r.key===this.selected)||this.rows[0];
    this.$('[data-bt-selected]').textContent=selected?.label||'未选择任务';this.$('[data-bt-bindings]').textContent='';this.$('[data-bt-detail]').textContent=selected?(this.detailTab==='optimized'?selected.optimized||'尚未优化':selected.prompt):'导入文档并匹配，或点击添加任务。';this.syncTabs();this.updateVersions();this.controls();
  }
  updateVersions(){
    for(const row of this.rows){
      for(const selector of [`[data-btv-state="${row.key}"]`,`[data-btv-manual-state="${row.key}"]`]){const node=this.$(selector);if(node)node.innerHTML=this.stateHtml(row);}
      const scope=this.$('.bt-manual-list'),container=scope.querySelector(`[data-btv-versions="${row.key}"]`);if(!container)continue;
      for(const version of row.versions||[]){
        let card=container.querySelector(`[data-btv-version="${version.key}"]`);if(!card){card=document.createElement('div');card.className='btv-version';card.dataset.btvVersion=version.key;container.prepend(card);}
        const signature=[version.status,version.artifacts?.video,version.error,version.elapsed_seconds].join('|');
        if(card.dataset.signature!==signature){card.dataset.signature=signature;const identity=row.key+':'+version.key;card.innerHTML=`<button class="btv-thumb" data-btv-video="${identity}" aria-label="双击全屏播放 ${escape(row.label)} V${version.number}">${version.status==='completed'&&version.artifacts?.video?`<video muted playsinline preload="metadata" src="${escape(this.execution.file(version.artifacts.video))}"></video>`:'<span data-btv-version-state></span>'}<b>V${version.number}</b></button><div>${version.status==='completed'?`<span>${elapsed(version.elapsed_seconds)}</span><button data-btv-download="${identity}">下载</button>`:'<span data-btv-version-note></span>'}</div>`;}
        if(version.status!=='completed'){card.querySelector('[data-btv-version-state]').textContent=version.status==='generating'?(version.progress||0)+'%':version.status==='failed'?'失败':version.status==='canceled'?'已停止':'排队中';card.querySelector('[data-btv-version-note]').textContent=version.status==='optimizing'?'AI 优化中':version.status==='generating'?'生成中':version.status==='failed'?version.error||'生成失败':'等待执行';}
      }
    }
  }
  controls(){
    if(!this.modern)return super.controls();const matching=this.loadingBatch||this.running||this.reading,busy=this.serverBatch&&['running','stopping'].includes(this.serverBatch.status),validName=!batchNameError(this.$('[data-bt-name]').value);
    this.$('[data-bt-generate]').textContent='批量生成';this.$('[data-bt-generate]').disabled=matching||this.pending>0||(!this.rows.length&&(!this.images.length||!this.text.trim()))||!validName;
    this.$('[data-bt-batch-state]').textContent=busy?'队列执行中':this.serverBatch?.status==='paused'?'队列已暂停':this.dirty?'草稿已修改':this.rows.some(r=>r.status==='pending')&&this.serverBatch?.completed_versions?'有修改待生成':this.serverBatch?.completed_versions?'生成完毕':'';
    this.$('[data-bt-run]').disabled=matching||!this.rows.length&&!this.text.trim()||!validName;this.$('[data-bt-match]').disabled=matching||!this.images.length||!this.text.trim();
    this.$('[data-bt-pause]').disabled=!this.running&&(!this.serverBatch||!['running','paused'].includes(this.serverBatch.status));this.$('[data-bt-pause]').textContent=(this.running?this.paused:this.serverBatch?.status==='paused')?'继续队列':'暂停队列';this.$('[data-bt-stop]').disabled=!this.running&&(!this.serverBatch||!['running','paused'].includes(this.serverBatch.status));
    this.$('[data-bt-download]').disabled=!this.execution.receipt||!this.rows.some(r=>r.versions?.some(v=>v.status==='completed'));this.$('[data-bt-add-task]').disabled=matching;this.$('[data-bt-new]').disabled=matching||this.pending>0;this.$('[data-bt-history]').disabled=matching||this.pending>0;
    this.$('[data-bt-progress]').textContent=this.rows.filter(r=>r.versions?.some(v=>v.status==='completed')).length+' / '+this.rows.length+' 已生成';
    for(const button of this.host.querySelectorAll('[data-btv-generate]')){const row=this.rows.find(r=>r.key===button.dataset.btvGenerate);button.disabled=matching||!row?.prompt.trim()||!row.references.length||!validName;}
  }
  lock(value){if(!this.modern)return super.lock(value);this.host.querySelectorAll('input,select,textarea,[data-btv-add-image],[data-bt-add-task]').forEach(node=>node.disabled=value);this.controls();}
  applyServer(batch,base){
    if(!this.modern)return super.applyServer(batch,base);const previous=this.serverBatch,switched=previous&&previous.id!==batch.id;if(previous?.id===batch.id&&batch.updated_at<previous.updated_at)return;if(this.loadingBatch||switched)this.images=[];this.serverView=true;this.serverBatch=batch;this.draftBatchId=batch.id;this.execution.folder=batch.folder;
    const byId=new Map(this.images.map(i=>[i.id,i]));for(const a of batch.assets)if(!byId.has(a.id))byId.set(a.id,{...a,url:`${base}/api/batch-tasks/${batch.id}/file?path=${encodeURIComponent(a.path)}`});this.images=[...byId.values()];
    const replace=this.loadingBatch||switched||(!this.rows.length&&!this.dirty&&!this.pending);
    if(replace){this.rows=batch.items.map(item=>({...item,references:item.references.map((ref,index)=>this.binding(item,ref,byId.get(ref.assetId),index))}));this.text=batch.document_text;this.matchedText=this.text;this.textName=batch.document_path?.split('/').pop()||'需求原文';this.documentFile=null;this.$('[data-bt-name]').value=batch.name;this.applySettings(batch.settings);this.planReady=true;this.render();}
    else{
      const before=this.rows.map(r=>r.key).join(','),merged=this.mergeRows(this.rows,batch.items),changed=before!==merged.map(r=>r.key).join(',');
      if(changed){const focused=document.activeElement,index=this.rows.findIndex(r=>r.key===focused?.dataset?.btvEditor),selection=index>=0?[focused.selectionStart,focused.selectionEnd]:null;this.rows=merged;this.render();if(selection){const input=this.$(`[data-btv-editor="${this.rows[index].key}"]`);input?.focus();input?.setSelectionRange(...selection);}}
      else{for(const row of this.rows){const item=batch.items.find(i=>i.key===row.key);if(item){row.versions=item.versions;row.status=item.status;row.progress=item.progress;}}this.updateVersions();this.controls();}
    }
    const select=this.$('[data-bt-history]');if(![...select.options].some(o=>o.value===batch.id))select.add(new Option(batch.name,batch.id));select.value=batch.id;
    if(batch.error)this.message(batch.error,true);else if(['completed','partial_failed'].includes(batch.status))this.message(batch.status==='completed'?'本批次队列已完成并归档。':'队列有失败版本，请核对后重试。',batch.status==='partial_failed');
  }
  async prepare(rematch=false){
    if(rematch||!this.rows.length||(this.text.trim()&&this.text!==this.matchedText)){
      const previous=this.rows,token=++this.epoch;
      const check=()=>{if(!this.running||token!==this.epoch)throw new DOMException('已停止','AbortError');};
      this.running=true;this.lock(true);
      try{
        this.message('AI 正在匹配任务与参考图…');
        const rows=await this.assistant.plan(this.text,this.images,check);check();
        const isAdded=row=>['自主添加','手动编辑'].includes(row.reason);
        const manual=previous.filter(isAdded),saved=previous.filter(row=>!isAdded(row)),used=new Set(manual.map(row=>row.label));
        let number=1;
        const planned=rows.map((row,index)=>{
          while(used.has(`任务${String(number).padStart(2,'0')}`))number++;
          const label=saved[index]?.label&&!used.has(saved[index].label)?saved[index].label:`任务${String(number++).padStart(2,'0')}`;
          used.add(label);return {...row,label};
        });
        this.rows=[...manual,...this.mergeRows(planned,saved,true,true)];
        this.matchedText=this.text;this.planReady=true;
        this.$('[data-bt-validation]').textContent=`AI 已匹配 ${rows.length} 条任务`;
        this.changed();this.render();
      }finally{if(token===this.epoch){this.running=false;this.lock(false);}}
    }
    if(!this.$('[data-bt-name]').value.trim())this.$('[data-bt-name]').value='批次-'+new Date().toLocaleString('sv-SE').replace(/[: ]/g,'-');
  }
  saveOperation(data,keys=null){
    this.pending++;this.controls();const requestId=taskId();const execute=async()=>{
      if(!this.execution.receipt&&data.batchId)await this.execution.open(data.batchId);
      if(data.batchId&&this.execution.receipt?.id!==data.batchId)throw new Error('批次已切换，未执行旧批次提交');
      const batch=await this.execution.saveDraft(data,!!keys);
      if(keys)await this.execution.enqueueVersions(keys,requestId);
      if(this.editRevision===data.editRevision){this.dirty=false;this.documentFile=null;}
      await this.persistLocal({...data,batchId:batch.id,needsSave:this.editRevision!==data.editRevision});
    };
    this.tail=this.tail.catch(()=>{}).then(execute).catch(e=>this.message(e.message||String(e),true)).finally(()=>{this.pending--;this.controls();});return this.tail;
  }
  async generate(key=null){
    try{await this.prepare();const selected=key?this.rows.filter(r=>r.key===key):this.rows;if(!selected.length||selected.some(r=>!r.prompt.trim()||!r.references.length))throw new Error('请为要生成的任务填写提示词并添加参考图');const error=batchNameError(this.$('[data-bt-name]').value);if(error)throw new Error(error);this.saveOperation(this.capture(),selected.map(r=>r.key));}catch(e){this.message(e.message,true);}
  }
  async start(planOnly=false){
    if(!this.modern)return super.start(planOnly);let token=null;
    try{
      await this.prepare(planOnly);
      if(!planOnly){
        this.running=true;this.paused=false;token=++this.epoch;
        const check=()=>{if(!this.running||token!==this.epoch)throw new DOMException('已停止','AbortError');};
        this.lock(true);
        for(const row of this.rows){
          await this.waitPaused(check);const normalized={...row,references:row.references.map(r=>({...r,image:{...r.image,name:r.name}}))};
          for(const ref of normalized.references)if(!ref.image.file){check();const response=await fetch(ref.image.url);if(!response.ok)throw new Error('已保存的参考图读取失败');const file=new File([await response.blob()],ref.name,{type:response.headers.get('content-type')||'image/png'});check();ref.image.file=file;const image=this.images.find(i=>i.id===ref.assetId);if(image)image.file=file;}
          const result=await this.assistant.optimize(normalized,this.settings(),check);check();row.optimized=result.prompt;
        }
      }
      this.changed();this.render();this.message(planOnly?'AI 匹配完成。':'AI 匹配与逐条优化已完成。');
    }catch(e){if(e.name!=='AbortError')this.message(e.message,true);}
    finally{if(token!==null&&token===this.epoch){this.running=false;this.lock(false);}}
  }

  newBatch(){
    if(!this.modern)return super.newBatch();if(this.pending)return;storeBatchDraft(this.localKey()+':'+(this.execution.receipt?.id||'previous'),this.capture()).catch(()=>{});this.execution.detach();this.draftBatchId=null;this.serverBatch=null;this.serverView=false;this.dirty=false;this.images=[];this.rows=[];this.text='';this.textName='';this.documentFile=null;this.$('[data-bt-name]').value='批次-'+new Date().toLocaleString('sv-SE').replace(/[: ]/g,'-');this.$('[data-bt-history]').value='';this.message('');this.planReady=false;this.render();this.changed();
  }
  openArchive(){
    if(!this.modern)return super.openArchive();if(!this.serverBatch){this.message('保存或生成后可查看本批次归档。');return;}
    const batch=this.serverBatch,versions=batch.items.flatMap(row=>(row.versions||[]).filter(v=>v.artifacts?.video).map(v=>({row,version:v})));
    this.dialog.classList.add('bt-dialog-archive');this.dialog.setAttribute('aria-label','批次归档');this.dialog.innerHTML='<div class="bt-dialog-head"><strong>批次归档</strong><button data-close aria-label="关闭">×</button></div><div class="bt-dialog-content"><pre></pre><div class="bt-archive-videos"></div></div><div class="bt-dialog-actions"><button data-download>下载整批文件</button><button data-close>返回批量任务</button></div>';
    this.dialog.querySelector('pre').textContent=(batch.local_directory||batch.directory)+'\n\n图片/\n文档/\n提示词/\n视频/\n'+versions.map(({version:v})=>v.artifacts.video).join('\n');
    this.dialog.querySelector('.bt-archive-videos').innerHTML=versions.map(({row,version:v})=>`<div><strong>${escape(row.label)} · V${v.number}</strong><video controls preload="metadata" src="${escape(this.execution.file(v.artifacts.video))}"></video></div>`).join('');this.dialog.querySelector('[data-download]').onclick=()=>this.execution.download().catch(e=>this.message(e.message,true));this.bindDialog();
  }
  showMentions(input,row){
    const before=input.value.slice(0,input.selectionStart),start=before.lastIndexOf('@'),query=before.slice(start+1);this.hideMentions();if(start<0||!/^[-\p{L}\p{N}_.]*$/u.test(query))return;
    const refs=this.images.map(image=>row.references.find(r=>r.assetId===image.id)||{assetId:image.id,image,name:image.name}).filter(r=>r.name.toLowerCase().includes(query.toLowerCase())||r.image.name.toLowerCase().includes(query.toLowerCase()));const menu=this.$(`[data-btv-mentions="${row.key}"]`);this.mention={row,input,start,end:input.selectionStart,refs,index:0};menu.innerHTML=refs.map((r,i)=>`<button data-btv-mention="${i}" class="${i===0?'btv-highlight':''}" role="option"><img src="${escape(r.image.url)}" alt="">@${escape(r.name)}</button>`).join('')||'<span>请先在左侧上传图片素材</span>';menu.hidden=false;
  }
  hideMentions(){this.host.querySelectorAll('.btv-mentions').forEach(n=>n.hidden=true);this.mention=null;}
  chooseMention(index){const m=this.mention;if(!m?.refs[index])return;let ref=m.row.references.find(r=>r.assetId===m.refs[index].assetId);if(!ref){if(m.row.references.length>=9){this.message('每条任务最多9张参考图。',true);return;}const slot=Math.max(0,...m.row.references.map(r=>r.slot||0),...m.row.versions.flatMap(v=>v.snapshot?.references.map(r=>r.slot||0)||[]))+1;ref=this.binding(m.row,{assetId:m.refs[index].assetId,slot},m.refs[index].image,m.row.references.length);m.row.references.push(ref);}m.input.setRangeText('@'+ref.name+' ',m.start,m.end,'end');m.row.prompt=m.input.value;m.row.optimized='';this.hideMentions();const caret=m.input.selectionStart;this.changed();this.render();const input=this.$(`[data-btv-editor="${m.row.key}"]`);input.focus();input.setSelectionRange(caret,caret);}
  mentionKey(event){const m=this.mention;if(!m||event.target!==m.input)return;if(event.key==='Escape'){event.preventDefault();this.hideMentions();return;}if(!m.refs.length)return;if(['ArrowDown','ArrowUp'].includes(event.key)){event.preventDefault();m.index=(m.index+(event.key==='ArrowDown'?1:-1)+m.refs.length)%m.refs.length;this.$(`[data-btv-mentions="${m.row.key}"]`).querySelectorAll('button').forEach((n,i)=>n.classList.toggle('btv-highlight',i===m.index));}if(event.key==='Enter'){event.preventDefault();this.chooseMention(m.index);}}
  openImage(id,row=this.rows.find(r=>r.references.some(ref=>ref.assetId===id))){const index=this.images.findIndex(i=>i.id===id);if(index>=0){this.galleryIndex=index;this.mediaRow=row;this.openMedia('image',this.images[index].url,row);}}
  findVersion(identity){const [key,versionKey]=identity.split(':');const row=this.rows.find(r=>r.key===key),version=row?.versions.find(v=>v.key===versionKey);return {row,version};}
  playVersion(identity){const {row,version}=this.findVersion(identity);if(version?.status==='completed')this.openMedia('video',this.execution.file(version.artifacts.video),row,version);}
  async downloadVersion(identity){const {row,version}=this.findVersion(identity);if(!version?.artifacts.video)return;const response=await fetch(this.execution.file(version.artifacts.video));if(!response.ok)throw new Error('视频下载失败');const url=URL.createObjectURL(await response.blob()),link=document.createElement('a');link.href=url;link.download=version.artifacts.video.split('/').pop();link.click();setTimeout(()=>URL.revokeObjectURL(url),60000);}
  openMedia(kind,url,row,version){
    if(!this.media.open)this.mediaTrigger=document.activeElement;const snapshot=version?.snapshot;const settings=version?.actual_settings||snapshot?.settings||this.settings();const prompt=snapshot?.prompt||row?.prompt||'';
    this.media.innerHTML=`<header><strong>${escape(row?.label||'参考图')}${version?' · V'+version.number:''}</strong><span>${escape(kind==='video'?version.artifacts.video.split('/').pop():row?.references.find(r=>r.assetId===this.images[this.galleryIndex]?.id)?.name||this.images[this.galleryIndex]?.name||'')}</span><button data-close>关闭 Esc</button></header><div class="btm-body"><div class="btm-left"><div class="btm-stage">${kind==='video'?`<video controls playsinline autoplay src="${escape(url)}"></video>`:`<img draggable="false" src="${escape(url)}" alt="参考图"><button class="btm-prev" data-prev aria-label="上一张">‹</button><button class="btm-next" data-next aria-label="下一张">›</button>`}</div>${kind==='image'?'<footer><span>拖动平移 · 滚轮缩放 · ← → 切图</span><button data-out>−</button><span data-zoom>100%</span><button data-in>＋</button><button data-fit>适应窗口</button></footer>':''}</div><aside><div class="btm-tabs"><button data-original>原始需求</button><button data-optimized>优化提示词</button></div><div class="btm-prompt"></div><h4>生成参数</h4><dl><dt>分辨率</dt><dd>${escape(settings.resolution||'')}</dd><dt>时长</dt><dd>${escape(settings.duration||'')} 秒</dd><dt>Steps</dt><dd>${escape(settings.steps||'')}</dd><dt>Seed</dt><dd>${escape(settings.seed??'随机')}</dd></dl></aside></div>`;
    if(kind==='image'){const related=this.rows.filter(r=>r.references.some(ref=>ref.assetId===this.images[this.galleryIndex]?.id));if(related.length>1){const select=document.createElement('select');select.setAttribute('aria-label','关联任务');select.innerHTML=related.map(r=>`<option value="${r.key}" ${r.key===row?.key?'selected':''}>${escape(r.label)}</option>`).join('');this.media.querySelector('aside').prepend(select);select.onchange=()=>this.openImage(this.images[this.galleryIndex].id,this.rows.find(r=>r.key===select.value));}}
    const display=text=>this.media.querySelector('.btm-prompt').textContent=text;display(prompt);this.media.querySelector('[data-original]').onclick=()=>display(prompt);this.media.querySelector('[data-optimized]').onclick=()=>display(version?.optimized||row?.optimized||'尚未优化');this.media.querySelector('[data-close]').onclick=()=>this.closeMedia();if(!this.media.open)this.media.showModal();
    this.media.onkeydown=event=>{event.stopPropagation();if(kind==='image'&&['ArrowLeft','ArrowRight'].includes(event.key)){event.preventDefault();this.galleryStep(event.key==='ArrowLeft'?-1:1);}};
    if(kind==='video'){this.media.querySelector('video').play().catch(()=>{});return;}
    const stage=this.media.querySelector('.btm-stage'),image=stage.querySelector('img');let scale=1,x=0,y=0,drag=null;
    const draw=()=>{image.style.transform=`translate(${x}px,${y}px) scale(${scale})`;this.media.querySelector('[data-zoom]').textContent=Math.round(scale*100)+'%';};const zoom=factor=>{scale=Math.max(.3,Math.min(8,scale*factor));draw();};
    this.media.querySelector('[data-prev]').onclick=()=>this.galleryStep(-1);this.media.querySelector('[data-next]').onclick=()=>this.galleryStep(1);this.media.querySelector('[data-in]').onclick=()=>zoom(1.25);this.media.querySelector('[data-out]').onclick=()=>zoom(.8);this.media.querySelector('[data-fit]').onclick=()=>{scale=1;x=y=0;draw();};
    stage.onwheel=event=>{event.preventDefault();zoom(Math.exp(-event.deltaY*.0015));};stage.ondblclick=()=>{scale=scale>1?1:2;x=y=0;draw();};stage.onpointerdown=event=>{if(event.target.closest('button'))return;drag={x:event.clientX,y:event.clientY,tx:x,ty:y};stage.setPointerCapture(event.pointerId);};stage.onpointermove=event=>{if(drag){x=drag.tx+event.clientX-drag.x;y=drag.ty+event.clientY-drag.y;draw();}};stage.onpointerup=event=>{drag=null;if(stage.hasPointerCapture(event.pointerId))stage.releasePointerCapture(event.pointerId);};stage.onpointercancel=()=>drag=null;
  }
  galleryStep(delta){this.galleryIndex=(this.galleryIndex+delta+this.images.length)%this.images.length;const image=this.images[this.galleryIndex];this.openImage(image.id);}
  closeMedia(){this.media.querySelectorAll('video').forEach(v=>v.pause());this.media.close();this.mediaTrigger?.focus();}
  click(event){
    if(!this.modern)return super.click(event);const button=event.target.closest('button');
    if(button?.hasAttribute('data-bt-pause')&&this.running){this.paused=!this.paused;if(!this.paused){this.resume?.();this.resume=null;}this.controls();return;}
    if(button?.hasAttribute('data-bt-stop')&&this.running){this.running=false;this.paused=false;this.epoch++;this.resume?.();this.resume=null;this.message('已停止，已完成结果保留。');this.lock(false);return;}
    if(button?.hasAttribute('data-bt-add-task')){this.addTask();return;}
    if(button?.hasAttribute('data-bt-download')){this.execution.download().catch(e=>this.message(e.message,true));return;}
    if(button?.dataset.btvGenerate){this.generate(button.dataset.btvGenerate);return;}
    if(button?.dataset.btvAddImage){this.$(`[data-btv-file="${button.dataset.btvAddImage}"]`).click();return;}
    if(button?.dataset.btvRemove){const [key,n]=button.dataset.btvRemove.split(':');const row=this.rows.find(r=>r.key===key);row.references.splice(Number(n),1);row.references=row.references.map((r,i)=>({...r,tag:`<Picture ${i+1}>`}));row.optimized='';this.changed();this.render();return;}
    if(button?.dataset.btvRef){const [key,n]=button.dataset.btvRef.split(':');const row=this.rows.find(r=>r.key===key);this.openImage(row.references[Number(n)].assetId,row);return;}
    if(button?.dataset.btvRowImage){const row=this.rows.find(r=>r.key===button.dataset.btvRowImage);if(row.references.length)this.openImage(row.references[0].assetId,row);return;}
    if(button?.dataset.btvImage){this.openImage(button.dataset.btvImage);return;}
    if(button?.dataset.btvDownload){this.downloadVersion(button.dataset.btvDownload).catch(e=>this.message(e.message,true));return;}
    if(button?.dataset.btvMention!==undefined){this.chooseMention(Number(button.dataset.btvMention));return;}
    if(!event.target.closest('textarea,.btv-mentions'))this.hideMentions();super.click(event);
  }
}
