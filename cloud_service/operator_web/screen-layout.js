// 按真实工作区和行高计算容量；空列表、末页与异步刷新不改变已测得的行高。
export function createScreenLayout({roots,onResize}){
  const sizes=new Map(),heights=new Map();
  let frame=0,observed=new Set();
  const size=key=>sizes.get(key)||4;
  const schedule=()=>{if(!frame)frame=requestAnimationFrame(measure)};
  const observer=new ResizeObserver(schedule);
  const mutation=new MutationObserver(schedule);
  for(const root of roots){observer.observe(root);mutation.observe(root,{childList:true,subtree:true})}
  window.addEventListener('resize',schedule);
  function measure(){
    frame=0;
    const targets=roots.flatMap(root=>[...root.querySelectorAll('[data-fit-list]')]);
    const current=new Set(targets),changes=[];
    for(const element of observed)if(!current.has(element))observer.unobserve(element);
    for(const element of targets){
      if(!observed.has(element))observer.observe(element);
      const key=element.dataset.fitList,width=element.clientWidth;
      if(width<1||element.clientHeight<1)continue;
      const table=element.querySelector('table');
      const rows=table?[...table.querySelectorAll('tbody>tr')].filter(row=>!row.querySelector('[colspan]')):[...element.children];
      const measured=Math.max(0,...rows.map(row=>row.getBoundingClientRect().height));
      const previous=heights.get(key);
      const height=Math.max(measured,previous?.width===width?previous.height:0);
      if(height)heights.set(key,{width,height});
      const rowHeight=height||Number(element.dataset.fitRowHeight)||44;
      const gap=table?0:parseFloat(getComputedStyle(element).rowGap)||0;
      const header=table?.tHead?.getBoundingClientRect().height||0;
      const capacity=Math.max(1,Math.min(Number(element.dataset.fitMax)||100,
        Math.floor((element.clientHeight-header+gap-1)/(rowHeight+gap))));
      element.dataset.fitCapacity=String(capacity);
      const before=size(key);
      if(before!==capacity){sizes.set(key,capacity);changes.push([key,before,capacity])}
    }
    observed=current;
    for(const change of changes)onResize(...change);
  }
  return {size};
}

export function preserveForm(root,render){
  const active=document.activeElement;
  const fields=[...root.querySelectorAll('input,textarea')].map(element=>({
    id:element.id,name:element.name,value:element.value,focused:element===active,
    start:element.selectionStart,end:element.selectionEnd
  }));
  render();
  for(const field of fields){
    const element=field.id?root.querySelector(`#${CSS.escape(field.id)}`)
      :field.name?root.querySelector(`[name="${CSS.escape(field.name)}"]`):null;
    if(!element)continue;
    element.value=field.value;
    if(field.focused){element.focus({preventScroll:true});try{element.setSelectionRange(field.start,field.end)}catch{}}
  }
}
