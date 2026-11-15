import {workflowGuide} from './workflow-guides.js';

const mounted=new WeakMap();
const node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n;};
const chineseLabel=text=>text.replace('自动：Ref2VA 四步','自动：多参考四步').replace('Ref2VA · 四步快速预览','多参考视频 · 四步快速预览');
let serial=0;
export function attachWorkflowPicker(select,{kind='图片',resolve=()=>null}={}){
  if(mounted.has(select))return mounted.get(select);
  if(!document.querySelector('[data-workflow-picker-style]')){
    const css=node('link');css.rel='stylesheet';css.href=new URL('./workflow-picker.css',import.meta.url).href;css.dataset.workflowPickerStyle='';document.head.append(css);
  }
  const label=select.getAttribute('aria-label')||`${kind}生成工作流`,wrapper=node('div',null,'workflow-picker');
  wrapper.dataset.workflowPicker=select.id||kind;select.before(wrapper);wrapper.append(select);select.classList.add('workflow-native-select');
  select.hidden=true;select.tabIndex=-1;select.setAttribute('aria-hidden','true');
  const trigger=node('button',null,'workflow-picker-trigger'),caption=node('span'),arrow=node('span','⌄','workflow-picker-arrow');arrow.setAttribute('aria-hidden','true');
  trigger.type='button';trigger.setAttribute('aria-label',label);trigger.setAttribute('aria-haspopup','dialog');trigger.setAttribute('aria-expanded','false');trigger.append(caption,arrow);
  const help=node('button','?','workflow-help-button');help.type='button';help.setAttribute('aria-label',`${label}使用说明`);help.title='查看当前工作流的用法与示例';wrapper.append(trigger,help);
  const menu=node('div',null,'workflow-picker-menu');menu.id=`workflow-menu-${++serial}`;menu.hidden=true;menu.setAttribute('role','dialog');menu.setAttribute('aria-label',`选择${label}`);trigger.setAttribute('aria-controls',menu.id);
  const tip=node('div',null,'workflow-picker-tooltip');tip.id=`workflow-tip-${serial}`;tip.hidden=true;tip.setAttribute('role','tooltip');document.body.append(menu,tip);
  let expanded=false;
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
  function hideTip(){tip.hidden=true;}
  function showTip(button,option){
    theme(tip);
    tip.textContent=(option.title||guideFor(option).short).split(/[。；]/)[0]+'。';tip.hidden=false;
    const box=button.getBoundingClientRect(),width=Math.min(320,innerWidth-24);tip.style.maxWidth=`${width}px`;
    tip.style.left=`${Math.max(12,Math.min(box.left,innerWidth-width-12))}px`;
    const height=tip.getBoundingClientRect().height;tip.style.top=`${box.bottom+height+14<innerHeight?box.bottom+7:Math.max(8,box.top-height-7)}px`;
  }
  function close(focus=false){expanded=false;menu.hidden=true;trigger.setAttribute('aria-expanded','false');hideTip();if(focus)trigger.focus();}
  function tutorial(option){
    const guide=guideFor(option),previous=document.activeElement;close();
    const dialog=node('dialog',null,'workflow-guide-dialog');dialog.setAttribute('aria-label',`${guide.title}使用教程`);
    theme(dialog);
    const head=node('header',null,'workflow-guide-head'),heading=node('div');heading.append(node('small',`${kind}工作流 · 使用教程`),node('h2',guide.title));
    const exit=node('button','×','workflow-guide-close');exit.type='button';exit.setAttribute('aria-label','关闭使用教程');head.append(heading,exit);
    const body=node('div',null,'workflow-guide-body');body.append(node('p',guide.short,'workflow-guide-intro'));
    const facts=node('div',null,'workflow-guide-facts');for(const [title,text] of [['准备素材',guide.materials],['参数起点',guide.settings]]){const card=node('section');card.append(node('h3',title),node('p',text));facts.append(card);}body.append(facts);
    const start=node('section');start.append(node('h3','三步上手'));const diagram=node('picture',null,'workflow-guide-diagram'),mobileDiagram=node('source'),diagramImage=node('img');mobileDiagram.media='(max-width:600px)';mobileDiagram.srcset=guide.diagramMobile;diagramImage.src=guide.diagram;diagramImage.alt=`${kind}工作流操作步骤图解`;diagram.append(mobileDiagram,diagramImage);start.append(diagram);const steps=node('ol');guide.steps.forEach(text=>steps.append(node('li',text)));start.append(steps);body.append(start);
    const cases=node('section',null,'workflow-guide-cases');cases.append(node('h3','官方案例图'));
    const figure=node('figure'),large=node('a'),picture=node('img');large.href=guide.caseImage.src;large.target='_blank';large.rel='noopener noreferrer';large.setAttribute('aria-label','查看案例大图');
    picture.src=guide.caseImage.src;picture.alt=guide.caseImage.caption;picture.loading='lazy';picture.decoding='async';large.append(picture);
    const credit=node('figcaption');credit.append(node('span',guide.caseImage.caption+' · 基础模型能力示例'),node('small','点击图片查看大图；第三方预设的实际效果取决于所用模型和参数。'));
    const original=node('a','查看官方来源 ↗');original.href=guide.caseImage.source.url;original.target='_blank';original.rel='noopener noreferrer';credit.append(original);figure.append(large,credit);cases.append(figure);body.append(cases);
    const example=node('section',null,'workflow-guide-example');example.append(node('h3','生成示例'),node('p','依据官方用法或作者流程编写的提示词示例，不是已生成结果。','workflow-guide-muted'));
    const prompt=node('pre',guide.example),copy=node('button','复制示例提示词','workflow-guide-copy');copy.type='button';
    copy.onclick=async()=>{try{await navigator.clipboard.writeText(guide.example);copy.textContent='已复制';}catch{copy.textContent='请选中上方文字复制';}};
    example.append(prompt,copy,node('h4','预期画面'),node('p',guide.result));body.append(example,node('p',guide.note,'workflow-guide-note'));
    const sources=node('section',null,'workflow-guide-sources');sources.append(node('h3','官方案例与作者资料'));
    for(const item of guide.sources){const link=node('a',item.label+' ↗');link.href=item.url;link.target='_blank';link.rel='noopener noreferrer';sources.append(link);}body.append(sources);
    if(option.disabled)body.prepend(node('p','此工作流目前缺少资源，可先在模型下载管理中补齐，再回来选择。','workflow-guide-note'));
    const foot=node('footer',null,'workflow-guide-foot'),done=node('button','知道了');done.type='button';foot.append(done);dialog.append(head,body,foot);document.body.append(dialog);
    exit.onclick=done.onclick=()=>dialog.close();dialog.addEventListener('close',()=>{dialog.remove();(previous?.isConnected&&!menu.contains(previous)?previous:trigger).focus();});dialog.showModal();
  }
  function rows(){
    menu.replaceChildren();const heading=node('div','选择工作流 · 悬停看简介，点击 ? 看教程','workflow-picker-menu-heading');menu.append(heading);
    for(const option of select.options){if(option.hidden)continue;
      const row=node('div',null,'workflow-picker-row');row.dataset.workflowValue=option.value;row.classList.toggle('is-selected',option.selected);
      const choose=node('button',option.textContent,'workflow-picker-choice');choose.type='button';choose.disabled=option.disabled;choose.setAttribute('aria-pressed',String(option.selected));
      // 不禁用整行，资源未就绪时也能查看教程和用途。
      row.addEventListener('pointerenter',()=>showTip(row,option));row.addEventListener('pointerleave',hideTip);
      row.addEventListener('focusin',()=>showTip(row,option));row.addEventListener('focusout',hideTip);
      choose.onclick=()=>{select.value=option.value;select.dispatchEvent(new Event('change',{bubbles:true}));refresh();close(true);};
      const info=node('button','?','workflow-help-button');info.type='button';info.setAttribute('aria-label',`${optionData(option).name}使用说明`);info.title='使用教程与生成示例';info.onclick=()=>tutorial(option);
      row.append(choose,info);menu.append(row);
    }
  }
  function refresh(){for(const option of select.options){const text=chineseLabel(option.textContent);if(text!==option.textContent)option.textContent=text;}caption.textContent=select.selectedOptions[0]?.textContent||'选择工作流';trigger.disabled=select.disabled;trigger.title=select.title||'';if(expanded){rows();position();}}
  function open(){if(select.disabled)return;expanded=true;rows();theme(menu);menu.hidden=false;trigger.setAttribute('aria-expanded','true');position();menu.querySelector('.is-selected .workflow-picker-choice:not(:disabled),.workflow-picker-choice:not(:disabled)')?.focus();}
  trigger.onclick=()=>expanded?close():open();help.onclick=()=>{const option=select.selectedOptions[0];if(option)tutorial(option);};
  trigger.addEventListener('pointerenter',()=>{const option=select.selectedOptions[0];if(option)showTip(trigger,option);});trigger.addEventListener('pointerleave',hideTip);
  trigger.addEventListener('keydown',event=>{if(['ArrowDown','ArrowUp'].includes(event.key)){event.preventDefault();open();}});
  menu.addEventListener('keydown',event=>{
    if(event.key==='Escape'){event.preventDefault();close(true);return;}
    if(['ArrowDown','ArrowUp','Home','End'].includes(event.key)){
      event.preventDefault();const buttons=[...menu.querySelectorAll('button:not(:disabled)')],index=buttons.indexOf(document.activeElement);
      buttons[event.key==='Home'?0:event.key==='End'?buttons.length-1:(index+(event.key==='ArrowDown'?1:-1)+buttons.length)%buttons.length]?.focus();
    }
    if(event.key==='Tab')queueMicrotask(()=>{if(!menu.contains(document.activeElement))close();});
  });
  document.addEventListener('pointerdown',event=>{if(!wrapper.contains(event.target)&&!menu.contains(event.target))close();});
  window.addEventListener('resize',()=>close());window.addEventListener('scroll',event=>{hideTip();if(expanded&&event.target!==menu&&!menu.contains(event.target))position();},true);
  select.addEventListener('change',refresh);new MutationObserver(refresh).observe(select,{childList:true,subtree:true,attributes:true});
  const picker={refresh,close};mounted.set(select,picker);refresh();return picker;
}
