// 独立桥接，不依赖旧版业务初始化成功；保留apiBase等连接参数。
const embedded=window.parent!==window;
const entry=document.getElementById('openNewClone');
function openNew(){const url=new URL('index.html',location.href);url.search=location.search;url.searchParams.set('openjutsu','1');location.assign(url.href);}
entry?.addEventListener('click',event=>{event.preventDefault();openNew();});
function announce(){if(embedded)window.parent.postMessage({type:'openjutsu-toolbar-state',legacy:true},'*');}
function theme(value){document.documentElement.dataset.theme=['ivory','pure'].includes(value)?value:'night';}
try{theme(localStorage.getItem('minimax-theme'));}catch{}
window.addEventListener('message',event=>{if(event.source!==window.parent)return;
  if(event.data?.type==='openjutsu-open-new')openNew();
  if(event.data?.type==='openjutsu-toolbar-mounted')document.documentElement.classList.add('legacy-nav-in-parent');
  if(event.data?.type==='cloud-h3-state'){theme(event.data.theme);announce();}
});
window.addEventListener('load',announce);announce();
