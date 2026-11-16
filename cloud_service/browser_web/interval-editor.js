// 视频创作和克隆中心共用的分段草稿与交互。生成入口在演示阶段展示冻结的执行方案。
import {enhanceReferenceInput,referenceEntries,referenceName,assetManifest,normalizeUserReferences,remapReferences} from './references.js';
import {intervalExecutionPlan,intervalHasEdit} from './interval-plan.js';
import {IntervalBatchClient} from './interval-submission.js';
import {detectVideoShots,shotIntervals,sourceFrameStep,sourceFrameCache} from './shot-detection.js';
import {timelineLayout,timelineScaleAt,zoomTimeline,timelinePointerTime,timelineTicks} from './interval-timeline.js';
import {BatchTasksPanel} from './batch-tasks.js';
const FPS = 24;
const snap = value => Math.round(Number(value) * FPS) / FPS;
const time = value => Number.isFinite(value) ? value.toFixed(2) : '—';
const escape = value => String(value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const id = () => crypto.randomUUID();
export function isIntervalPlaybackKey(event){
  if((event.code!=='Space'&&event.key!==' ')||event.altKey||event.ctrlKey||event.metaKey||event.isComposing)return false;
  const field=event.target?.closest?.('input,textarea,select,[contenteditable]');
  if(!field)return true;
  return !field.isContentEditable&&field.tagName!=='TEXTAREA'&&!(field.tagName==='INPUT'&&['text','search','email','url','tel','password'].includes(field.type));
}
const INTERVAL_COLORS = ['#79c99e','#e8bd72','#80b8f3','#e99cba','#b6a1ef','#70cbd0','#eda070','#b3cb7c'];
export const intervalColor = index => INTERVAL_COLORS[index] || `hsl(${Math.round(index * 137.508) % 360} 65% 68%)`;
export function assignIntervalColors(segments) {
  const used = new Set();
  for (const segment of segments) {
    if (!Number.isSafeInteger(segment.colorIndex) || segment.colorIndex < 0 || used.has(segment.colorIndex)) {
      let next = 0;while (used.has(next)) next++;
      segment.colorIndex = next;
    }
    used.add(segment.colorIndex);
  }
  return segments;
}

// 草稿和素材异步恢复时保留引用身份；只在 ID 或唯一文件签名一致时恢复绑定。
export function reconcileIntervalReferences(segments, previous, current) {
  const fingerprint=item=>item.assetId?`asset:${item.assetId}`:Number.isFinite(item.file?.size)&&Number.isFinite(item.file?.lastModified)?JSON.stringify([item.file.name,item.file.size,item.file.lastModified]):null;
  const match=old=>current.find(item=>item.id===old.id)||(()=>{
    const key=fingerprint(old),matches=key?current.filter(item=>fingerprint(item)===key):current.filter(item=>item.tag.split(' ')[0]===old.tag.split(' ')[0]&&item.file.name===old.file.name);
    return matches.length===1?matches[0]:null;
  })();
  for(const segment of segments){
    const missing=new Map((segment.missing_references||[]).map(item=>[item.id,item]));
    const mapping=new Map();
    for(const old of [...previous,...missing.values()]){
      const next=match(old);
      if(next){mapping.set(old.id,next);missing.delete(old.id);}
      else if(segment.refs.includes(old.id))missing.set(old.id,{id:old.id,tag:old.tag,assetId:old.assetId,file:{name:old.file.name,size:old.file.size,lastModified:old.file.lastModified}});
    }
    segment.refs=[...new Set(segment.refs.map(key=>mapping.get(key)?.id||key))];
    const mapped=current.concat(previous.filter(old=>mapping.has(old.id)).map(old=>({...mapping.get(old.id),id:old.id})));
    for(const field of ['instruction','target']){
      let text=remapReferences(segment[field],previous,mapped);
      for(const old of segment.missing_references||[]){
        const next=mapping.get(old.id);
        if(next)text=text.split(`[已移除素材：${old.file.name}]`).join(next.tag);
      }
      // 兼容旧草稿：旧实现已丢弃 ID 历史，仅对唯一同名图片恢复已明确标记的引用。
      const recovered=[];
      text=text.replace(/\[已移除素材：([^\]]+)\]/g,(token,name)=>{
        if([...missing.values()].some(item=>item.file.name===name))return token;
        const candidates=current.filter(item=>item.tag.startsWith('<Picture ')&&item.file.name===name);
        if(candidates.length!==1)return token;
        recovered.push(candidates[0].id);return candidates[0].tag;
      });
      if(recovered.length){
        const unknown=segment.refs.filter(key=>!current.some(item=>item.id===key));
        if(!text.includes('[已移除素材：')&&unknown.length===new Set(recovered).size)segment.refs=segment.refs.filter(key=>!unknown.includes(key));
        segment.refs=[...new Set([...segment.refs,...recovered])];
        for(const key of unknown)if(!segment.refs.includes(key))missing.delete(key);
      }
      segment[field]=text;
    }
    segment.missing_references=[...missing.values()];
  }
  return segments;
}

export function bindIntervalReference(segment, key, entries) {
  const entry=entries.find(item=>item.id===key),ids=new Set(entries.map(item=>item.id));
  const missing=segment.refs.filter(ref=>!ids.has(ref));
  const tokens=[...new Set([segment.instruction,segment.target].flatMap(text=>text.match(/\[已移除素材：[^\]]+\]/g)||[]))];
  // 用户明确重新选择一张图片时，替换本段唯一失效引用；多个失效引用仍需逐一编辑。
  if(entry&&missing.length===1&&tokens.length===1){
    for(const field of ['instruction','target'])segment[field]=segment[field].split(tokens[0]).join(entry.tag);
    segment.refs=segment.refs.filter(ref=>ref!==missing[0]);
    segment.missing_references=(segment.missing_references||[]).filter(item=>item.id!==missing[0]);
  }
  segment.refs=[...new Set([...segment.refs,key])];
}

export function intervalErrors(segments, context, output = 'full') {
  const errors = [];
  const materials = new Set(context.materials.map(item => item.id));
  for (const segment of segments) {
    const prefix = `${segment.name} 段`;
    if (![segment.start,segment.end].every(Number.isFinite) || segment.start < 0 || segment.end > context.duration + 1e-6 || segment.end <= segment.start)
      errors.push(`${prefix}超出时间轴范围，请输入有效的起止时间。`);
    else if (intervalHasEdit(segment)&&segment.end - segment.start < 1/FPS - 1e-6)
      errors.push(`${prefix}短于当前 H3 的 1/24 秒生成帧，请扩大编辑范围或保留原片；源镜头边界仍保留。`);
    if(!intervalHasEdit(segment))continue;
    if (!segment.target.trim() || !segment.instruction.trim()) errors.push(`${prefix}请填写作用对象与要求。`);
    if (segment.refs.some(ref => !materials.has(ref))) errors.push(`${prefix}引用的图片已移除，请重新绑定。`);
    if (segment.operation !== '自定义' && !segment.refs.length) errors.push(`${prefix}请选择参考图片。`);
    if(context.referenceManifest){
      try{
        if(segment.instruction.includes('[已移除素材：'))throw new Error('要求中包含已移除素材，请删除失效引用或重新选择。');
        const normalized=normalizeUserReferences(segment.instruction,context.referenceManifest);
        for(const binding of normalized.bindings){
          if(binding.kind==='Picture'&&segment.instruction.includes(binding.tag)&&!segment.refs.includes(binding.assetId))
            errors.push(`${prefix}的 ${binding.tag} 尚未绑定，请勾选对应图片或删除该引用。`);
        }
      }catch(error){errors.push(`${prefix}：${error.message}`);}
    }
  }
  for (let a = 0; a < segments.length; a++) for (let b = a + 1; b < segments.length; b++)
    if (segments[a].start < segments[b].end && segments[b].start < segments[a].end)
      errors.push(`${segments[a].name} 段与 ${segments[b].name} 段重叠，请调整时间。`);
  if (!segments.length) errors.push('请添加至少一个区间。');
  else if(!segments.some(intervalHasEdit))errors.push('区间已就绪，请填写需要修改区间的本段要求；其余区间保留原片。');
  if (!context.duration) errors.push('请先导入源视频，或设置创作总时长。');
  const used = segments.filter(intervalHasEdit).reduce((sum,s) => sum + Math.max(0,s.end-s.start),0);
  if (!context.sourceId && output === 'full' && used < context.duration - 1e-6 && !context.globalPrompt.trim())
    errors.push('空白时段需要全局创作需求，请在“全局需求”中补充描述。');
  return errors;
}

export function intervalPlan(segments, context, output = 'full') {
  const ordered = structuredClone(segments).filter(intervalHasEdit).sort((a,b) => a.start-b.start);
  const parts = []; let cursor = 0;
  for (const segment of ordered) {
    if (output === 'full' && cursor < segment.start) parts.push({start:cursor,end:segment.start,kind:context.sourceId?'preserve':'global',instruction:context.globalPrompt});
    const reference=context.referenceManifest?normalizeUserReferences(segment.instruction,context.referenceManifest):null;
    parts.push({...segment,kind:'edit',start_frame:Math.round(segment.start*FPS),end_frame:Math.round(segment.end*FPS),
      ...(reference?{compiled_instruction:reference.text,reference_bindings:reference.bindings}:{})});
    cursor = segment.end;
  }
  if (output === 'full' && cursor < context.duration) parts.push({start:cursor,end:context.duration,kind:context.sourceId?'preserve':'global',instruction:context.globalPrompt});
  return {schema:'studio.intervals/v1',source_id:context.sourceId || null,duration:output==='full'?context.duration:ordered.reduce((n,s)=>n+s.end-s.start,0),fps:FPS,output,parts,
    execution:intervalExecutionPlan(ordered,context.duration)};
}

export class IntervalEditor {
  enabled = false;
  segments = [];
  selected = null;
  output = 'full';
  viewState={scale:'auto',start:0};
  context = {duration:0,sourceId:null,sourceKey:'',materials:[],globalPrompt:''};
  constructor(container, options) {
    this.options = options;
    try {this.modePreference=localStorage.getItem(`minimax.editor-mode.v1.${options.scope}`);}catch {this.modePreference=null;}
    this.enabled=this.modePreference==='advanced';
    this.host = document.createElement('section');
    this.host.className = 'interval-editor';
    this.host.setAttribute('aria-label','分段编辑');
    container.append(this.host);
    if (!document.querySelector('link[data-interval-style]')) {
      const link = document.createElement('link');link.rel = 'stylesheet';link.href = new URL('./interval-editor.css',import.meta.url).href;link.dataset.intervalStyle = '';
      document.head.append(link);
    }
    this.host.innerHTML = `<div class="ie-head"><strong>分段编辑</strong><span class="ie-subtitle" data-ie-source></span><span class="ie-head-hint">各段独立设置 · 区间外保留原片</span></div>
      <div class="ie-body" hidden><div class="ie-overview"><div class="ie-toolbar"><strong>时间轴</strong><span data-ie-position>0.00 秒</span><button type="button" data-ie-play>播放本段</button><button type="button" data-ie-add>＋ 添加区间</button></div><div class="ie-ticks"></div><div class="ie-track" aria-label="分段时间轴"></div><div class="ie-track-hint"><span class="ie-mouse-hint">拖动边缘调整，方向键逐帧微调</span><span class="ie-touch-hint">点击区间后输入起止时间</span><span data-ie-gap></span></div><div class="ie-list" aria-label="编辑区间列表"></div><div class="ie-bottom"><button type="button" data-ie-copy>复制设置</button><button type="button" data-ie-delete>删除本段</button><label>输出<select data-ie-output><option value="full">完整视频</option><option value="selected">仅所选片段</option></select></label><button type="button" class="ie-primary" data-ie-plan>预览执行方案</button></div><p class="ie-error" data-ie-errors role="alert" hidden></p><p class="ie-status" data-ie-status aria-live="polite"></p></div>
      <div class="ie-detail"><div class="ie-detail-head"><strong data-ie-title>区间设置</strong><span>修改仅作用于当前区间</span></div><div class="ie-fields"><label>开始 / 秒<input type="number" min="0" step="0.0416666667" data-ie-start /></label><label>结束 / 秒<input type="number" min="0" step="0.0416666667" data-ie-end /></label><label>本段操作<select data-ie-operation><option value="人物">替换人物</option><option value="服装">替换服装</option><option value="背景">替换背景</option><option value="自定义">自定义创作</option></select></label><label>作用对象<input type="text" data-ie-target placeholder="例如：前景人物" /></label></div><div class="ie-material-row"><span>参考素材</span><div class="ie-materials"></div></div><label class="ie-prompt-label">本段要求<textarea data-ie-instruction placeholder="描述本段克隆、替换和保留的内容"></textarea></label><div class="ie-preserve"><span>希望保留</span>${['动作','镜头','构图'].map(value=>`<label><input type="checkbox" value="${value}" data-ie-preserve />${value}</label>`).join('')}<span class="ie-preserve-note">精确局部保留需另选区域</span></div></div></div>`;
    this.$('.ie-fields').append(this.$('.ie-material-row'));
    this.detectButton=document.createElement('button');this.detectButton.type='button';this.detectButton.dataset.ieDetectShots='';
    this.detectButton.onclick=()=>this.shotRun?this.cancelShotDetection():this.detectShots();
    this.$('[data-ie-play]').after(this.detectButton);
    this.shotMode=document.createElement('select');this.shotMode.dataset.ieShotMode='';this.shotMode.setAttribute('aria-label','镜头检测方式');
    this.shotMode.innerHTML='<option value="fast">快速</option><option value="precise">精准 · TransNet V2</option>';
    this.shotMode.title='两档均按原片逐帧读取；精准档首次下载约 41 MiB 依赖并本机缓存，推理较慢，不上传视频';
    try{this.shotMode.value=localStorage.getItem('minimax.shot-mode.v1')==='precise'?'precise':'fast';}catch{}
    this.shotMode.onchange=()=>{try{localStorage.setItem('minimax.shot-mode.v1',this.shotMode.value);}catch{}};
    this.detectButton.after(this.shotMode);
    this.shotProgress=document.createElement('span');this.shotProgress.className='ie-shot-progress';this.shotProgress.setAttribute('aria-live','polite');
    this.undoShotsButton=document.createElement('button');this.undoShotsButton.type='button';this.undoShotsButton.dataset.ieUndoShots='';this.undoShotsButton.textContent='撤销自动分段';this.undoShotsButton.onclick=()=>this.undoShotDetection();
    this.shotMode.after(this.shotProgress,this.undoShotsButton);
    this.timelineScroll=document.createElement('div');this.timelineScroll.className='ie-timeline-scroll';this.timelineScroll.tabIndex=0;this.timelineScroll.setAttribute('aria-label','可缩放时间轴');this.timelineScroll.title='Alt + 滚轮缩放时间轴，Shift + 滚轮横向浏览';
    this.timelineCanvas=document.createElement('div');this.timelineCanvas.className='ie-timeline-canvas';
    this.$('.ie-ticks').before(this.timelineScroll);this.timelineScroll.append(this.timelineCanvas);
    this.timelineCanvas.append(this.$('.ie-ticks'),this.$('.ie-track'));
    this.timelineScroll.id=`ie-${options.scope}-timeline`;
    this.scrollbar=document.createElement('div');this.scrollbar.className='ie-scrollbar';
    this.scrollbar.innerHTML=`<div class="ie-scrollbar-thumb" tabindex="0" role="scrollbar" aria-label="时间轴横向滚动" aria-orientation="horizontal" aria-controls="${this.timelineScroll.id}" aria-valuemin="0"></div>`;
    this.timelineScroll.after(this.scrollbar);
    const scrollThumb=this.scrollbar.firstElementChild;
    const scrollToPointer=(x,offset)=>{
      const width=this.scrollbar.clientWidth,thumbWidth=scrollThumb.getBoundingClientRect().width,travel=width-thumbWidth;
      if(travel<=0)return;
      this.timelineScroll.scrollLeft=Math.max(0,Math.min(travel,x-this.scrollbar.getBoundingClientRect().left-offset))/travel*(this.timelineScroll.scrollWidth-this.timelineScroll.clientWidth);
      this.renderScrollbar();
    };
    this.scrollbar.onpointerdown=event=>{
      if(event.button!==0)return;event.preventDefault();
      const thumb=scrollThumb.getBoundingClientRect();
      if(event.target!==scrollThumb){scrollToPointer(event.clientX,thumb.width/2);return;}
      this.scrollbarDrag=event.clientX-thumb.left;scrollThumb.setPointerCapture(event.pointerId);
    };
    this.scrollbar.onpointermove=event=>{if(this.scrollbarDrag!==undefined)scrollToPointer(event.clientX,this.scrollbarDrag);};
    this.scrollbar.onpointerup=this.scrollbar.onpointercancel=()=>{this.scrollbarDrag=undefined;};
    scrollThumb.onkeydown=event=>{
      if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
      event.preventDefault();event.stopPropagation();
      this.timelineScroll.scrollLeft=event.key==='Home'?0:event.key==='End'?this.timelineScroll.scrollWidth:this.timelineScroll.scrollLeft+(event.key==='ArrowRight'?1:-1)*this.timelineScroll.clientWidth*.25;
    };
    this.zoomControls=document.createElement('div');this.zoomControls.className='ie-zoom-controls';
    this.zoomControls.innerHTML='<span>缩放</span><button type="button" data-ie-zoom-out aria-label="缩小时间轴">−</button><input type="range" min="0" max="100" step="1" value="0" data-ie-zoom aria-label="时间轴缩放"><button type="button" data-ie-zoom-in aria-label="放大时间轴">＋</button><span data-ie-zoom-label></span><button type="button" data-ie-zoom-fit>全片</button><button type="button" data-ie-locate>定位本段</button>';
    this.$('.ie-track-hint').prepend(this.zoomControls);
    this.$('.ie-mouse-hint').hidden=true;this.$('.ie-touch-hint').hidden=true;
    this.$('.ie-track').title='拖动边缘调整时间，方向键逐帧微调；Ctrl + 滚轮缩放，Shift + 滚轮横向浏览';
    this.zoomControls.onclick=event=>{
      if(event.target.closest('[data-ie-zoom-in]'))this.setTimelineZoom(this.timelineGeometry.pixelsPerSecond*1.5);
      if(event.target.closest('[data-ie-zoom-out]'))this.setTimelineZoom(this.timelineGeometry.pixelsPerSecond/1.5);
      if(event.target.closest('[data-ie-zoom-fit]')){this.viewState={scale:'fit',start:0};this.renderTimelineView();this.persist();}
      if(event.target.closest('[data-ie-locate]'))this.locateSelection(true);
    };
    this.$('[data-ie-zoom]').oninput=event=>this.setTimelineZoom(timelineScaleAt(this.timelineGeometry,Number(event.target.value)));
    this.timelineScroll.addEventListener('scroll',()=>{
      if(!this.timelineGeometry||!this.timelineScroll.clientWidth||!this.context.duration)return;
      this.viewState.start=this.timelineScroll.scrollLeft/this.timelineGeometry.pixelsPerSecond;
      this.timelineGeometry=timelineLayout(this.context.duration,this.timelineScroll.clientWidth,this.viewState);this.renderTimelineTicks();this.renderScrollbar();
      clearTimeout(this.viewSaveTimer);this.viewSaveTimer=setTimeout(()=>this.persist(),160);
    });
    this.timelineScroll.addEventListener('wheel',event=>{
      if((event.altKey||event.ctrlKey)&&this.timelineGeometry){event.preventDefault();this.setTimelineZoom(this.timelineGeometry.pixelsPerSecond*Math.exp(-event.deltaY*.002),event.clientX-this.timelineScroll.getBoundingClientRect().left);}
      else if(event.shiftKey){event.preventDefault();this.timelineScroll.scrollLeft+=event.deltaY||event.deltaX;}
    },{passive:false});
    if(globalThis.ResizeObserver){this.timelineResize=new ResizeObserver(()=>{cancelAnimationFrame(this.viewResizeFrame);this.viewResizeFrame=requestAnimationFrame(()=>this.renderTimelineView());});this.timelineResize.observe(this.timelineScroll);}
    this.$('.ie-detail-head').insertAdjacentHTML('beforeend','<label class="ie-edit-toggle"><input type="checkbox" data-ie-edit-enabled>编辑本段</label>');
    this.toolbar = document.createElement('div');this.toolbar.className='ie-page-toolbar';this.toolbar.dataset.ieScope=options.scope;
    this.toolbar.innerHTML='<span>编辑模式</span><div class="ie-mode" aria-label="编辑模式"><button type="button" data-ie-mode="single" aria-pressed="true">简洁</button><button type="button" data-ie-mode="segments" aria-pressed="false">进阶编辑</button></div>';
    this.batchButton=document.createElement('button');this.batchButton.type='button';this.batchButton.className='ie-recent-batch';this.batchButton.textContent='分段任务';this.batchButton.hidden=true;
    this.batchButton.onclick=()=>this.openBatchStatus();this.toolbar.prepend(this.batchButton);
    const toolbarParent=options.modeContainer || container.parentElement;
    toolbarParent.insertBefore(this.toolbar,options.modeBefore || null);
    this.toolbar.addEventListener('click',event=>{const button=event.target.closest('[data-ie-mode]');if(button?.dataset.ieMode==='batch')this.batchDemo.show();else if(button)this.setEnabled(button.dataset.ieMode==='segments');});
    this.assetsPanel=options.assetsPanel;
    this.parametersPanel=options.parametersPanel;
    if(this.parametersPanel){
      this.parametersAnchor=document.createComment('generation-parameters-original-position');this.parametersPanel.before(this.parametersAnchor);
      this.parametersDock=document.createElement('div');this.parametersDock.className='ie-parameters-dock';this.parametersDock.setAttribute('aria-label','全片生成参数');
      this.$('.ie-bottom').prepend(this.parametersDock);
    }
    this.assetsDock=document.createElement('div');this.assetsDock.className='ie-assets-dock';this.assetsDock.setAttribute('aria-label','参考素材池');
    this.taskPanel=options.taskPanel;
    this.sidePanel=document.createElement('section');this.sidePanel.className='ie-side-tabs';this.sidePanel.setAttribute('aria-label','创作素材与任务');
    const prefix=`ie-${options.scope}`;
    this.sidePanel.innerHTML=`<div class="ie-side-tabbar" role="tablist" aria-label="素材和任务"><button type="button" role="tab" id="${prefix}-assets-tab" aria-controls="${prefix}-assets-pane" data-ie-panel="assets">参考素材</button><button type="button" role="tab" id="${prefix}-tasks-tab" aria-controls="${prefix}-tasks-pane" data-ie-panel="tasks">生成任务</button></div>`;
    this.assetsDock.id=`${prefix}-assets-pane`;this.assetsDock.setAttribute('role','tabpanel');this.assetsDock.setAttribute('aria-labelledby',`${prefix}-assets-tab`);
    this.tasksDock=document.createElement('div');this.tasksDock.className='ie-tasks-dock';this.tasksDock.id=`${prefix}-tasks-pane`;this.tasksDock.setAttribute('role','tabpanel');this.tasksDock.setAttribute('aria-labelledby',`${prefix}-tasks-tab`);
    this.sidePanel.append(this.assetsDock,this.tasksDock);container.insertBefore(this.sidePanel,this.host);
    this.activePanel='assets';
    try{if(localStorage.getItem(`minimax.editor-panel.v1.${options.scope}`)==='tasks')this.activePanel='tasks';}catch{}
    this.sidePanel.querySelector('.ie-side-tabbar').addEventListener('click',event=>{const button=event.target.closest('[data-ie-panel]');if(button)this.setPanel(button.dataset.iePanel,true);});
    this.sidePanel.querySelector('.ie-side-tabbar').addEventListener('keydown',event=>{
      if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
      event.preventDefault();const panel=event.key==='Home'?'assets':event.key==='End'?'tasks':this.activePanel==='assets'?'tasks':'assets';
      this.setPanel(panel,true);this.sidePanel.querySelector(`[data-ie-panel="${panel}"]`).focus();
    });
    if(this.assetsPanel){
      this.assetsAnchor=document.createComment('reference-assets-original-position');this.assetsPanel.before(this.assetsAnchor);
      this.assetsHeading=this.assetsPanel.querySelector('h2');this.assetsHeadingText=this.assetsHeading?.textContent;
    }
    if(this.taskPanel){this.tasksAnchor=document.createComment('generation-tasks-original-position');this.taskPanel.before(this.tasksAnchor);}
    this.dialog = document.createElement('dialog');this.dialog.className = 'interval-plan-dialog ie-generation-dialog';
    this.dialog.setAttribute('aria-label','分段执行方案');
    document.body.append(this.dialog);
    this.shotDialog=document.createElement('dialog');this.shotDialog.className='interval-plan-dialog ie-shot-dialog';this.shotDialog.setAttribute('aria-label','镜头探测结果');document.body.append(this.shotDialog);
    this.dialog.addEventListener('close',()=>this.dialog.querySelectorAll('.ie-batch-status video').forEach(media=>media.pause()));
    const instruction=this.$('[data-ie-instruction]');
    instruction.id=`ie-${options.scope}-instruction`;instruction.setAttribute('aria-label','本段要求');
    instruction.placeholder='描述本段克隆、替换和保留的内容，输入 @ 调用素材';
    this.$('.ie-prompt-label').firstChild.textContent='本段要求 · 输入 @ 调用素材';
    this.referenceMenu=enhanceReferenceInput(instruction,()=>this.references());
    this.bind();
    window.addEventListener('keydown',event=>this.handlePlaybackKey(event),true);
    this.sync();
    if(options.scope==='video')this.batchDemo=new BatchTasksPanel(this,container);
    try{if(localStorage.getItem(`minimax.interval-receipt.${options.scope}`)||localStorage.getItem(`minimax.interval-queue.${options.scope}`))this.ensureBatchClient();}catch{}
  }
  $ = selector => this.host.querySelector(selector);
  all = selector => [...this.host.querySelectorAll(selector)];
  current() { return this.segments.find(segment => segment.id === this.selected); }
  ensureBatchClient() {
    this.batchButton.hidden=false;
    return this.batchClient ||= new IntervalBatchClient(this.options.scope,client=>this.renderBatchStatus(client),this.options.getBatchEndpoint);
  }
  openBatchStatus() {
    const client=this.ensureBatchClient();
    this.dialog.dataset.generationKind='interval';
    this.dialog.innerHTML='<div class="ie-dialog-head"><h2>分段任务</h2><button type="button" data-ie-close aria-label="关闭">×</button></div><div class="ie-batch-status" aria-live="polite"></div><div class="ie-dialog-foot"><span>已提交任务独立于当前编辑草稿</span><button type="button" data-ie-close>返回编辑</button></div>';
    this.dialog.querySelectorAll('[data-ie-close]').forEach(button=>button.onclick=()=>this.dialog.close());
    this.renderBatchStatus(client);if(!this.dialog.open)this.dialog.showModal();client.poll().catch(error=>{client.error=error.message;this.renderBatchStatus(client);});
  }
  references() {
    const items=this.options.getReferences?.() || [
      ...(this.context.sourceId?[{id:`interval-source:${this.context.sourceKey}`,video:true,file:{name:this.context.sourceName},previewUrl:this.context.sourceUrl}]:[]),
      ...this.context.materials.map(item=>({...item,file:item.file||{name:item.name}})),
    ];
    return referenceEntries(items.map(item=>{
      const material=this.context.materials.find(material=>material.id===item.id);
      return {...item,file:material?.file||item.file,assetId:material?.assetId||item.assetId};
    }));
  }
  referenceContext() {return {...this.context,referenceManifest:assetManifest('references',this.references())};}
  displayReferences(text) {
    const entries=new Map(this.references().map(item=>[item.tag,referenceName(item)]));
    return text.replace(/<(Picture|Video|Audio)\s+(\d+)>/g,(_,kind,number)=>entries.get(`<${kind} ${number}>`) || `<${kind} ${number}>`);
  }
  refreshReferenceAssets(sourceChanged) {
    const entries=this.references(),previous=this.previousReferences || [];
    const signature=rows=>JSON.stringify(rows.map(item=>[item.id,item.tag,item.file.name]));
    let edited=false;
    if(signature(previous)!==signature(entries)||this.segments.some(segment=>segment.instruction.includes('[已移除素材：'))){
      const segments=[...this.segments,...(this.shotUndo?.segments||[])],before=JSON.stringify(segments);
      reconcileIntervalReferences(segments,previous,entries);edited=before!==JSON.stringify(segments);
      this.referenceMenu?.close();this.referenceMenu?.closePreview?.();
    }
    this.previousReferences=entries;
    if(edited)this.persist();
  }
  setPanel(panel,persist=false) {
    this.activePanel=panel==='tasks'?'tasks':'assets';
    this.assetsDock.hidden=this.activePanel!=='assets';this.tasksDock.hidden=this.activePanel!=='tasks';
    this.sidePanel.querySelectorAll('[data-ie-panel]').forEach(button=>button.setAttribute('aria-selected',String(button.dataset.iePanel===this.activePanel)));
    if(persist)try{localStorage.setItem(`minimax.editor-panel.v1.${this.options.scope}`,this.activePanel);}catch{}
  }
  moveAssets() {
    if(this.parametersPanel){
      if(this.enabled&&this.parametersPanel.parentElement!==this.parametersDock)this.parametersDock.append(this.parametersPanel);
      if(!this.enabled&&this.parametersPanel.parentElement===this.parametersDock)this.parametersAnchor.after(this.parametersPanel);
    }
    if(!this.assetsPanel)return;
    if(this.enabled&&this.assetsPanel.parentElement!==this.assetsDock)this.assetsDock.append(this.assetsPanel);
    if(!this.enabled&&this.assetsPanel.parentElement===this.assetsDock)this.assetsAnchor.after(this.assetsPanel);
    if(this.assetsHeading)this.assetsHeading.textContent=this.enabled?'参考素材':this.assetsHeadingText;
    if(this.taskPanel){
      if(this.enabled&&this.taskPanel.parentElement!==this.tasksDock)this.tasksDock.append(this.taskPanel);
      if(!this.enabled&&this.taskPanel.parentElement===this.tasksDock)this.tasksAnchor.after(this.taskPanel);
    }
    this.sidePanel.hidden=!this.enabled;this.setPanel(this.activePanel);
  }
  highlightAssets() {
    const current=this.current();
    this.assetsPanel?.querySelectorAll('[data-material-id],[data-asset-id]').forEach(card=>{
      const key=card.dataset.materialId||card.dataset.assetId;
      const image=this.context.materials.some(item=>item.id===key);
      const bound=this.enabled&&image&&!!current?.refs.includes(key);
      card.classList.toggle('ie-bound-asset',bound);
      card.style.setProperty('--ie-segment-color',current?intervalColor(current.colorIndex):'var(--ie-green)');
      const caption=card.querySelector('.material-reference,.asset-caption');
      if(caption){if(this.enabled&&image)caption.setAttribute('aria-pressed',String(bound));else caption.removeAttribute('aria-pressed');}
    });
  }
  operation(value) { return value === '自定义' ? '自定义创作' : `${this.context.sourceId?'替换':'设定'}${value}`; }
  storageKey() { return `minimax.intervals.v1.${this.options.scope}.${this.context.sourceKey || 'new'}`; }
  persist() {
    try { localStorage.setItem(this.storageKey(),JSON.stringify({version:1,enabled:this.enabled,segments:this.segments,selected:this.selected,output:this.output,shotUndo:this.shotUndo,timelineView:this.viewState,sourceClock:this.sourceClock,
      references:(this.previousReferences || []).map(item=>({id:item.id,tag:item.tag,assetId:item.assetId,file:{name:item.file.name,size:item.file.size,lastModified:item.file.lastModified}}))})); }
    catch { this.status('浏览器未能保存草稿，请暂时保留当前页面。'); }
  }
  restore() {
    try {
      const saved = JSON.parse(localStorage.getItem(this.storageKey()) || 'null');
      if (!saved || saved.version!==1 || !Array.isArray(saved.segments) || !saved.segments.every(s=>typeof s.id==='string'&&typeof s.name==='string'&&typeof s.target==='string'&&typeof s.instruction==='string'&&Array.isArray(s.refs)&&Array.isArray(s.preserve)&&Number.isFinite(s.start)&&Number.isFinite(s.end))) return false;
      this.segments = saved.segments;this.selected = saved.selected;this.enabled = this.modePreference ? this.modePreference==='advanced' : saved.enabled === true;this.output = saved.output==='selected'?'selected':'full';
      if(saved.sourceClock&&Number.isFinite(saved.sourceClock.fps)&&saved.sourceClock.fps>0)this.sourceClock=saved.sourceClock;
      if(saved.timelineView&&Number.isFinite(saved.timelineView.start)&&saved.timelineView.start>=0&&(['auto','fit'].includes(saved.timelineView.scale)||Number.isFinite(saved.timelineView.scale)&&saved.timelineView.scale>0))this.viewState={...saved.timelineView};
      this.shotUndo=saved.shotUndo?.sourceKey===this.context.sourceKey&&Array.isArray(saved.shotUndo.segments)&&saved.shotUndo.segments.every(s=>typeof s.id==='string'&&typeof s.instruction==='string'&&Array.isArray(s.refs)&&Array.isArray(s.preserve)&&Number.isFinite(s.start)&&Number.isFinite(s.end))?saved.shotUndo:null;
      if (!this.current()) this.selected = this.segments[0]?.id || null;
      this.previousReferences=Array.isArray(saved.references)&&saved.references.every(item=>typeof item.id==='string'&&typeof item.tag==='string'&&typeof item.file?.name==='string')?saved.references:[];
      return true;
    } catch { return false; }
  }
  sync() {
    const next = this.options.getContext();
    const changed = next.sourceKey !== this.context.sourceKey;
    this.context = {...this.context,...next};
    if (changed) {
      clearTimeout(this.viewSaveTimer);this.viewState={scale:'auto',start:0};this.sourceClock=null;this.sourceFrameTimes=null;
      this.cancelShotDetection(false);this.shotDialog.close();this.shotUndo=null;
      this.segments = [];this.selected = null;this.output = 'full';
      this.previousReferences=[];
      this.hasSaved = this.restore();
      if(this.sourceClock){const sourceKey=this.context.sourceKey;sourceFrameCache(sourceKey).then(times=>{if(this.context.sourceKey===sourceKey&&times?.length)this.sourceFrameTimes=times;}).catch(()=>{});}
    }
    this.refreshReferenceAssets(changed);
    if (window.MinimaxSegmentDemo && this.context.duration >= 6 && this.context.materials.length >= 2 && !this.demoSeeded) {
      this.demoSeeded = true;
      if (!this.hasSaved) {this.example();this.enabled = this.modePreference!=='simple';}
      this.render();
      this.options.onMode?.(this.enabled,this.current());
      if(this.enabled)this.options.onSelect?.(this.current());
      return;
    }
    this.render();
  }
  example() {
    const refs = this.context.materials;
    this.segments = [
      {id:id(),name:'A',start:1,end:3,operation:'人物',target:'前景穿蓝色马甲的人物',refs:[refs[0].id],instruction:'将前景人物替换为图片 1 的人物，外貌、发型与服装以参考图为准，保持源片动作、位置与镜头。',preserve:['动作','镜头','构图']},
      {id:id(),name:'B',start:4,end:6,operation:'服装',target:'同一位前景人物的服装',refs:[refs[1].id],instruction:'仅替换服装，款式和颜色参考图片 2；保留本段原人物的身份、发型与体态。',preserve:['动作','镜头','构图']}
    ];
    this.selected = this.segments[0].id;
  }
  setEnabled(value) {
    this.batchDemo?.hide();
    if(!value){this.cancelShotDetection(false);this.shotDialog.close();}
    this.enabled = value;
    this.modePreference=value?'advanced':'simple';
    try {localStorage.setItem(`minimax.editor-mode.v1.${this.options.scope}`,this.modePreference);}catch { /* 草稿保存仍会显示错误状态。 */ }
    if (value && !this.segments.length && this.context.duration >= 1/FPS) this.add();
    this.options.onMode?.(value,this.current());
    this.render();this.persist();
  }
  status(text) { this.$('[data-ie-status]').textContent = text; }
  snapSourceTime(value){
    value=Number(value);if(!Number.isFinite(value))return NaN;
    if(!this.sourceClock)return snap(value);
    const times=this.sourceFrameTimes;
    if(times?.length){
      let first=0,last=times.length;
      while(first<last){const mid=(first+last)>>1;if(times[mid]<value)first=mid+1;else last=mid;}
      const a=times[Math.max(0,first-1)],b=first<times.length?times[first]:this.context.duration;
      return Math.abs(value-a)<=Math.abs(value-b)?a:b;
    }
    return this.sourceClock.variable?Math.max(0,Math.min(this.context.duration,value)):Math.round(value*this.sourceClock.fps)/this.sourceClock.fps;
  }
  formatInputTime(value){return this.sourceClock&&Number.isFinite(value)?value.toFixed(6):time(value);}
  canTogglePlayback(){
    const s=this.current();
    return this.enabled&&!this.host.hidden&&this.host.getClientRects().length>0&&this.context.sourceId&&s&&Number.isFinite(s.start)&&Number.isFinite(s.end)&&s.start>=0&&s.end>s.start&&s.end<=this.context.duration+1e-6&&!document.querySelector('dialog[open],.player-modal.open,.prompt-dialog.open')&&this.options.isPlaybackActive?.()!==false;
  }
  togglePlayback(){
    if(!this.canTogglePlayback())return false;
    this.options.onTogglePlayback?.(this.current());return true;
  }
  handlePlaybackKey(event){
    if(!isIntervalPlaybackKey(event)||!this.canTogglePlayback())return false;
    event.preventDefault();event.stopImmediatePropagation();
    if(!event.repeat)this.togglePlayback();return true;
  }
  renderTimelineTicks(){
    if(!this.timelineGeometry)return;
    const {scrollLeft,width}=this.timelineGeometry;
    const visible=timelineTicks(this.timelineGeometry).filter(tick=>tick.left>=scrollLeft-1&&tick.left<=scrollLeft+width+1);
    this.$('.ie-ticks').innerHTML=visible.map(tick=>`<span class="ie-tick" style="left:${tick.left}px"><span class="ie-tick-label">${tick.label}</span></span>`).join('');
    const labels=this.all('.ie-tick-label');const widths=labels.map(label=>label.getBoundingClientRect().width);
    labels.forEach((label,index)=>{
      const tick=visible[index],labelWidth=widths[index];
      const left=Math.max(scrollLeft+2,Math.min(tick.left-labelWidth/2,scrollLeft+width-labelWidth-2));
      label.style.transform=`translateX(${left-tick.left}px)`;
    });
  }
  renderScrollbar(){
    if(!this.timelineGeometry)return;
    const width=this.scrollbar.clientWidth,maxScroll=this.timelineScroll.scrollWidth-this.timelineScroll.clientWidth;
    const thumbWidth=Math.min(width,Math.max(24,width*this.timelineScroll.clientWidth/Math.max(1,this.timelineScroll.scrollWidth)));
    const thumb=this.scrollbar.firstElementChild;
    thumb.style.width=`${thumbWidth}px`;thumb.style.left=`${maxScroll>0?this.timelineScroll.scrollLeft/maxScroll*(width-thumbWidth):0}px`;
    thumb.setAttribute('aria-valuemax',String(Math.max(0,maxScroll)/this.timelineGeometry.pixelsPerSecond));
    thumb.setAttribute('aria-valuenow',String(this.timelineScroll.scrollLeft/this.timelineGeometry.pixelsPerSecond));
    thumb.setAttribute('aria-disabled',String(maxScroll<=0));
  }
  renderTimelineView(){
    this.zoomControls.querySelectorAll('button,input').forEach(el=>el.disabled=!this.context.duration);
    if(!this.context.duration)return;
    if(!this.timelineScroll.clientWidth)return;
    const layout=timelineLayout(this.context.duration,this.timelineScroll.clientWidth,this.viewState);this.timelineGeometry=layout;
    this.timelineCanvas.style.width=`${layout.contentWidth}px`;
    // 先更新浏览器的可滚动范围，再定位；否则放大时可能被旧范围截到原片末端。
    void this.timelineScroll.scrollWidth;
    this.timelineScroll.scrollLeft=layout.scrollLeft;
    this.viewState.start=layout.start;this.$('[data-ie-zoom]').value=String(layout.percent);
    this.$('[data-ie-zoom-label]').textContent=`${(layout.pixelsPerSecond/layout.fit).toFixed(1)}×`;
    this.$('[data-ie-locate]').disabled=!this.current();this.renderTimelineTicks();this.renderScrollbar();
  }
  setTimelineZoom(scale,anchorX){
    if(!this.timelineGeometry)return;
    if(anchorX===undefined){const s=this.current(),mid=s?(s.start+s.end)/2:NaN;anchorX=mid>=this.timelineGeometry.start&&mid<=this.timelineGeometry.end?(mid-this.timelineGeometry.start)*this.timelineGeometry.pixelsPerSecond:this.timelineGeometry.width/2;}
    this.viewState=zoomTimeline(this.timelineGeometry,scale,anchorX);this.renderTimelineView();this.persist();
  }
  locateSelection(center=false){
    const s=this.current(),layout=this.timelineGeometry;if(!s||!layout)return;
    if(center||s.start<layout.start||s.end>layout.end){this.viewState.start=Math.max(0,(center?(s.start+s.end)/2:s.start)-(layout.end-layout.start)*(center ? .5 : .1));this.renderTimelineView();this.persist();}
  }
  renderShotControls(){
    this.detectButton.disabled=!this.context.sourceId||!Number.isFinite(this.context.duration)||this.context.duration<1/FPS;
    this.detectButton.textContent=this.shotRun?'取消探测':'自动探测镜头';
    this.detectButton.title=this.context.sourceId?'识别真实切镜并建立可编辑区间':'请先导入主源视频';
    this.undoShotsButton.hidden=!this.shotUndo;
    this.shotProgress.hidden=!this.shotRun;
    this.shotMode.disabled=!!this.shotRun;
  }
  cancelShotDetection(showStatus=true){
    const run=this.shotRun;this.shotRun=null;run?.controller.abort();
    if(this.detectButton)this.renderShotControls();
    if(run&&showStatus)this.status('已取消镜头探测，原有区间保持不变。');
  }
  async detectShots(){
    if(this.shotRun||!this.context.sourceId)return;
    const sourceKey=this.context.sourceKey,duration=this.context.duration;
    const run={controller:new AbortController()};this.shotRun=run;this.shotProgress.textContent='读取视频…';this.renderShotControls();
    try{
      const source=this.options.getDetectionSource?.()||{url:this.context.sourceUrl};
      const result=await detectVideoShots({...source,duration},{mode:this.shotMode.value,signal:run.controller.signal,onStatus:message=>{if(this.shotRun===run)this.shotProgress.textContent=message;},onProgress:value=>{
        if(this.shotRun===run)this.shotProgress.textContent=`探测 ${Math.floor(value)}%`;
      }});
      if(this.shotRun!==run||this.context.sourceKey!==sourceKey||this.context.duration!==duration)return;
      this.sourceClock=result.clock;this.sourceFrameTimes=result.frame_times;
      sourceFrameCache(sourceKey,result.frame_times).catch(()=>{});
      if(!this.segments.length)this.applyDetectedShots(result.shots,sourceKey);
      else this.showDetectedShots(result.shots,sourceKey);
      this.persist();
    }catch(error){if(this.shotRun===run)this.status(error.name==='AbortError'?'已取消镜头探测。':`镜头探测失败：${error.message} 原有区间未改动。`);}
    finally{if(this.shotRun===run)this.shotRun=null;this.renderShotControls();}
  }
  showDetectedShots(shots,sourceKey){
    this.shotDialog.innerHTML=`<div class="ie-dialog-head"><h2>检测到 ${shots.length} 个镜头</h2><button type="button" data-shot-close aria-label="关闭">×</button></div><p>已有区间和要求已保留。可以按镜头拆分并继承设置，或重新建立空白镜头区间。源片 ${this.sourceClock?.fps.toFixed(3)||'—'} FPS${this.sourceClock?.variable?' · 可变帧率':''}，按真实帧时间检测。当前 H3 生成与回拼仍为 24 FPS，提交方案会显示对齐差异。</p><ol>${shots.map((shot,index)=>`<li><strong>镜头 ${index+1}</strong><span>${shot.start.toFixed(6)}–${shot.end.toFixed(6)} 秒</span></li>`).join('')}</ol><p data-shot-error role="alert"></p><div class="ie-dialog-foot"><button type="button" data-shot-close>取消</button><button type="button" data-shot-apply="replace">重新建立空白区间</button><button type="button" data-shot-apply="preserve">按镜头拆分并保留设置</button></div>`;
    this.shotDialog.querySelectorAll('[data-shot-close]').forEach(button=>button.onclick=()=>this.shotDialog.close());
    this.shotDialog.querySelectorAll('[data-shot-apply]').forEach(button=>button.onclick=()=>{
      try{this.applyDetectedShots(shots,sourceKey,button.dataset.shotApply==='replace');this.shotDialog.close();}
      catch(error){this.shotDialog.querySelector('[data-shot-error]').textContent=error.message;}
    });
    this.shotDialog.showModal();
  }
  applyDetectedShots(shots,sourceKey,replace=false){
    if(sourceKey!==this.context.sourceKey)throw new Error('主源视频已变化，请重新探测。');
    const next=shotIntervals(this.segments,shots,{replace});
    this.shotUndo={sourceKey,segments:structuredClone(this.segments),selected:this.selected,output:this.output};
    this.segments=next;this.selected=next.find(segment=>segment.edit_enabled!==false)?.id||next[0]?.id;
    this.render();this.shotUndo.after=JSON.stringify(this.segments);this.persist();this.options.onSelect?.(this.current());
    const clock=this.sourceClock?`源片 ${this.sourceClock.fps.toFixed(3)} FPS${this.sourceClock.variable?'（可变帧率）':''}，保留真实帧时间；`:'';
    this.status(`已识别 ${shots.length} 个镜头，建立 ${next.length} 个区间。${clock}填写本段要求即可启用编辑，其余镜头保留原片；可撤销本次自动分段。`);
  }
  undoShotDetection(){
    if(!this.shotUndo||this.shotUndo.sourceKey!==this.context.sourceKey)return;
    if(this.shotUndo.after!==JSON.stringify(this.segments)&&!window.confirm('撤销将恢复自动分段前的区间，并移除分段后新增的修改。继续撤销吗？'))return;
    this.segments=structuredClone(this.shotUndo.segments);this.selected=this.shotUndo.selected;this.output=this.shotUndo.output;
    this.shotUndo=null;this.render();this.persist();this.options.onSelect?.(this.current());this.status('已恢复自动分段前的区间与设置。');
  }
  select(value) {
    this.referenceMenu.close();this.referenceMenu.closePreview?.();
    this.selected = value;this.render();this.locateSelection();this.options.onSelect?.(this.current());this.persist();
  }
  remove(value=this.selected) {
    const index=this.segments.findIndex(segment=>segment.id===value);if(index<0)return;
    const [removed]=this.segments.splice(index,1);
    if(this.selected===value)this.selected=this.segments[0]?.id||null;
    this.referenceMenu.close();this.referenceMenu.closePreview?.();
    this.render();this.persist();this.options.onSelect?.(this.current());this.status(`已移除 ${removed.name} 段。`);
  }
  findSpace(length) {
    let cursor = 0;
    for (const s of this.segments.slice().sort((a,b)=>a.start-b.start)) {
      if (s.start-cursor >= length-1e-6) return cursor;
      cursor = Math.max(cursor,s.end);
    }
    return this.context.duration-cursor >= length-1e-6 ? cursor : null;
  }
  add(copy = false) {
    if (this.segments.some(s=>!Number.isFinite(s.start)||!Number.isFinite(s.end)||s.start<0||s.end>this.context.duration||s.end-s.start<1/FPS-1e-6)) return this.status('请先修正已有区间的时间。');
    const previous = copy ? this.current() : null;
    let length = previous ? previous.end-previous.start : 2;
    let start = this.findSpace(length);
    if(start===null&&!copy){
      start=this.findSpace(1/FPS);
      if(start!==null){const next=this.segments.filter(s=>s.start>start).sort((a,b)=>a.start-b.start)[0]?.start ?? this.context.duration;length=Math.floor(Math.min(2,next-start)*FPS+1e-6)/FPS;}
    }
    if (start === null) return this.status(copy?`没有 ${time(length)} 秒的空白，请调整已有区间。`:'没有至少一帧的可用空白，请调整已有区间。');
    const nameFor=number=>number<26?String.fromCharCode(65+number):String(number+1);
    let number = 0;while (this.segments.some(s=>s.name===nameFor(number))) number++;
    const occupied=new Set(this.segments.map(s=>s.colorIndex));let colorIndex=0;while(occupied.has(colorIndex))colorIndex++;
    const segment = {...structuredClone(previous || {operation:'自定义',target:'前景人物',refs:[],instruction:'',preserve:['动作','镜头','构图']}),id:id(),name:nameFor(number),start:snap(start),end:snap(start+length),colorIndex};
    this.segments.push(segment);this.select(segment.id);this.status(copy?'已复制，修改不会影响原区间。':'已添加区间，请配置本段要求。');
  }
  form() {
    const s = this.current();
    this.$('[data-ie-title]').textContent = s ? `${s.name} 段 · ${time(s.start)}–${time(s.end)} 秒` : '请选择或添加区间';
    this.all('.ie-detail input,.ie-detail select,.ie-detail textarea').forEach(el=>el.disabled=!s);
    for (const key of ['start','end','operation','target','instruction']) {
      const el = this.$(`[data-ie-${key}]`);el.value = s ? ['start','end'].includes(key)?this.formatInputTime(s[key]):s[key] : '';
      if(['start','end'].includes(key)){el.step=this.sourceClock?'any':String(1/FPS);el.title=this.sourceClock?'源片真实时间：'+el.value+' 秒':'';}
    }
    this.all('[data-ie-operation] option').forEach(option=>option.textContent=this.operation(option.value));
    this.$('.ie-materials').innerHTML = this.context.materials.map((item,index)=>`<label title="${escape(item.name)}"><input type="checkbox" aria-label="图片 ${index+1}：${escape(item.name)}" data-ie-reference value="${escape(item.id)}" ${s?.refs.includes(item.id)?'checked':''} ${!s?'disabled':''}/><img src="${escape(item.url)}" alt=""/><span>图片 ${index+1}<small>${escape(item.name)}</small></span></label>`).join('') || '<span class="ie-material-empty">在素材池添加参考图片</span>';
    this.all('[data-ie-preserve]').forEach(el=>el.checked=!!s?.preserve.includes(el.value));
    this.$('[data-ie-copy]').disabled = !s;this.$('[data-ie-delete]').disabled = !s;
    this.$('[data-ie-play]').disabled = !s || !this.context.sourceId;
  }
  timeline() {
    this.renderTimelineView();
    const windows=this.context.duration*FPS>=1?intervalExecutionPlan([],this.context.duration).windows:[];
    this.$('.ie-track').innerHTML = windows.slice(1).map(window=>`<span class="ie-limit-marker" style="left:${window.start/this.context.duration*100}%" title="15 秒限位：${time(window.start)} 秒"></span>`).join('')+this.segments.map(s=>{
      const start = Number.isFinite(s.start)?Math.max(0,Math.min(s.start,this.context.duration)):0;
      const end = Number.isFinite(s.end)?Math.max(start,Math.min(s.end,this.context.duration)):start;
      return `<div class="ie-block ${s.id===this.selected?'is-selected':''}" data-ie-id="${escape(s.id)}" style="--ie-segment-color:${intervalColor(s.colorIndex)};left:${this.context.duration?start/this.context.duration*100:0}%;width:${this.context.duration?(end-start)/this.context.duration*100:0}%" ${end-start<.1?'hidden':''}><button type="button" class="ie-edge" data-ie-edge="start" role="slider" aria-label="${escape(s.name)} 段开始" aria-valuemin="0" aria-valuemax="${this.context.duration}" aria-valuenow="${start}">┃</button><button type="button" class="ie-block-select" data-ie-select="${escape(s.id)}" aria-label="选择 ${escape(s.name)} 段">${escape(s.name)}</button><button type="button" class="ie-edge" data-ie-edge="end" role="slider" aria-label="${escape(s.name)} 段结束" aria-valuemin="0" aria-valuemax="${this.context.duration}" aria-valuenow="${end}">┃</button></div>`;
    }).join('');
  }
  render(fields = true, track = true) {
    // 隐藏手动保留选项后统一默认保留，明确修改仍由用户要求优先规则处理。
    for(const segment of this.segments)segment.preserve=['动作','镜头','构图'];
    assignIntervalColors(this.segments);
    this.host.hidden=!this.enabled;
    this.host.parentElement.classList.toggle('has-interval-editor',this.enabled);
    this.host.classList.toggle('ie-enabled',this.enabled);
    this.host.classList.toggle('ie-source-clock',!!this.sourceClock);
    this.host.parentElement.classList.toggle('intervals-active',this.enabled);
    this.host.parentElement.classList.toggle('intervals-source',this.enabled&&!!this.context.sourceId);
    this.$('.ie-body').hidden = !this.enabled;
    this.toolbar.querySelectorAll('[data-ie-mode]').forEach(el=>el.setAttribute('aria-pressed',String(el.dataset.ieMode===(this.batchDemo?.active?'batch':this.enabled?'segments':'single'))));
    this.moveAssets();
    this.$('[data-ie-source]').textContent = this.context.sourceId ? `${this.context.sourceName} · ${time(this.context.duration)} 秒 · ${Math.ceil(this.context.duration/15)} 个限位段（≤15s）` : `从零创作 · ${time(this.context.duration)} 秒`;
    this.$('.ie-head-hint').textContent = this.context.sourceId?'各段独立设置 · 区间外保留原片':'各段独立创作 · 空白沿用全局需求';
    this.$('[data-ie-gap]').textContent = this.context.sourceId?'空白保留原片与原声':'';
    this.$('[data-ie-gap]').hidden = !this.context.sourceId;
    const selected = this.current();
    this.$('[data-ie-edit-enabled]').checked=!!selected&&intervalHasEdit(selected);
    this.$('[data-ie-title]').textContent = selected ? `${selected.name} 段 · ${time(selected.start)}–${time(selected.end)} 秒` : '请选择或添加区间';
    this.$('.ie-detail').style.setProperty('--ie-segment-color',selected?intervalColor(selected.colorIndex):'var(--ie-green)');
    this.$('.ie-list').innerHTML = this.segments.slice().sort((a,b)=>a.start-b.start).map(s=>`<div class="ie-segment-chip" style="--ie-segment-color:${intervalColor(s.colorIndex)}"><button type="button" data-ie-select="${escape(s.id)}" aria-pressed="${s.id===this.selected}" data-ie-editing="${intervalHasEdit(s)}"><b>${escape(s.name)}</b><span>${time(s.start)}–${time(s.end)}s</span><span>${!intervalHasEdit(s)?'保留原片':this.operation(s.operation)}</span><small>${s.refs.length} 张素材</small></button><button type="button" class="ie-segment-remove" data-ie-remove="${escape(s.id)}" title="删除 ${escape(s.name)} 段" aria-label="删除 ${escape(s.name)} 段">×</button></div>`).join('') || '<span class="ie-material-empty">没有编辑区间，点击“添加区间”开始。</span>';
    if (track) this.timeline();
    if (fields) { this.form();this.$('[data-ie-output]').value=this.output; }
    this.highlightAssets();
    this.all('[data-ie-reference]').forEach(el=>el.checked=!!this.current()?.refs.includes(el.value));
    const errors = intervalErrors(this.segments,this.referenceContext(),this.output);
    this.$('[data-ie-errors]').hidden = !errors.length;this.$('[data-ie-errors]').textContent = errors.join(' ');
    this.$('[data-ie-plan]').disabled = !!errors.length;
    this.options.onUpdate?.(this);
    this.renderShotControls();
  }
  syncButton(button) {
    if (!button || !this.enabled) return;
    button.textContent = '分段生成 / 预览方案';
    button.disabled = !!intervalErrors(this.segments,this.referenceContext(),this.output).length;
    button.title = '确认每段要求与输出范围';
  }
  preview() {
    const errors = intervalErrors(this.segments,this.referenceContext(),this.output);
    if (errors.length) {this.status(errors[0]);return;}
    const context = structuredClone(this.referenceContext()), snapshot = intervalPlan(this.segments,context,this.output);
    let generationSnapshot,generationError;
    try{if(this.options.getGenerationSnapshot)generationSnapshot=structuredClone(this.options.getGenerationSnapshot());}catch(error){generationError=error.message;}
    if(generationSnapshot?.creationDraft&&!this.options.submitCreation)generationSnapshot=null;
    if(window.MinimaxCloudPortal&&context.sourceId)generationSnapshot=null;
    this.lastPlan = snapshot;
    this.dialog.dataset.generationKind=context.sourceId?'interval':'creation';
    const references = refs => refs.map(ref=>{const index=context.materials.findIndex(item=>item.id===ref);return index<0?'素材缺失':`图片 ${index+1}`;}).join('、');
    this.dialog.innerHTML = `<div class="ie-dialog-head"><div><h2>分段执行方案</h2><p>${snapshot.parts.filter(p=>p.kind==='edit').length} 个区间 · 输出 ${time(snapshot.duration)} 秒 · ${context.sourceId?'保留原片连续原声':'默认静音'}</p></div><button type="button" data-ie-close aria-label="关闭方案">×</button></div><ol>${snapshot.parts.map(p=>`<li><strong>${time(p.start)}–${time(p.end)} 秒</strong><div>${p.kind==='edit'?`<b>${escape(p.name)} 段 · ${this.operation(p.operation)}</b><span>${escape(p.target)} · ${escape(references(p.refs)||'文字描述')}</span><p>${escape(this.displayReferences(p.instruction))}</p>`:p.kind==='preserve'?'<b>保留原片</b><span>画面与原声音轨沿用源片</span>':`<b>全局创作</b><span>${escape(p.instruction)}</span>`}</div></li>`).join('')}</ol><div class="ie-dialog-foot"><span>界面演示阶段，尚未提交 AI 生成。</span><button type="button" data-ie-close>返回编辑</button></div>`;
    this.dialog.querySelectorAll('[data-ie-close]').forEach(button=>button.onclick=()=>this.dialog.close());
    this.dialog.querySelector('.ie-dialog-foot > span').textContent=window.MinimaxSegmentDemo?'隔离演示验证真实裁切及提交参数，不调用 H3。':context.sourceId?'确认后按所列片段裁切提交，完成后按输出范围回拼。':'确认后将全部区间要求加入视频生成队列，可在生成任务中查看进度和成片。';
    if(window.MinimaxCloudPortal&&context.sourceId)this.dialog.querySelector('.ie-dialog-foot > span').textContent='分段方案可编辑和预览；自动分段生成需使用本地工作台或算力节点。';
    const execution=document.createElement('section');execution.className='ie-execution-plan';
    execution.innerHTML=`<strong>H3 生成请求 · ${snapshot.execution.jobs.length} 次 · 每次不超过 15 秒</strong><p>同一窗口内的多个编辑区间合并为一次生成；未编辑窗口不提交。</p><ol>${snapshot.execution.jobs.map(job=>`<li data-ie-window="${job.window_index}"><strong>原片 ${time(job.start)}–${time(job.end)}s · 提交 ${time(job.generation_duration)} 秒</strong><div><b>${job.edits.length} 个编辑区间</b>${job.edits.map(edit=>`<p data-ie-window-edit>${escape(edit.segment_name)} · 原片 ${time(edit.start)}–${time(edit.end)}s → 请求内 ${time(edit.local_start)}–${time(edit.local_end)}s</p>`).join('')}${job.pad_frames?`<p>尾部补帧 ${time(job.pad_frames/FPS)} 秒，回拼时移除</p>`:''}</div></li>`).join('')}</ol>`;
    if(!context.sourceId)execution.innerHTML=`<strong>视频生成请求 · 1 次 · ${time(snapshot.duration)} 秒</strong><p>按方案中的时间顺序呈现所有区间，空白时段采用全局需求。</p>`;
    const mapped=snapshot.execution.jobs.flatMap(job=>job.edits).filter(edit=>Math.abs(edit.alignment_start_ms)>.001||Math.abs(edit.alignment_end_ms)>.001);
    if(mapped.length){
      const note=document.createElement('p');note.className='ie-time-mapping';
      note.textContent=`检测/草稿保留源帧时间。当前 H3 生成与回拼为 24 FPS，以下区间将在提交时对齐：${mapped.map(edit=>`${edit.segment_name} 源片 ${edit.source_start.toFixed(6)}–${edit.source_end.toFixed(6)}s → 生成 ${edit.start.toFixed(6)}–${edit.end.toFixed(6)}s（起点 ${edit.alignment_start_ms.toFixed(2)}ms，终点 ${edit.alignment_end_ms.toFixed(2)}ms）`).join('；')}。`;
      execution.append(note);
    }
    this.dialog.querySelector('.ie-dialog-foot').before(execution);
    const progress=document.createElement('div');progress.className='ie-batch-status';progress.setAttribute('aria-live','polite');this.dialog.querySelector('.ie-dialog-foot').before(progress);
    if(generationSnapshot){
      const button=document.createElement('button');button.type='button';button.className='ie-start-batch';button.textContent=window.MinimaxSegmentDemo?'验证裁切与提交参数':'开始分段生成';
      let submitted=false;
      button.onclick=async()=>{
        if(submitted||button.disabled)return;
        button.disabled=true;
        try{
          if(generationSnapshot.creationDraft){
            const pendingId=await this.options.submitCreation(generationSnapshot.creationDraft,snapshot);
            progress.textContent=`已加入生成任务 · ${pendingId}`;submitted=true;button.textContent='已提交生成';
          }else{
            const client=this.ensureBatchClient();
            await client.enqueue({...generationSnapshot,segments:snapshot.parts.filter(part=>part.kind==='edit'),duration:context.duration,output:snapshot.output,prepareOnly:window.MinimaxSegmentDemo===true});
          }
        }catch(error){progress.textContent=error.message;}finally{button.disabled=submitted;}
      };
      this.dialog.querySelector('.ie-dialog-foot').append(button);
    }
    if(generationError)progress.textContent=generationError;
    if(this.batchClient)this.renderBatchStatus(this.batchClient);
    if (!this.dialog.open) this.dialog.showModal();
  }
  renderBatchStatus(client) {
    this.batchButton.hidden=false;
    this.batchButton.textContent=client.batch?.status==='done'?'分段任务 · 已完成':client.batch?.status==='error'?'分段任务 · 失败':'分段任务';
    if(this.dialog.dataset.generationKind==='creation')return;
    const element=this.dialog.querySelector('.ie-batch-status');if(!element)return;
    const preparing=client.queue.rows().slice().reverse().find(row=>['queued','running','error'].includes(row.status)&&row.id!==client.receipt?.requestId&&row.created_at>(client.receipt?.created_at||0));
    const currentVideo=element.querySelector('.ie-batch-result');element.replaceChildren();
    const text=document.createElement('p');text.textContent=client.error||preparing?.error||preparing?.message||client.batch?.message||'等待提交';element.append(text);
    const batch=client.batch;
    if(client.storageWarning){const warning=document.createElement('p');warning.textContent=`${client.storageWarning} ${client.receipt?.id||''}`;element.append(warning);}
    if(preparing){
      const unknown=preparing.status==='error'&&preparing.phase==='submitting';
      const button=document.createElement('button');button.type='button';button.textContent=unknown?'检查提交结果':preparing.status==='error'?'重试准备':'取消准备';
      if(unknown)button.dataset.ieRecoverSubmission='';
      button.onclick=()=>Promise.resolve(unknown?client.recoverSubmission(preparing.id):preparing.status==='error'?client.queue.retry(preparing.id):client.queue.cancel(preparing.id)).catch(error=>{text.textContent=error.message;});element.append(button);
      if(preparing.status==='error'&&!unknown){
        const remove=document.createElement('button');remove.type='button';remove.textContent='移除准备记录';remove.onclick=()=>client.queue.remove(preparing.id).catch(error=>{text.textContent=error.message;});element.append(remove);
      }
      return;
    }
    if(batch){const title=document.createElement('strong');title.textContent=`已提交批次 · ${batch.plan?.jobs.length||0} 个生成请求`;element.prepend(title);}
    if(batch?.result?.prepare_only){
      const clips=document.createElement('div');clips.className='ie-prepared-clips';element.append(clips);
      for(const child of batch.children||[]){const link=document.createElement('a');link.href=`${client.receipt.base}/api/clone/assets/${child.source_id}/media`;link.target='_blank';link.textContent=`${child.job.segment_name} 段 ${time(child.job.start)}–${time(child.job.end)}s · 输入 ${time(child.job.generation_duration)}s`;clips.append(link);}
    }else if(batch?.status==='done'&&batch.result?.video){
      const url=client.receipt.base+batch.result.video;
      const media=currentVideo?.getAttribute('src')===url?currentVideo:document.createElement('video');
      media.className='ie-batch-result';media.controls=true;media.playsInline=true;media.preload='metadata';if(media.getAttribute('src')!==url)media.src=url;element.append(media);
      const link=document.createElement('a');link.href=client.receipt.base+batch.result.video;link.target='_blank';link.textContent='查看生成成片';element.append(link);
    }
    if(batch&&['queued','running','error','canceled'].includes(batch.status)){
      const button=document.createElement('button');button.type='button';button.textContent=['error','canceled'].includes(batch.status)?'重试未完成片段':'取消批次';
      button.onclick=()=>client.action(['error','canceled'].includes(batch.status)?'retry':'cancel').catch(error=>{text.textContent=error.message;});element.append(button);
    }
  }
  bind() {
    this.assetsDock.addEventListener('click',event=>{
      if(!this.enabled)return;
      const caption=event.target.closest('[data-material-reference],.asset-caption');
      const key=caption?.dataset.materialReference||caption?.closest('[data-asset-id]')?.dataset.assetId;
      const image=this.context.materials.find(item=>item.id===key),segment=this.current();
      if(!image||!segment)return;
      event.preventDefault();event.stopImmediatePropagation();
      const bound=segment.refs.includes(key);
      if(bound)segment.refs=segment.refs.filter(ref=>ref!==key);else bindIntervalReference(segment,key,this.references());
      this.render();this.persist();this.status(`${segment.name} 段${bound?'已取消引用':'已绑定'}：${image.name}`);
    },true);
    this.host.addEventListener('click',event=>{
      const button = event.target.closest('button');if(!button)return;
      if (button.dataset.ieMode) this.setEnabled(button.dataset.ieMode==='segments');
      else if (button.dataset.ieSelect) this.select(button.dataset.ieSelect);
      else if (button.hasAttribute('data-ie-add')) this.add();
      else if (button.hasAttribute('data-ie-copy')) this.add(true);
      else if (button.hasAttribute('data-ie-remove')) this.remove(button.dataset.ieRemove);
      else if (button.hasAttribute('data-ie-delete')) this.remove();
      else if (button.hasAttribute('data-ie-plan')) this.preview();
      else if (button.hasAttribute('data-ie-play')) this.options.onPlay?.(this.current());
    });
    this.host.addEventListener('input',event=>{
      const el = event.target,s=this.current();if(!s)return;
      let changed=false;
      for(const key of ['start','end','target','instruction'])if(el.hasAttribute(`data-ie-${key}`)){
        s[key]=['start','end'].includes(key)?el.value===''?NaN:this.snapSourceTime(el.value):el.value;
        if(key==='end'&&el.value!==''&&Number(el.value)<=this.context.duration+1e-6)s.end=Math.min(s.end,this.sourceClock?this.context.duration:Math.floor(this.context.duration*FPS+1e-6)/FPS);
        changed=true;
      }
      if(changed){
        if(el.hasAttribute('data-ie-instruction')){
          s.edit_enabled=!!s.instruction.trim();
          for(const match of s.instruction.matchAll(/<Picture\s+(\d+)>/gi)){
            const item=this.references().find(item=>item.tag===`<Picture ${Number(match[1])}>`);
            if(item&&!s.refs.includes(item.id))s.refs.push(item.id);
          }
        }
        this.render(false);this.persist();this.options.onRange?.(s);
      }
    });
    this.host.addEventListener('change',event=>{
      const el=event.target,s=this.current();
      if(el.hasAttribute('data-ie-output'))this.output=el.value;
      else if(el.hasAttribute('data-ie-edit-enabled')&&s)s.edit_enabled=el.checked;
      else if(el.hasAttribute('data-ie-operation')&&s)s.operation=el.value;
      else if(el.hasAttribute('data-ie-reference')&&s){
        if(el.checked)bindIntervalReference(s,el.value,this.references());
        else s.refs=s.refs.filter(ref=>ref!==el.value);
      }
      else if(el.hasAttribute('data-ie-preserve')&&s)s.preserve=this.all('[data-ie-preserve]:checked').map(item=>item.value);
      else return;
      this.render(el.hasAttribute('data-ie-reference'));this.persist();
    });
    this.host.addEventListener('pointerdown',event=>{
      const edge=event.target.closest('[data-ie-edge]');if(!edge)return;
      const s=this.segments.find(item=>item.id===edge.closest('[data-ie-id]').dataset.ieId);
      const pointerTime=timelinePointerTime(event.clientX,this.timelineScroll.getBoundingClientRect().left,this.timelineScroll.scrollLeft,this.timelineGeometry.pixelsPerSecond);
      this.selected=s.id;this.drag={edge:edge.dataset.ieEdge,offset:s[edge.dataset.ieEdge]-pointerTime,element:edge};
      edge.setPointerCapture(event.pointerId);event.preventDefault();this.form();
    });
    this.host.addEventListener('pointermove',event=>{
      if(!this.drag)return;
      const s=this.current(),d=this.drag,pointerTime=timelinePointerTime(event.clientX,this.timelineScroll.getBoundingClientRect().left,this.timelineScroll.scrollLeft,this.timelineGeometry.pixelsPerSecond);
      const frameDuration=1/(this.sourceClock?.fps||FPS),limit=this.sourceClock?this.context.duration:Math.floor(this.context.duration*FPS+1e-6)/FPS;
      const value=Math.max(0,Math.min(limit,this.snapSourceTime(pointerTime+d.offset)));
      s[d.edge]=d.edge==='start'?Math.min(s.end-frameDuration,value):Math.max(s.start+frameDuration,value);
      const block=d.element.closest('.ie-block');block.style.left=`${s.start/this.context.duration*100}%`;block.style.width=`${(s.end-s.start)/this.context.duration*100}%`;
      this.$('[data-ie-start]').value=this.formatInputTime(s.start);this.$('[data-ie-end]').value=this.formatInputTime(s.end);this.render(false,false);this.options.onRange?.(s);
    });
    const finish=()=>{if(!this.drag)return;this.drag=null;this.render();this.persist();};
    this.host.addEventListener('pointerup',finish);this.host.addEventListener('pointercancel',finish);
    this.host.addEventListener('keydown',event=>{
      const edge=event.target.closest('[data-ie-edge]');if(!edge||!['ArrowLeft','ArrowRight'].includes(event.key))return;
      event.preventDefault();this.selected=edge.closest('[data-ie-id]').dataset.ieId;const s=this.current(),key=edge.dataset.ieEdge;
      const direction=event.key==='ArrowRight'?1:-1;
      s[key]=!event.shiftKey&&this.sourceFrameTimes?.length?sourceFrameStep(this.sourceFrameTimes,s[key],direction,this.context.duration):Math.min(this.sourceClock?this.context.duration:Math.floor(this.context.duration*FPS+1e-6)/FPS,this.snapSourceTime(Math.max(0,s[key]+direction*(event.shiftKey?1:1/(this.sourceClock?.fps||FPS)))));
      this.render();this.$(`[data-ie-id="${s.id}"] [data-ie-edge="${key}"]`)?.focus();this.persist();this.options.onRange?.(s);
    });
  }
}
