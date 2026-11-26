/* 隔离演示：把原生成版本组件的预览放入主操作区，不改写编辑像素。 */
window.AtlasVersionViewer={create({area,preview,list,beforeOpen}){
  const viewer=document.createElement('section');viewer.id='atlasVersionViewer';viewer.hidden=true;viewer.setAttribute('aria-label','生成版本大图浏览');
  viewer.innerHTML='<header class="version-top"><button type="button" id="atlasVersionBack">‹ 返回编辑</button></header><div id="atlasVersionStage" tabindex="0" aria-label="版本大图，可滚轮缩放与拖拽"><div id="atlasVersionFrames"></div><p id="atlasVersionNotice" role="status"></p><button id="atlasVersionRetry" type="button" hidden>重新载入</button></div><footer class="version-bottom"><div><button id="atlasVersionPrev" type="button" aria-label="上一个版本">‹ 上一个</button><span id="atlasVersionPosition"></span><button id="atlasVersionNext" type="button" aria-label="下一个版本">下一个 ›</button></div><div><button id="atlasVersionOut" type="button" aria-label="缩小版本">−</button><output id="atlasVersionZoom">100%</output><button id="atlasVersionIn" type="button" aria-label="放大版本">＋</button><button id="atlasVersionFit" type="button">适配</button></div></footer>';
  area.append(viewer);viewer.querySelector('.version-top').append(preview);
  const q=s=>viewer.querySelector(s),stage=q('#atlasVersionStage'),frames=q('#atlasVersionFrames'),notice=q('#atlasVersionNotice'),reduce=matchMedia('(prefers-reduced-motion: reduce)');
  const nativeClose=preview.querySelector('.atlas-queue-close'),source=preview.querySelector('img');
  let active=false,closing=false,epoch=0,desired='',current=null,closeTimer=0,syncFrame=0,drag=null,zoom=1,panX=0,panY=0;
  const duration=()=>reduce.matches?0:580;
  const jobs=()=>[...list.querySelectorAll('.atlas-queue-job')];
  const selected=()=>list.querySelector('.atlas-queue-job.selected');
  function controls(){const items=jobs(),index=items.indexOf(selected());q('#atlasVersionPosition').textContent=index<0?'':`${index+1} / ${items.length}`;q('#atlasVersionPrev').disabled=index<=0;q('#atlasVersionNext').disabled=index<0||index>=items.length-1;}
  function browse(offset){const items=jobs(),index=items.indexOf(selected()),next=items[index+offset];if(index>=0&&next)next.click();}
  function transform(){if(current)current.querySelector('img').style.transform=`translate(${panX}px,${panY}px) scale(${zoom})`;q('#atlasVersionZoom').textContent=Math.round(zoom*100)+'%';}
  function setZoom(next,x,y){next=Math.max(.25,Math.min(8,next));if(x!==undefined){const r=stage.getBoundingClientRect(),dx=x-r.left-r.width/2,dy=y-r.top-r.height/2,ratio=next/zoom;panX=dx-(dx-panX)*ratio;panY=dy-(dy-panY)*ratio;}zoom=next;transform();}
  function open(){
    clearTimeout(closeTimer);closing=false;if(active){viewer.classList.add('version-visible');return;}active=true;beforeOpen();viewer.hidden=false;viewer.dataset.loading='true';area.classList.add('atlas-version-mode');document.body.classList.add('atlas-version-reading');
    // 先提交初态，使首次进入与中途反向退出都从当前视觉状态接续。
    viewer.getBoundingClientRect();viewer.classList.add('version-visible');
  }
  function close(){
    if(!active||closing)return;closing=true;epoch++;desired='';viewer.dataset.loading='false';viewer.classList.remove('version-visible');viewer.classList.remove('version-dragging');drag=null;
    closeTimer=setTimeout(()=>{if(!closing)return;active=false;closing=false;viewer.hidden=true;area.classList.remove('atlas-version-mode');document.body.classList.remove('atlas-version-reading');frames.replaceChildren();current=null;zoom=1;panX=panY=0;const button=selected();if(viewer.contains(document.activeElement))button?.focus({preventScroll:true});},duration());
  }
  async function sync(force=false){
    controls();if(!preview.classList.contains('show')){close();return;}
    const id=selected()?.dataset.jobId||'',src=source.getAttribute('src')||'',key=id+'\n'+src;
    if(!force&&active&&!closing&&desired===key)return;
    open();desired=key;const token=++epoch;viewer.dataset.loading='true';q('#atlasVersionRetry').hidden=true;notice.textContent=src?'正在载入版本…':'这个版本暂时没有可浏览的图片';
    if(!src){viewer.dataset.loading='false';frames.replaceChildren();current=null;return;}
    try{
      const img=new Image();img.alt=preview.querySelector('.atlas-queue-preview-copy b').textContent||'生成版本';img.draggable=false;img.src=src;await img.decode();
      if(token!==epoch||!preview.classList.contains('show'))return;
      const frame=document.createElement('div');frame.className='version-frame';frame.append(img);frames.append(frame);const old=current;current=frame;zoom=1;panX=panY=0;transform();
      frame.getBoundingClientRect();old?.classList.remove('version-current');frame.classList.add('version-current');
      viewer.dataset.loading='false';viewer.dataset.versionId=id;notice.textContent='';
      if(old)setTimeout(()=>{if(old!==current)old.remove();},duration());
    }catch(error){if(token!==epoch)return;viewer.dataset.loading='false';notice.textContent=current?'版本图片加载失败，仍显示上一版本。':'版本图片加载失败，请重试或选择其他版本。';q('#atlasVersionRetry').hidden=false;}
  }
  function schedule(){cancelAnimationFrame(syncFrame);syncFrame=requestAnimationFrame(()=>sync());}
  new MutationObserver(schedule).observe(preview,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['class','src']});
  new MutationObserver(()=>{controls();if(active)schedule();}).observe(list,{subtree:true,childList:true,attributes:true,attributeFilter:['class']});
  q('#atlasVersionBack').onclick=()=>nativeClose.click();q('#atlasVersionPrev').onclick=()=>browse(-1);q('#atlasVersionNext').onclick=()=>browse(1);q('#atlasVersionRetry').onclick=()=>sync(true);
  q('#atlasVersionIn').onclick=()=>setZoom(zoom*1.2);q('#atlasVersionOut').onclick=()=>setZoom(zoom/1.2);q('#atlasVersionFit').onclick=()=>{zoom=1;panX=panY=0;transform();};
  for(const type of ['pointerdown','wheel','click'])viewer.addEventListener(type,e=>e.stopPropagation());
  viewer.addEventListener('keydown',e=>{if(e.code==='Space')e.stopPropagation();});
  stage.addEventListener('wheel',e=>{e.preventDefault();setZoom(zoom*(e.deltaY<0?1.12:1/1.12),e.clientX,e.clientY);},{passive:false});
  stage.addEventListener('pointerdown',e=>{if(e.button!==0||e.target.closest('button'))return;e.preventDefault();drag={x:e.clientX,y:e.clientY,panX,panY,moved:false,onImage:!!e.target.closest('img')};stage.setPointerCapture(e.pointerId);});
  stage.addEventListener('pointermove',e=>{if(!drag)return;if(Math.hypot(e.clientX-drag.x,e.clientY-drag.y)>4)drag.moved=true;if(!drag.moved)return;viewer.classList.add('version-dragging');panX=drag.panX+e.clientX-drag.x;panY=drag.panY+e.clientY-drag.y;transform();});
  function endDrag(e){if(!drag)return;const point=drag;drag=null;viewer.classList.remove('version-dragging');if(stage.hasPointerCapture(e.pointerId))stage.releasePointerCapture(e.pointerId);if(e.type==='pointerup'&&!point.moved&&!point.onImage&&!e.target.closest('button'))nativeClose.click();}
  stage.addEventListener('pointerup',endDrag);stage.addEventListener('pointercancel',endDrag);
  window.addEventListener('keydown',e=>{if(!active||document.querySelector('.modal.show,dialog[open]'))return;if(e.key==='Escape'){e.preventDefault();e.stopImmediatePropagation();nativeClose.click();return;}if(/INPUT|TEXTAREA|SELECT/.test(e.target.tagName))return;if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();e.stopImmediatePropagation();browse(e.key==='ArrowLeft'?-1:1);}},true);
  document.addEventListener('atlas-document-changed',()=>{if(active)nativeClose.click();});
  document.addEventListener('click',e=>{if(active&&e.target.closest('.canvas-toolbar'))nativeClose.click();},true);
  schedule();return{close:()=>nativeClose.click()};
}};
