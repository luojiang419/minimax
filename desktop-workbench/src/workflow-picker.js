import {workflowGuide} from './workflow-guides.js';

const mounted=new WeakMap();
const node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n;};
const chineseLabel=text=>text.replace('自动：Ref2VA 四步','自动：多参考四步').replace('Ref2VA · 四步快速预览','多参考视频 · 四步快速预览');
let serial=0;
function sourceLink(item,status){
  const link=node('a',item.label+' ↗');link.href=item.url;link.target='_blank';link.rel='noopener noreferrer';
  link.addEventListener('click',async event=>{
    if(window.MinimaxBrowser||!window.__TAURI__?.core?.invoke)return;
    event.preventDefault();status.textContent='正在打开默认浏览器…';
    try{await window.__TAURI__.core.invoke('open_external_url',{url:link.href});status.textContent='已交给系统默认浏览器打开。';}
    catch(error){status.textContent=`打开失败：${error.message||error}。可复制链接到浏览器打开。`;}
  });return link;
}
export function attachWorkflowPicker(select,{kind='图片',resolve=()=>null,onUseExample,showHelp=true}={}){
  if(mounted.has(select))return mounted.get(select);
  if(!document.querySelector('[data-workflow-picker-style]')){
    const css=node('link');css.rel='stylesheet';css.href=new URL('./workflow-picker.css',import.meta.url).href;css.dataset.workflowPickerStyle='';document.head.append(css);
  }
  const label=select.getAttribute('aria-label')||`${kind}生成工作流`,wrapper=node('div',null,'workflow-picker');
  wrapper.dataset.workflowPicker=select.id||kind;select.before(wrapper);wrapper.append(select);select.classList.add('workflow-native-select');
  select.hidden=true;select.tabIndex=-1;select.setAttribute('aria-hidden','true');
  const trigger=node('button',null,'workflow-picker-trigger'),caption=node('span'),arrow=node('span','⌄','workflow-picker-arrow');arrow.setAttribute('aria-hidden','true');
  trigger.type='button';trigger.setAttribute('aria-label',label);trigger.setAttribute('aria-haspopup','dialog');trigger.setAttribute('aria-expanded','false');trigger.append(caption,arrow);
  const help=node('button','?','workflow-help-button');help.type='button';help.setAttribute('aria-label',`${label}使用说明`);help.title='查看当前工作流的用法与示例';wrapper.append(trigger);if(showHelp)wrapper.append(help);
  const menu=node('div',null,'workflow-picker-menu');menu.id=`workflow-menu-${++serial}`;menu.hidden=true;menu.setAttribute('role','dialog');menu.setAttribute('aria-label',`选择${label}`);trigger.setAttribute('aria-controls',menu.id);
  document.body.append(menu);
  let expanded=false,optionalExpanded=false;
  const optionData=option=>resolve(option.value)||{name:option.textContent.replace(/ · (可用|缺少资源|缺件|待适配)$/,''),description:option.title};
  const guideFor=option=>workflowGuide(optionData(option),kind);
  function theme(surface){const style=getComputedStyle(select);for(const key of ['--text','--mm-text','--panel','--mm-panel','--field','--mm-field','--line','--mm-line','--raised','--green','--mm-green','--muted']){const value=style.getPropertyValue(key);if(value)surface.style.setProperty(key,value);}}
  function position(){
    const box=trigger.getBoundingClientRect(),width=Math.min(innerWidth-24,Math.max(340,wrapper.getBoundingClientRect().width));
    menu.style.width=`${width}px`;menu.style.left=`${Math.max(12,Math.min(box.left,innerWidth-width-12))}px`;
    const below=innerHeight-box.bottom-16,above=box.top-16,useBelow=below>=Math.min(300,above);
    menu.style.maxHeight=`${Math.max(100,Math.min(460,useBelow?below:above))}px`;
    menu.style.top=useBelow?`${box.bottom+6}px`:'';menu.style.bottom=useBelow?'':`${innerHeight-box.top+6}px`;
  }
  function close(focus=false){expanded=false;menu.hidden=true;trigger.setAttribute('aria-expanded','false');if(focus)trigger.focus();}
  function stageComparison(data){
    const section=node('section',null,'workflow-stage-comparison');section.append(node('h3','同图阶段对比 · 本机实测'),node('p',data.summary,'workflow-guide-muted'));
    const controls=node('div',null,'workflow-compare-controls'),pairs=node('div',null,'workflow-compare-pairs'),zoom=node('button','查看局部细节');zoom.type='button';zoom.setAttribute('aria-pressed','false');controls.append(pairs,zoom);section.append(controls);
    const canvas=node('div',null,'workflow-compare-canvas'),after=node('img'),before=node('img'),overlay=node('div',null,'workflow-compare-before'),divider=node('span',null,'workflow-compare-divider');
    before.draggable=after.draggable=false;overlay.append(before);const left=node('span',null,'workflow-compare-label is-before'),right=node('span',null,'workflow-compare-label is-after');canvas.append(after,overlay,divider,left,right);section.append(canvas);
    const range=node('input',null,'workflow-compare-range');range.type='range';range.min='0';range.max='100';range.value='50';range.setAttribute('aria-label','拖动查看处理前后对比');section.append(range,node('p','拖动图中的分隔线或下方滑块比较同一位置；可切换局部放大，或点开下方原图。','workflow-guide-muted'));
    function slide(){overlay.style.clipPath=`inset(0 ${100-Number(range.value)}% 0 0)`;divider.style.left=range.value+'%';range.setAttribute('aria-valuetext',`处理前显示 ${range.value}%`);}
    range.addEventListener('input',slide);
    let dragging=false;
    const point=event=>{const box=canvas.getBoundingClientRect();range.value=String(Math.round(Math.max(0,Math.min(100,(event.clientX-box.left)/box.width*100))));slide();};
    canvas.addEventListener('pointerdown',event=>{if(event.button>0)return;event.preventDefault();dragging=true;canvas.setPointerCapture(event.pointerId);range.focus({preventScroll:true});point(event);});canvas.addEventListener('pointermove',event=>{if(dragging)point(event);});canvas.addEventListener('pointerup',()=>dragging=false);canvas.addEventListener('pointercancel',()=>dragging=false);
    let buttons=[];
    function choose(index){const a=data.stages[index],b=data.stages[index+1];before.src=a.src;after.src=b.src;before.alt=a.name;after.alt=b.name;left.textContent=a.name;right.textContent=b.name;buttons.forEach((button,i)=>button.setAttribute('aria-pressed',String(i===index)));range.value='50';slide();}
    buttons=data.stages.slice(0,-1).map((stage,index)=>{const button=node('button',`${stage.name} → ${data.stages[index+1].name}`);button.type='button';button.onclick=()=>choose(index);pairs.append(button);return button;});
    zoom.onclick=()=>{const active=!canvas.classList.contains('is-zoomed');canvas.classList.toggle('is-zoomed',active);zoom.setAttribute('aria-pressed',String(active));zoom.textContent=active?'查看完整画面':'查看局部细节';};
    const originals=node('div',null,'workflow-compare-originals');for(const stage of data.stages){const link=node('a');link.href=stage.src;link.target='_blank';link.rel='noopener noreferrer';link.append(node('strong',stage.name),node('small',`${stage.width} × ${stage.height} · 查看原图 ↗`));originals.append(link);}section.append(originals);
    const details=node('details',null,'workflow-compare-details');details.append(node('summary','本次实测参数与提示词'),node('p',`同一条生成链 · 种子 ${data.seed} · 主采样 ${data.steps} 步`),node('p',`模型：${data.model}`),node('pre',data.prompt));section.append(details,node('p','对比图片来自同一次生成，未添加模糊、锐化或美化处理。细化会重新采样，也可能改变面部与背景；希望更贴近初次结果时，可降低二次细化的去噪强度。','workflow-guide-muted'));choose(0);return section;
  }
  function tutorial(option){
    const guide=guideFor(option),previous=document.activeElement;close();
    const controller=new AbortController();let afterClose;
    const dialog=node('dialog',null,'workflow-guide-dialog');dialog.setAttribute('aria-label',`${guide.title}使用教程`);
    theme(dialog);
    const head=node('header',null,'workflow-guide-head'),heading=node('div');heading.append(node('small',`${kind}工作流 · 使用教程`),node('h2',guide.title));
    const exit=node('button','×','workflow-guide-close');exit.type='button';exit.setAttribute('aria-label','关闭使用教程');head.append(heading,exit);
    const body=node('div',null,'workflow-guide-body');body.append(node('p',guide.short,'workflow-guide-intro'));
    const sourceStatus=node('p',null,'workflow-guide-muted workflow-guide-source-status');sourceStatus.setAttribute('role','status');sourceStatus.setAttribute('aria-live','polite');
    const facts=node('div',null,'workflow-guide-facts');for(const [title,text] of [['准备素材',guide.materials],['参数起点',guide.settings]]){const card=node('section');card.append(node('h3',title),node('p',text));facts.append(card);}body.append(facts);
    const demo=node('section',null,'workflow-guide-demo');demo.append(node('h3',`${guide.demo.sourceOnly?'作者原版案例':'案例演示'} · ${guide.demo.title}`));
    if(guide.demo.sourceOnly){
      demo.append(node('p',`作者 ${guide.demo.author} · ${guide.demo.version}`,'workflow-guide-muted'));
      const links=node('div',null,'workflow-guide-sources');
      for(const item of guide.demo.sources)links.append(sourceLink(item,sourceStatus));demo.append(links);
      demo.append(node('p',guide.demo.note,'workflow-example-use-status'));body.append(demo);
    }else{
    const demoSettings=kind==='视频'?`${guide.demo.duration}秒 · 优先使用可用的低分辨率`:`${guide.demo.size.replace('x',' × ')} · 1张`;
    demo.append(node('p',`${demoSettings} · ${guide.demo.steps?`${guide.demo.steps}步`:'页面默认步数'} · 种子 ${guide.demo.seed}`,'workflow-guide-muted'));
    if(guide.demo.materials.length){const materials=node('div',null,'workflow-example-materials');for(const material of guide.demo.materials){const link=node('a');link.href=material.src;link.target='_blank';link.rel='noopener noreferrer';const image=node('img');image.src=material.src;image.alt=material.label;link.append(image,node('span',material.label));materials.append(link);}demo.append(materials);}
    else demo.append(node('p','此例无需参考图片，使用时会清空参考区，可撤销恢复。','workflow-guide-muted'));
    const use=node('button','使用示例素材','workflow-example-use');use.type='button';
    const useStatus=node('p',null,'workflow-example-use-status');useStatus.setAttribute('role','status');useStatus.setAttribute('aria-live','polite');
    use.disabled=!onUseExample||optionData(option).supported===false;
    useStatus.textContent=!onUseExample?'请在创作编辑器中使用此案例。':use.disabled?'此工作流尚未适配，当前可查看案例和素材。':option.disabled||optionData(option).ready===false?'可先回填示例，点击生成时自动补齐所需资源。':'同时载入提示词、素材和参数；载入后点击生成，可撤销本次回填。';
    use.onclick=async()=>{use.disabled=true;use.textContent='正在载入示例…';useStatus.textContent='正在读取和检查示例素材';try{
      const result=await onUseExample({workflow:optionData(option),value:option.value,example:guide.demo,signal:controller.signal});
      afterClose=result?.focus;dialog.close();
      document.querySelector('.workflow-example-feedback')?.remove();const feedback=node('div',null,'workflow-example-feedback');theme(feedback);feedback.setAttribute('role','status');feedback.append(node('span',result?.message||'示例已回填，可点击生成验证'));
      if(result?.undo){const undo=node('button','撤销示例回填');undo.type='button';undo.onclick=async()=>{undo.disabled=true;try{await result.undo();feedback.remove();}catch(error){undo.disabled=false;feedback.querySelector('span').textContent=error.message;}};feedback.append(undo);}
      const dismiss=node('button','×');dismiss.type='button';dismiss.setAttribute('aria-label','关闭示例提示');dismiss.onclick=()=>feedback.remove();feedback.append(dismiss);document.body.append(feedback);
    }catch(error){if(error.name!=='AbortError')useStatus.textContent=error.message||'示例载入失败，请重试';}finally{use.disabled=false;use.textContent='使用示例素材';}};
    demo.append(use,useStatus);body.append(demo);
    }
    if(guide.comparison)body.append(stageComparison(guide.comparison));
    const start=node('section');start.append(node('h3',guide.demo.sourceOnly?'按作者案例验证':'三步上手'));
    if(!guide.demo.sourceOnly){const diagram=node('picture',null,'workflow-guide-diagram'),mobileDiagram=node('source'),diagramImage=node('img');mobileDiagram.media='(max-width:600px)';mobileDiagram.srcset=guide.diagramMobile;diagramImage.src=guide.diagram;diagramImage.alt=`${kind}工作流操作步骤图解`;diagram.append(mobileDiagram,diagramImage);start.append(diagram);}const steps=node('ol');guide.steps.forEach(text=>steps.append(node('li',text)));start.append(steps);body.append(start);
    if(guide.caseImage){
    const cases=node('section',null,'workflow-guide-cases');cases.append(node('h3','官方案例图'));
    const figure=node('figure'),large=node('a'),picture=node('img');large.href=guide.caseImage.src;large.target='_blank';large.rel='noopener noreferrer';large.setAttribute('aria-label','查看案例大图');
    picture.src=guide.caseImage.src;picture.alt=guide.caseImage.caption;picture.loading='lazy';picture.decoding='async';large.append(picture);
    const credit=node('figcaption');credit.append(node('span',guide.caseImage.caption+' · 基础模型能力示例'),node('small','点击图片查看大图；第三方预设的实际效果取决于所用模型和参数。'));
    const original=sourceLink({...guide.caseImage.source,label:'查看官方来源'},sourceStatus);credit.append(original);figure.append(large,credit);cases.append(figure);body.append(cases);
    }
    if(!guide.demo.sourceOnly){
    const example=node('section',null,'workflow-guide-example');example.append(node('h3','生成示例'),node('p','依据官方用法或作者流程编写的提示词示例，不是已生成结果。','workflow-guide-muted'));
    const prompt=node('pre',guide.example),copy=node('button','复制示例提示词','workflow-guide-copy');copy.type='button';
    copy.onclick=async()=>{try{await navigator.clipboard.writeText(guide.example);copy.textContent='已复制';}catch{copy.textContent='请选中上方文字复制';}};
    example.append(prompt,copy,node('h4','预期画面'),node('p',guide.result));body.append(example,node('p',guide.note,'workflow-guide-note'));
    }
    const sources=node('section',null,'workflow-guide-sources');sources.append(node('h3',guide.demo.sourceOnly?'作者案例与版本资料':'官方案例与作者资料'));
    for(const item of guide.sources)sources.append(sourceLink(item,sourceStatus));body.append(sources,sourceStatus);
    if(option.disabled||optionData(option).ready===false)body.prepend(node('p',optionData(option).supported===false?'此工作流尚未适配，可先查看案例说明。':guide.demo.sourceOnly?'此工作流缺少资源；可查看作者案例，实际生成时按工作台提示补齐。':'此工作流缺少资源，点击生成时会自动下载并校验，可先查看和回填示例。','workflow-guide-note'));
    const foot=node('footer',null,'workflow-guide-foot'),done=node('button','知道了');done.type='button';foot.append(done);dialog.append(head,body,foot);document.body.append(dialog);
    exit.onclick=done.onclick=()=>{controller.abort();dialog.close();};dialog.addEventListener('cancel',()=>controller.abort());dialog.addEventListener('close',()=>{controller.abort();dialog.remove();(previous?.isConnected&&!menu.contains(previous)?previous:trigger).focus();afterClose?.();});dialog.showModal();
  }
  function appendRow(option,target){
      if(option.hidden)return;
      const row=node('div',null,'workflow-picker-row');row.dataset.workflowValue=option.value;row.classList.toggle('is-selected',option.selected);
      const choose=node('button',option.textContent,'workflow-picker-choice');choose.type='button';choose.disabled=option.disabled;choose.setAttribute('aria-pressed',String(option.selected));
      // 不禁用整行，资源未就绪时也能查看教程和用途。
      choose.onclick=()=>{select.value=option.value;select.dispatchEvent(new Event('change',{bubbles:true}));refresh();close(true);};
      const info=node('button','?','workflow-help-button');info.type='button';info.setAttribute('aria-label',`${optionData(option).name}使用说明`);info.title='使用教程与生成示例';info.onclick=()=>tutorial(option);
      row.append(choose,info);target.append(row);
  }
  function rows(){
    menu.replaceChildren();const heading=node('div','选择工作流 · 点击 ? 看教程','workflow-picker-menu-heading');menu.append(heading);
    for(const item of select.children){
      if(item.tagName==='OPTION'){appendRow(item,menu);continue;}
      if(![...item.children].some(option=>!option.hidden))continue;
      const group=node('div',null,'workflow-picker-group');
      group.setAttribute('role','group');group.setAttribute('aria-label',item.label);
      const options=node('div');
      if(item.dataset.collapsible){
        const toggle=node('button',item.label,'workflow-picker-group-toggle');toggle.type='button';
        const arrow=node('span','⌄');arrow.setAttribute('aria-hidden','true');toggle.append(arrow);
        options.id=`${menu.id}-optional`;toggle.setAttribute('aria-controls',options.id);
        const sync=()=>{options.hidden=!optionalExpanded;toggle.setAttribute('aria-expanded',String(optionalExpanded));};
        toggle.onclick=()=>{optionalExpanded=!optionalExpanded;sync();};
        sync();group.append(toggle);
      }else group.append(node('div',item.label,'workflow-picker-group-label'));
      for(const option of item.children)appendRow(option,options);
      group.append(options);menu.append(group);
    }
  }
  function refresh(){for(const option of select.options){const text=chineseLabel(option.textContent);if(text!==option.textContent)option.textContent=text;}caption.textContent=select.selectedOptions[0]?.textContent||'选择工作流';trigger.disabled=select.disabled;if(expanded){rows();position();}}
  function open(){if(select.disabled)return;expanded=true;optionalExpanded=Boolean(select.selectedOptions[0]?.parentElement.dataset.collapsible);rows();theme(menu);menu.hidden=false;trigger.setAttribute('aria-expanded','true');position();const choices=[...menu.querySelectorAll('.workflow-picker-choice:not(:disabled)')].filter(button=>!button.closest('[hidden]'));(choices.find(button=>button.getAttribute('aria-pressed')==='true')||choices[0])?.focus();}
  trigger.onclick=()=>expanded?close():open();help.onclick=()=>{const option=select.selectedOptions[0];if(option)tutorial(option);};
  trigger.addEventListener('keydown',event=>{if(['ArrowDown','ArrowUp'].includes(event.key)){event.preventDefault();open();}});
  menu.addEventListener('keydown',event=>{
    if(event.key==='Escape'){event.preventDefault();close(true);return;}
    if(['ArrowDown','ArrowUp','Home','End'].includes(event.key)){
      event.preventDefault();const buttons=[...menu.querySelectorAll('button:not(:disabled)')].filter(button=>!button.closest('[hidden]')),index=buttons.indexOf(document.activeElement);
      buttons[event.key==='Home'?0:event.key==='End'?buttons.length-1:(index+(event.key==='ArrowDown'?1:-1)+buttons.length)%buttons.length]?.focus();
    }
    if(event.key==='Tab')queueMicrotask(()=>{if(!menu.contains(document.activeElement))close();});
  });
  document.addEventListener('keydown',event=>{if(expanded&&event.key==='Escape'){event.preventDefault();close(true);}});
  document.addEventListener('pointerdown',event=>{if(!wrapper.contains(event.target)&&!menu.contains(event.target))close();});
  window.addEventListener('resize',()=>close());window.addEventListener('scroll',event=>{if(expanded&&event.target!==menu&&!menu.contains(event.target))position();},true);
  select.addEventListener('change',refresh);new MutationObserver(refresh).observe(select,{childList:true,subtree:true,attributes:true});
  const picker={refresh,close};mounted.set(select,picker);refresh();return picker;
}
