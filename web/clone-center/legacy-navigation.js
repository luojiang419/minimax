// 独立桥接，不依赖旧版业务初始化成功；保留apiBase等连接参数。
import {mountCloneMode,openCloneMode} from './clone-mode.js';
const embedded=window.parent!==window;
mountCloneMode('classic');
let advanced=false;try{advanced=localStorage.getItem('minimax.editor-mode.v1.clone')==='advanced';}catch{}
const entry=document.getElementById('openNewClone');
function openNew(){openCloneMode('smart');}
entry?.addEventListener('click',event=>{event.preventDefault();openNew();});
function hasBatch(){try{return !!(localStorage.getItem('minimax.interval-receipt.clone')||localStorage.getItem('minimax.interval-queue.clone'));}catch{return false;}}
let recentBatch=hasBatch();
function announce(){recentBatch=hasBatch();if(embedded)window.parent.postMessage({type:'openjutsu-toolbar-state',legacy:true,advanced,recentBatch},'*');}
window.addEventListener('clone-editor-mode-change',event=>{const next=event.detail===true;if(next!==advanced||recentBatch!==hasBatch()){advanced=next;announce();}});
function theme(value){document.documentElement.dataset.theme=['ivory','pure'].includes(value)?value:'night';}
try{theme(localStorage.getItem('minimax-theme'));}catch{}
window.addEventListener('message',event=>{if(event.source!==window.parent)return;
  if(event.data?.type==='openjutsu-open-new')openNew();
  if(event.data?.type==='openjutsu-toolbar-mounted')document.documentElement.classList.add('legacy-nav-in-parent');
  if(event.data?.type==='cloud-h3-state'){theme(event.data.theme);if(event.data.openjutsuEdit?.nonce){openNew();return;}announce();}
});
window.addEventListener('load',announce);announce();
