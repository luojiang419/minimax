/* Atlas 作品管理与审阅出入过渡。 */
(()=>{
  const reduced=matchMedia('(prefers-reduced-motion: reduce)');
  const entries=[['galleryModal','gallery-page'],['modal','review-page']].map(([id,pageClass])=>({node:document.getElementById(id),pageClass,open:false,animations:[],epoch:0,rect:null,page:false}));
  const syncBody=()=>document.body.classList.toggle('atlas-library-active',entries.some(e=>e.open||e.node.classList.contains('atlas-page-leaving')));
  function cancel(entry){entry.animations.forEach(a=>a.cancel());entry.animations=[];}
  function clearLeaving(entry){
    entry.node.classList.remove('atlas-page-leaving');entry.node.inert=false;
    for(const property of ['--atlas-page-x','--atlas-page-y','--atlas-page-w','--atlas-page-h'])entry.node.style.removeProperty(property);
    if(!entry.open&&entry.page)entry.node.classList.remove(entry.pageClass);
  }
  function update(entry){
    const {node}=entry,open=node.classList.contains('show');
    if(open===entry.open)return;
    const card=node.querySelector('.modal-card'),wasMoving=entry.animations.length>0;
    const opacity=wasMoving?getComputedStyle(node).opacity:(open?'0':'1');
    const transform=wasMoving?getComputedStyle(card).transform:(open?'translateY(16px) scale(.985)':'none');
    entry.open=open;const epoch=++entry.epoch;cancel(entry);
    if(open){
      entry.page=node.classList.contains(entry.pageClass);clearLeaving(entry);
      entry.rect=node.getBoundingClientRect();
    }else{
      // 原脚本已移除 show；临时保留页面几何，不冒充仍处于打开状态。
      if(entry.page&&entry.rect){
        node.classList.add(entry.pageClass);
        const r=entry.rect;
        for(const [key,value] of Object.entries({x:r.x,y:r.y,w:r.width,h:r.height}))node.style.setProperty('--atlas-page-'+key,value+'px');
      }
      node.classList.add('atlas-page-leaving');node.inert=true;
    }
    syncBody();node.dataset.atlasLibraryMoving='true';
    const finish=()=>{
      if(epoch!==entry.epoch)return;
      cancel(entry);if(!entry.open)clearLeaving(entry);
      node.dataset.atlasLibraryMoving='false';syncBody();
      if(!entry.open&&node.contains(document.activeElement)){
        const target=document.querySelector('#galleryModal.show #galleryClose')||document.querySelector('#historyBtn');
        if(target&&target.getClientRects().length)target.focus({preventScroll:true});
      }
    };
    if(reduced.matches){finish();return;}
    const options={duration:580,easing:'cubic-bezier(.22,1,.36,1)',fill:'both'};
    entry.animations=[node.animate([{opacity},{opacity:open?1:0}],options),card.animate([{transform},{transform:open?'none':'translateY(12px) scale(.985)'}],options)];
    Promise.all(entry.animations.map(a=>a.finished)).then(finish,()=>{});
  }
  for(const entry of entries){
    new MutationObserver(()=>update(entry)).observe(entry.node,{attributes:true,attributeFilter:['class']});
    new ResizeObserver(()=>{if(entry.open&&entry.page)entry.rect=entry.node.getBoundingClientRect();}).observe(entry.node);
    update(entry);
  }
})();
