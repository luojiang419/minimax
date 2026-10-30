import {BatchAssistant} from './batch-assistant.js';
import {readBatchDocument,BATCH_DOCUMENT_ACCEPT} from './batch-documents.js';
const escape=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function batchNameError(value){
  const name=value.trim();if(!name)return '请先填写批次名称';
  if(name.length>70||/[\\/:*?"<>|\x00-\x1f]/.test(name)||/[. ]$/.test(name)||/^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(name))return '批次名称不能包含路径字符、保留名称或末尾句点';return '';
}
// AI 匹配与优化使用真实助手；视频执行和目录保存仍属于演示待接入部分。
export class BatchTaskDemo {
  constructor(editor,container){
    Object.assign(this,{editor,container,images:[],rows:[],active:false,running:false,epoch:0,text:'',detailTab:'original',assistant:new BatchAssistant()});
    const link=document.createElement('link');link.rel='stylesheet';link.href=new URL('./batch-tasks.css',import.meta.url).href;document.head.append(link);
    this.button=document.createElement('button');this.button.type='button';this.button.dataset.ieMode='batch';this.button.textContent='批量任务';this.button.setAttribute('aria-pressed','false');editor.toolbar.querySelector('.ie-mode').append(this.button);
    this.host=document.createElement('section');this.host.className='batch-task-demo';this.host.hidden=true;this.host.setAttribute('aria-label','批量任务');container.append(this.host);
    this.host.innerHTML=`<header class="bt-head"><div><strong>批量任务</strong><span class="bt-tag">AI 匹配与优化</span><span class="bt-muted" data-bt-location></span></div><div class="bt-actions"><button type="button" data-bt-example>载入示例素材</button><button type="button" data-bt-archive>查看归档</button><button type="button" data-bt-pause disabled>暂停队列</button><button type="button" data-bt-stop disabled>停止</button><button type="button" class="bt-primary" data-bt-run disabled>AI匹配并优化</button></div></header>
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
      <footer class="bt-footer"><div class="bt-status" data-bt-status aria-live="polite">匹配和优化调用已配置的 AI 助手；视频生成与文件归档尚未接入。</div></footer>`;
    this.dialog=document.createElement('dialog');this.dialog.className='bt-dialog';this.dialog.setAttribute('aria-label','批量任务详情');document.querySelector('#minimax-plan').append(this.dialog);
    this.$('[data-bt-name]').oninput=()=>this.controls();
    this.$('[data-bt-images]').onchange=event=>this.importImages([...event.target.files]);
    this.$('[data-bt-text-file]').onchange=event=>{if(event.target.files[0])this.importText(event.target.files[0]);};
    this.$('[data-bt-aspect]').onchange=()=>{this.resolutions();this.invalidateOptimizations();};
    this.host.querySelectorAll('.bt-parameters input,.bt-parameters select:not([data-bt-aspect])').forEach(input=>input.onchange=()=>this.invalidateOptimizations());
    const drop=this.$('[data-bt-drop]');drop.ondragover=event=>{event.preventDefault();drop.classList.add('bt-dragging');};drop.ondragleave=()=>drop.classList.remove('bt-dragging');
    drop.ondrop=event=>{event.preventDefault();drop.classList.remove('bt-dragging');if(!this.running&&!this.reading)this.importImages([...event.dataTransfer.files]);};
    drop.onkeydown=event=>{if(['Enter',' '].includes(event.key)&&!this.running&&!this.reading){event.preventDefault();this.$('[data-bt-images]').click();}};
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
  show(){this.editor.setEnabled(false);this.active=true;this.host.hidden=false;this.container.classList.add('batch-task-active');this.editor.render();this.$('[data-bt-location]').textContent=window.MinimaxBrowser?'当前服务 AI 助手':'本机已配置的 AI 助手';}
  hide(){this.active=false;this.host.hidden=true;this.container.classList.remove('batch-task-active');this.dialog.close();}
  async importText(file){
    if(this.running||this.reading)return;this.reading=true;this.lock(true);this.message('正在读取需求文档…');
    try{const doc=await readBatchDocument(file,text=>this.message(text));this.text=doc.text;this.textName=doc.name;this.documentFile=file;this.rebuild();this.message('文档读取完成，点击 AI匹配并优化。');}
    catch(error){this.message(`读取文档失败：${error.message}`,true);}
    finally{this.reading=false;this.lock(false);this.$('[data-bt-text-file]').value='';this.controls();}
  }
  importImages(files){
    if(this.running||this.reading)return;const accepted=files.filter(file=>file.type.startsWith('image/')||/\.(png|jpe?g|webp|gif|bmp|avif)$/i.test(file.name));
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
    const error=batchNameError(this.$('[data-bt-name]').value),disabled=this.running||this.reading||!!error||!this.images.length||!this.text.trim();
    this.$('[data-bt-run]').disabled=disabled;this.$('[data-bt-match]').disabled=disabled;
  }
  invalidateOptimizations(){if(this.running)return;this.rows.forEach(row=>{row.optimized='';row.status='待优化';});this.render();this.message('统一参数已更新，提示词需重新优化。');}
  render(){
    this.$('[data-bt-rows]').innerHTML=this.rows.map(row=>`<tr data-bt-row="${escape(row.key)}" class="${row.key===this.selected?'bt-selected':''}"><td><button type="button" data-bt-select="${escape(row.key)}">${escape(row.label)}</button></td><td><button type="button" class="bt-reference-images" data-bt-select="${escape(row.key)}" aria-label="查看需求 ${escape(row.label)} 的 ${row.references.length} 张参考图">${row.references.slice(0,3).map(binding=>`<img src="${escape(binding.image.url)}" alt="${escape(binding.image.name)}">`).join('')}<span>${row.references.length} 张</span></button></td><td><button type="button" data-bt-select="${escape(row.key)}">${escape(row.prompt)}</button></td><td>${escape(row.status)}</td></tr>`).join('');
    this.$('[data-bt-empty]').hidden=!!this.rows.length;this.$('[data-bt-progress]').textContent=`${this.rows.filter(row=>!!row.optimized).length} / ${this.rows.length} 已优化`;
    const row=this.rows.find(row=>row.key===this.selected);this.$('[data-bt-selected]').textContent=row?`需求 ${row.label} · ${row.references.length} 张参考图`:'未选择需求';
    this.$('[data-bt-bindings]').innerHTML=row?row.references.map(binding=>`<span><code>${escape(binding.tag)}</code> ${escape(binding.image.name)} · ${escape(binding.documentAlias)}：${escape(binding.purpose)}</span>`).join(''):'';
    this.$('[data-bt-detail]').textContent=row?(this.detailTab==='optimized'?(row.optimized||'尚未完成本条 AI 优化。'):row.prompt):'匹配后可查看每张图片的用途和实际引用。';this.syncTabs();
  }
  message(text,error=false){const status=this.$('[data-bt-status]');status.textContent=text;status.classList.toggle('bt-error',error);}
  lock(value){
    this.host.querySelectorAll('input,select,[data-bt-add-images],[data-bt-add-text],[data-bt-edit-text],[data-bt-example],[data-bt-remove],[data-bt-match],[data-bt-run]').forEach(node=>node.disabled=value);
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
      if(planOnly){this.message('AI 匹配完成，可核对各图用途后点击 AI匹配并优化。');return;}
      if(this.rows.some(row=>row.references.length>1))this.$('[data-bt-kind]').value='reference';
      this.snapshot=this.settings();
      for(const row of this.rows){
        await this.waitPaused(check);if(row.optimized)continue;this.selected=row.key;row.status='AI 优化中';this.detailTab='original';this.render();this.message(`AI 正在优化需求 ${row.label}，结合 ${row.references.length} 张参考图及其用途…`);
        const result=await this.assistant.optimize(row,this.snapshot,check);check();row.optimized=result.prompt;row.bindings=result.bindings;row.manifest=result.manifest;row.status='已优化';this.detailTab='optimized';this.render();
      }
      await this.waitPaused(check);this.message('AI 匹配与逐条优化已完成，图片引用已校验。视频生成与目录保存待接入。');
    }catch(error){if(error.name!=='AbortError'&&token===this.epoch){const row=this.rows.find(row=>row.status==='AI 优化中');if(row)row.status='优化失败';this.message(error.message||String(error),true);this.$('[data-bt-validation]').textContent=error.message||String(error);this.$('[data-bt-validation]').classList.add('bt-error');this.render();}}
    finally{if(token===this.epoch){this.running=false;this.paused=false;this.lock(false);}}
  }
  stop(){this.running=false;this.paused=false;this.epoch++;this.resume?.();this.resume=null;this.rows.forEach(row=>{if(row.status==='AI 优化中')row.status='已停止';});this.lock(false);this.render();this.message('批次准备已停止；已返回的优化结果保留，迟到的 AI 响应将忽略。');}
  syncTabs(){this.host.querySelectorAll('[data-bt-tab]').forEach(button=>button.setAttribute('aria-selected',String(button.dataset.btTab===this.detailTab)));this.$('[data-bt-detail]').setAttribute('aria-labelledby',this.detailTab==='original'?'bt-original-tab':'bt-optimized-tab');}
  openText(){
    this.dialog.setAttribute('aria-label','编辑批量需求文本');this.dialog.innerHTML='<div class="bt-dialog-head"><strong>需求文档文字</strong><button type="button" data-close aria-label="关闭">×</button></div><p>保留需求、图片称谓和各图用途，AI 将结合全文判断，不需要固定编号格式。</p><textarea aria-label="批量需求文本" spellcheck="false"></textarea><div class="bt-dialog-actions"><button type="button" data-close>取消</button><button type="button" data-save>保存文档文字</button></div>';
    this.dialog.querySelector('textarea').value=this.text;this.dialog.querySelector('[data-save]').onclick=()=>{this.text=this.dialog.querySelector('textarea').value;this.textName='已编辑需求';this.rebuild();this.dialog.close();};this.bindDialog();
  }
  openArchive(){
    this.dialog.setAttribute('aria-label','批次归档方案');this.dialog.innerHTML='<div class="bt-dialog-head"><strong>批次归档方案</strong><button type="button" data-close aria-label="关闭">×</button></div><p>当前已接入真实 AI 匹配与优化；以下为待接入的文件保存结构。</p><pre></pre><div class="bt-dialog-actions"><button type="button" data-close>返回批量任务</button></div>';
    this.dialog.querySelector('pre').textContent=`批量任务/\n└─ ${this.$('[data-bt-name]').value.trim()||'批次名称'}/\n   ├─ 图片/（保留所有参考图原文件名）\n   ├─ 视频/（按需求编号）\n   ├─ 文档/（原始上传文档及提取文字）\n   ├─ 提示词/（各条原始需求与优化结果）\n   └─ 批次信息.json（需求、稳定素材ID、引用顺序、每张图用途、统一参数）\n\n当前参考图绑定：\n`+this.rows.map(row=>`需求 ${row.label}\n`+row.references.map(b=>`  ${b.tag} → ${b.image.name}：${b.purpose}`).join('\n')).join('\n');this.bindDialog();
  }
  bindDialog(){this.dialog.querySelectorAll('[data-close]').forEach(button=>button.onclick=()=>this.dialog.close());if(!this.dialog.open)this.dialog.showModal();}
  click(event){
    const button=event.target.closest('button');
    if(button?.hasAttribute('data-bt-example'))this.example();else if(button?.hasAttribute('data-bt-archive'))this.openArchive();
    else if(button?.hasAttribute('data-bt-add-images'))this.$('[data-bt-images]').click();else if(button?.hasAttribute('data-bt-add-text'))this.$('[data-bt-text-file]').click();else if(button?.hasAttribute('data-bt-edit-text'))this.openText();
    else if(button?.hasAttribute('data-bt-run'))this.start();else if(button?.hasAttribute('data-bt-match'))this.start(true);
    else if(button?.hasAttribute('data-bt-pause')){this.paused=!this.paused;button.textContent=this.paused?'继续队列':'暂停队列';if(this.paused)this.message('队列将在当前 AI 请求结束后暂停，不提交下一条。');else{this.resume?.();this.resume=null;}}
    else if(button?.hasAttribute('data-bt-stop'))this.stop();
    else if(button?.dataset.btSelect){this.selected=button.dataset.btSelect;this.render();}else if(button?.dataset.btTab){this.detailTab=button.dataset.btTab;this.render();}
    else if(button?.dataset.btRemove&&!this.running&&!this.reading){const index=this.images.findIndex(item=>item.id===button.dataset.btRemove);if(index>=0){URL.revokeObjectURL(this.images[index].url);this.images.splice(index,1);this.rebuild();}}
    else if(!button&&event.target.closest('[data-bt-drop]')&&!this.running&&!this.reading)this.$('[data-bt-images]').click();
  }
}
