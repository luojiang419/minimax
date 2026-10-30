// 批量任务交互演示：真实解析本机素材，演示队列不调用生成服务或写入成片。
const escape = value => String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const numberKey = value => String(value).replace(/^0+(?=\d)/,'');
const compareKey = (a,b) => a.length-b.length || a.localeCompare(b);
export function parseBatchRequirements(text) {
  const entries=[];let current;
  for(const line of String(text).replace(/^\uFEFF/,'').split(/\r?\n/)) {
    const match=line.match(/^\s*(?:【(\d+)】\s*(.*)|(\d+)(?:\s*[、.．:：)）]\s*(.*)|\s*))$/);
    if(match){current={key:numberKey(match[1]||match[3]),prompt:match[2]||match[4]||''};entries.push(current);}
    else if(current)current.prompt+=(current.prompt?'\n':'')+line;
    else if(line.trim())throw new Error('文档开头请先写编号，例如“01”，下一行填写对应需求。');
  }
  return entries.map(item=>({...item,prompt:item.prompt.trim()}));
}
export function matchBatchInputs(images,requirements) {
  const groups=new Map(),errors=[];
  const group=key=>{if(!groups.has(key))groups.set(key,{key,images:[],requirements:[],errors:[]});return groups.get(key);};
  for(const image of images){
    const match=image.name.match(/^(\d+)(?=[^\d]|$)/);
    if(match)group(numberKey(match[1])).images.push(image);
    else errors.push(`图片“${image.name}”缺少开头编号`);
  }
  requirements.forEach(item=>group(item.key).requirements.push(item));
  const rows=[...groups.values()].sort((a,b)=>compareKey(a.key,b.key)).map(row=>{
    if(!row.images.length)row.errors.push('缺少图片');
    if(row.images.length>1)row.errors.push('图片编号重复');
    if(!row.requirements.length)row.errors.push('缺少需求');
    if(row.requirements.length>1)row.errors.push('需求编号重复');
    if(row.requirements.some(item=>!item.prompt))row.errors.push('需求为空');
    return {...row,label:row.key.padStart(2,'0'),image:row.images[0],prompt:row.requirements[0]?.prompt||'',status:row.errors.length?'待修正':'待执行',optimized:''};
  });
  return {rows,errors:[...errors,...rows.filter(row=>row.errors.length).map(row=>`${row.label}：${row.errors.join('、')}`)]};
}
export function batchNameError(value) {
  const name=value.trim();
  if(!name)return '请先填写批次名称';
  if(name.length>70||/[\\/:*?"<>|\x00-\x1f]/.test(name)||/[. ]$/.test(name)||/^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(name))return '批次名称不能包含路径字符、保留名称或末尾句点';
  return '';
}

export class BatchTaskDemo {
  constructor(editor,container){
    this.editor=editor;this.container=container;this.images=[];this.rows=[];this.selected=null;this.active=false;this.running=false;this.phase=0;
    const link=document.createElement('link');link.rel='stylesheet';link.href=new URL('./batch-tasks.css',import.meta.url).href;document.head.append(link);
    this.button=document.createElement('button');this.button.type='button';this.button.dataset.ieMode='batch';this.button.textContent='批量任务';this.button.setAttribute('aria-pressed','false');editor.toolbar.querySelector('.ie-mode').append(this.button);
    this.host=document.createElement('section');this.host.className='batch-task-demo';this.host.hidden=true;this.host.setAttribute('aria-label','批量任务');container.append(this.host);
    this.host.innerHTML=`<header class="bt-head"><div><strong>批量任务</strong><span class="bt-tag">交互演示</span><span class="bt-muted" data-bt-location></span></div><div class="bt-actions"><button type="button" data-bt-example>载入演示批次</button><button type="button" data-bt-archive>查看归档</button><button type="button" data-bt-pause disabled>暂停队列</button><button type="button" data-bt-stop disabled>停止</button><button type="button" class="bt-primary" data-bt-run disabled>开始演示</button></div></header>
      <div class="bt-body"><aside class="bt-import"><label>批次名称<input data-bt-name maxlength="70" placeholder="例如：秋日产品短片"></label>
      <div class="bt-import-title"><strong>图片素材</strong><span class="bt-muted" data-bt-count>0 张</span><button type="button" data-bt-add-images>上传图片</button><input type="file" accept="image/*" multiple data-bt-images hidden></div>
      <div class="bt-image-list" data-bt-drop tabindex="0" role="button" aria-label="拖入或选择批次图片"><span class="bt-empty">拖入图片或点击上传<br>01.png 对应 01 需求</span></div>
      <div class="bt-import-title"><strong>提示词文档</strong><button type="button" data-bt-add-text>上传 TXT</button><button type="button" data-bt-edit-text>粘贴 / 编辑</button><input type="file" accept=".txt,text/plain" data-bt-text-file hidden></div>
      <div class="bt-text-summary" data-bt-text-summary>一份 TXT 包含全部编号需求。<br>格式：01 换行填写需求，再写 02。</div>
      <div class="bt-validation" data-bt-validation role="status" aria-live="polite">创建批次后导入素材，或载入演示批次。</div></aside>
      <section class="bt-queue"><div class="bt-queue-title"><strong>编号匹配与执行队列</strong><span class="bt-muted" data-bt-progress>0 / 0</span></div>
      <div class="bt-table-scroll"><table><thead><tr><th>编号</th><th>图片</th><th>需求</th><th>状态</th></tr></thead><tbody data-bt-rows></tbody></table><div class="bt-empty" data-bt-empty>导入后自动按编号匹配<br><span class="bt-muted">每条独立优化，整批统一参数</span></div></div>
      <div class="bt-detail"><div class="bt-detail-tabs" role="tablist" aria-label="提示词详情"><button type="button" role="tab" aria-selected="true" aria-controls="bt-prompt-detail" id="bt-original-tab" data-bt-tab="original">原始需求</button><button type="button" role="tab" aria-selected="false" aria-controls="bt-prompt-detail" id="bt-optimized-tab" data-bt-tab="optimized">优化提示词</button><span class="bt-muted" data-bt-selected>未选择任务</span></div><div class="bt-prompt-detail" id="bt-prompt-detail" role="tabpanel" aria-labelledby="bt-original-tab" data-bt-detail>点击任务查看对应文案。</div></div></section></div>
      <div class="bt-parameters" aria-label="批次统一生成参数"><span class="bt-muted">统一参数</span><label>图片用途<select data-bt-kind><option value="first-frame">首帧图生视频</option><option value="reference">图片参考生成</option></select></label><label>画幅<select data-bt-aspect></select></label><label>分辨率<select data-bt-resolution></select></label><label>时长 / 秒<input type="number" min="1" max="15" step="0.5" value="5" data-bt-duration></label><label>Steps<input type="number" min="4" step="1" value="20" data-bt-steps></label></div>
      <footer class="bt-footer"><div class="bt-status" data-bt-status aria-live="polite">演示不调用生成服务，确认交互后再接入真实生成与目录保存。</div></footer>`;
    this.dialog=document.createElement('dialog');this.dialog.className='bt-dialog';this.dialog.setAttribute('aria-label','批量任务详情');document.querySelector('#minimax-plan').append(this.dialog);
    this.text='';this.detailTab='original';
    this.$('[data-bt-name]').addEventListener('input',()=>this.rebuild());
    this.$('[data-bt-images]').onchange=event=>this.importImages([...event.target.files]);
    this.$('[data-bt-text-file]').onchange=event=>{if(event.target.files[0])this.importText(event.target.files[0]);};
    this.$('[data-bt-aspect]').onchange=()=>this.resolutions();
    this.$('[data-bt-drop]').addEventListener('dragover',event=>{event.preventDefault();event.currentTarget.classList.add('bt-dragging');});
    this.$('[data-bt-drop]').addEventListener('dragleave',event=>event.currentTarget.classList.remove('bt-dragging'));
    this.$('[data-bt-drop]').addEventListener('drop',event=>{event.preventDefault();event.currentTarget.classList.remove('bt-dragging');if(!this.running)this.importImages([...event.dataTransfer.files]);});
    this.$('[data-bt-drop]').addEventListener('keydown',event=>{if((event.key==='Enter'||event.key===' ')&&!this.running){event.preventDefault();this.$('[data-bt-images]').click();}});
    this.host.addEventListener('click',event=>this.click(event));
    this.refreshParameters();this.rebuild();
  }
  $(selector){return this.host.querySelector(selector);}
  refreshParameters(){
    const source=this.container.querySelector('.resolution-select');
    this.availableResolutions=[...source.options].map(item=>({value:item.value,label:item.textContent,aspect:item.value.match(/\d+:\d+/)?.[0]||'16:9'}));
    const aspects=[...new Set(this.availableResolutions.map(item=>item.aspect))];
    this.$('[data-bt-aspect]').innerHTML=aspects.map(value=>`<option>${escape(value)}</option>`).join('');
    this.$('[data-bt-aspect]').value=this.container.querySelector('.aspect-select')?.value||'16:9';
    this.resolutions(source.value);
    this.$('[data-bt-duration]').value=this.container.querySelector('.duration-input')?.value||5;
    this.$('[data-bt-steps]').value=this.container.querySelector('.steps-input')?.value||20;
  }
  resolutions(preferred){
    const select=this.$('[data-bt-resolution]'),before=preferred||select.value;
    const items=this.availableResolutions.filter(item=>item.aspect===this.$('[data-bt-aspect]').value);
    select.innerHTML=items.map(item=>`<option value="${escape(item.value)}">${escape(item.label.replace(/ · \d+:\d+/,''))}</option>`).join('');
    if(items.some(item=>item.value===before))select.value=before;
    else select.value=items.find(item=>item.value.startsWith('0.6MP'))?.value||items[0]?.value||'';
  }
  show(){
    this.editor.setEnabled(false);this.active=true;this.host.hidden=false;this.container.classList.add('batch-task-active');this.editor.render();
    this.$('[data-bt-location]').textContent=window.MinimaxBrowser?'保存至当前服务所在电脑 / 服务器':'保存至本机生成目录';
  }
  hide(){this.active=false;this.host.hidden=true;this.container.classList.remove('batch-task-active');this.dialog.close();}
  async importText(file){
    if(file.size>4*1024*1024){this.message('提示词文本超过 4MB，请精简后导入。',true);return;}
    try{this.text=await file.text();this.textName=file.name;this.rebuild();}catch(error){this.message(`读取提示词失败：${error.message}`,true);}
  }
  importImages(files){
    if(this.running)return;
    const accepted=files.filter(file=>file.type.startsWith('image/')||/\.(png|jpe?g|webp|gif|bmp|avif)$/i.test(file.name));
    if(!accepted.length){this.message('请选择 PNG、JPG、WebP 等图片文件。',true);return;}
    accepted.forEach(file=>this.images.push({name:file.name,file,url:URL.createObjectURL(file),id:crypto.randomUUID()}));
    this.$('[data-bt-images]').value='';this.rebuild();
  }
  example(){
    if(this.running)return;
    this.images.forEach(item=>URL.revokeObjectURL(item.url));this.images=[];
    for(let i=1;i<=3;i++){
      const svg=`<svg xmlns="http://www.w3.org/2000/svg" width="240" height="160"><rect width="240" height="160" fill="${['#8b9b83','#a38e77','#8799ab'][i-1]}"/><rect x="88" y="30" width="64" height="90" rx="14" fill="#f0e9db"/><ellipse cx="120" cy="126" rx="55" ry="8" fill="#000" opacity=".12"/><text x="14" y="23" font-family="sans-serif" font-size="15" fill="#fff">DEMO ${String(i).padStart(2,'0')}</text></svg>`;
      const file=new File([svg],`${String(i).padStart(2,'0')}.svg`,{type:'image/svg+xml'});
      this.images.push({file,name:file.name,url:URL.createObjectURL(file),id:crypto.randomUUID()});
    }
    this.$('[data-bt-name]').value='秋日产品短片';this.textName='演示需求.txt';this.text='01\n固定机位，保持杯子外观，一片落叶缓缓落在杯子旁。\n\n02\n镜头缓慢推进，展示香水瓶的玻璃纹理与光影。\n\n03\n平视拍摄，保持主体外观，柔和光影自然变化。';this.rebuild();
  }
  rebuild(){
    if(this.running)return;
    let requirements=[],parseError='';try{requirements=parseBatchRequirements(this.text);}catch(error){parseError=error.message;}
    const matched=matchBatchInputs(this.images,requirements);this.rows=matched.rows;this.phase=0;
    this.errors=[batchNameError(this.$('[data-bt-name]').value),parseError,...matched.errors].filter(Boolean);
    if(!this.rows.length)this.errors.push('请上传图片和带编号的提示词文本');
    this.$('[data-bt-count]').textContent=`${this.images.length} 张`;
    this.$('[data-bt-drop]').innerHTML=this.images.length?this.images.map(item=>`<div class="bt-image"><img src="${escape(item.url)}" alt="${escape(item.name)}"><span>${escape(item.name)}</span><button type="button" data-bt-remove="${item.id}" aria-label="移除 ${escape(item.name)}">×</button></div>`).join(''):'<span class="bt-empty">拖入图片或点击上传<br>01.png 对应 01 需求</span>';
    this.$('[data-bt-text-summary]').textContent=this.text?`${this.textName||'已粘贴文本'} · ${requirements.length} 条需求`:'一份 TXT 包含全部编号需求。格式：01 换行填写需求，再写 02。';
    const text=this.errors.length?this.errors.join('；'):`已匹配 ${this.rows.length} 条，开始后逐条优化并生成。`;
    this.$('[data-bt-validation]').textContent=text;this.$('[data-bt-validation]').classList.toggle('bt-error',this.errors.length>0);
    if(!this.rows.some(row=>row.key===this.selected))this.selected=this.rows[0]?.key;
    this.$('[data-bt-run]').disabled=!!this.errors.length;this.$('[data-bt-run]').textContent='开始演示';this.render();
  }
  render(){
    this.$('[data-bt-rows]').innerHTML=this.rows.map(row=>`<tr data-bt-row="${row.key}" class="${row.key===this.selected?'bt-selected':''}"><td><button type="button" data-bt-select="${row.key}" aria-label="查看 ${row.label} 需求">${escape(row.label)}</button></td><td>${row.image?`<img src="${escape(row.image.url)}" alt=""><span>${escape(row.image.name)}</span>`:'缺少图片'}</td><td><button type="button" data-bt-select="${row.key}">${escape(row.prompt||'缺少需求')}</button></td><td class="${row.errors.length?'bt-error':''}">${escape(row.errors.join('、')||row.status)}</td></tr>`).join('');
    this.$('[data-bt-empty]').hidden=!!this.rows.length;
    this.$('[data-bt-progress]').textContent=`${this.rows.filter(row=>row.status==='已演示').length} / ${this.rows.length} 完成`;
    const row=this.rows.find(row=>row.key===this.selected);
    this.$('[data-bt-selected]').textContent=row?`${row.label} · ${row.image?.name||'缺少图片'}`:'未选择任务';
    this.$('[data-bt-detail]').textContent=row?(this.detailTab==='optimized'?(row.optimized||'执行到本条时，将展示独立优化后的提示词。'):row.prompt):'点击任务查看对应文案。';
  }
  message(text,error=false){const status=this.$('[data-bt-status]');status.textContent=text;status.classList.toggle('bt-error',error);}
  lock(value){
    this.host.querySelectorAll('input,select,[data-bt-add-images],[data-bt-add-text],[data-bt-edit-text],[data-bt-example],[data-bt-remove]').forEach(node=>node.disabled=value);
    this.$('[data-bt-pause]').disabled=!value;this.$('[data-bt-stop]').disabled=!value;
    this.$('[data-bt-drop]').setAttribute('aria-disabled',String(value));
  }
  start(){
    if(this.running)return;this.rebuild();if(this.errors.length)return;
    if(![...this.host.querySelectorAll('.bt-parameters input')].every(input=>input.reportValidity()))return;
    this.running=true;this.paused=false;this.lock(true);this.$('[data-bt-run]').disabled=true;this.$('[data-bt-pause]').textContent='暂停队列';
    this.snapshot={name:this.$('[data-bt-name]').value.trim(),imageMode:this.$('[data-bt-kind]').value,resolution:this.$('[data-bt-resolution]').value,duration:Number(this.$('[data-bt-duration]').value),steps:Number(this.$('[data-bt-steps]').value)};
    this.tick();
  }
  tick(){
    if(!this.running||this.paused)return;
    const row=this.rows[Math.floor(this.phase/3)],stage=this.phase%3;
    if(!row){this.running=false;this.lock(false);this.message('演示完成：归档规则已就绪。真实视频和文件保存将在确认后接入。');this.$('[data-bt-run]').textContent='重新演示';this.$('[data-bt-run]').disabled=false;return;}
    this.selected=row.key;
    if(stage===0){row.status='优化提示词';this.detailTab='original';this.message(`演示 ${row.label}：结合 ${row.image.name} 独立优化需求。`);}
    else if(stage===1){row.optimized=`【演示优化结果】以 ${row.image.name} 为视觉依据。${row.prompt} 保持主体一致，动作自然连贯，不添加需求之外的镜头变化。`;row.status='生成视频';this.detailTab='optimized';this.message(`演示 ${row.label}：使用统一参数生成视频（模拟）。`);}
    else {row.status='已演示';this.message(`演示 ${row.label}：图片、视频和提示词将按编号归档，继续下一条。`);}
    this.phase++;this.syncTabs();this.render();this.timer=setTimeout(()=>this.tick(),1000);
  }
  syncTabs(){this.host.querySelectorAll('[data-bt-tab]').forEach(button=>button.setAttribute('aria-selected',String(button.dataset.btTab===this.detailTab)));this.$('[data-bt-detail]').setAttribute('aria-labelledby',this.detailTab==='original'?'bt-original-tab':'bt-optimized-tab');}
  openText(){
    this.dialog.setAttribute('aria-label','编辑批量需求文本');this.dialog.innerHTML='<div class="bt-dialog-head"><strong>提示词需求文本</strong><button type="button" data-close aria-label="关闭">×</button></div><p>按编号分段：01 换行填写需求，02 换行填写下一条需求。</p><textarea aria-label="批量需求文本" spellcheck="false"></textarea><div class="bt-dialog-actions"><button type="button" data-close>取消</button><button type="button" data-save>保存并匹配</button></div>';
    this.dialog.querySelector('textarea').value=this.text;this.dialog.querySelector('[data-save]').onclick=()=>{this.text=this.dialog.querySelector('textarea').value;this.textName='已编辑需求';this.rebuild();this.dialog.close();};this.bindDialog();
  }
  openArchive(){
    const name=this.$('[data-bt-name]').value.trim()||'批次名称';
    this.dialog.setAttribute('aria-label','批次归档方案');this.dialog.innerHTML=`<div class="bt-dialog-head"><strong>批次归档方案</strong><button type="button" data-close aria-label="关闭">×</button></div><p>每条完成即保存，全部完成后汇总。本轮仅演示目录规则。</p><pre></pre><div class="bt-dialog-actions"><button type="button" data-close>返回批量任务</button></div>`;
    this.dialog.querySelector('pre').textContent=`批量任务/\n└─ ${name}/\n   ├─ 图片/\n${this.rows.map(row=>`   │  └─ ${row.image?.name||row.label+'（缺少图片）'}`).join('\n')}\n   ├─ 视频/（01.mp4、02.mp4…）\n   ├─ 提示词/\n   │  ├─ 需求原文.txt\n   │  ├─ 01-原始需求.txt\n   │  └─ 01-优化提示词.txt（其余同样按编号保存）\n   └─ 批次信息.json（统一参数、逐条状态、文件对应关系）`;
    this.bindDialog();
  }
  bindDialog(){this.dialog.querySelectorAll('[data-close]').forEach(button=>button.onclick=()=>this.dialog.close());if(!this.dialog.open)this.dialog.showModal();}
  click(event){
    const button=event.target.closest('button');
    if(button?.hasAttribute('data-bt-example'))this.example();
    else if(button?.hasAttribute('data-bt-archive'))this.openArchive();
    else if(button?.hasAttribute('data-bt-add-images'))this.$('[data-bt-images]').click();
    else if(button?.hasAttribute('data-bt-add-text'))this.$('[data-bt-text-file]').click();
    else if(button?.hasAttribute('data-bt-edit-text'))this.openText();
    else if(button?.hasAttribute('data-bt-run'))this.start();
    else if(button?.hasAttribute('data-bt-pause')){this.paused=!this.paused;button.textContent=this.paused?'继续队列':'暂停队列';clearTimeout(this.timer);if(this.paused)this.message('队列已暂停，继续时从当前进度恢复。');else this.tick();}
    else if(button?.hasAttribute('data-bt-stop')){clearTimeout(this.timer);this.running=false;this.paused=false;this.lock(false);this.$('[data-bt-run]').disabled=false;this.$('[data-bt-run]').textContent='重新演示';this.message('演示已停止，已完成的条目和文案仍可查看。');}
    else if(button?.dataset.btSelect){this.selected=button.dataset.btSelect;this.render();}
    else if(button?.dataset.btTab){this.detailTab=button.dataset.btTab;this.syncTabs();this.render();}
    else if(button?.dataset.btRemove&&!this.running){const index=this.images.findIndex(item=>item.id===button.dataset.btRemove);if(index>=0){URL.revokeObjectURL(this.images[index].url);this.images.splice(index,1);this.rebuild();}}
    else if(!button&&event.target.closest('[data-bt-drop]')&&!this.running)this.$('[data-bt-images]').click();
  }
}
