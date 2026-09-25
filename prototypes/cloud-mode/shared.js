(function () {
  const KEY = 'minimax-cloud-prototype-v1';
  const channel = 'BroadcastChannel' in window ? new BroadcastChannel(KEY) : null;
  const demo = {
    users: [{id:'demo',name:'星河创作者',email:'demo@example.com',points:1280,remember:true,autoLogin:false}],
    session:null, orders:[], tickets:[{id:'T-1001',userId:'demo',subject:'视频生成咨询',status:'open',messages:[{from:'user',text:'请问云端生成的视频可以下载到本机吗？',at:Date.now()-3600000},{from:'admin',text:'可以。生成完成后，在作品管理中下载原片。',at:Date.now()-3400000}]}],
    jobs:[{id:'H3-2401',userId:'demo',title:'城市夜景 · 8 秒',resolution:'768P',duration:8,cost:160,status:'done',at:Date.now()-86400000},{id:'H3-2402',userId:'demo',title:'光影人像 · 6 秒',resolution:'1080P',duration:6,cost:228,status:'running',at:Date.now()-350000}],
    adminNotes:[],settings:{theme:'night'},pool:{purchased:10000},version:1
  };
  function state(){try {const raw=localStorage.getItem(KEY);return raw?JSON.parse(raw):structuredClone(demo)}catch{return structuredClone(demo)}}
  function save(next){localStorage.setItem(KEY,JSON.stringify(next));channel?.postMessage('update');window.dispatchEvent(new Event('prototype-update'))}
  function mutate(fn){const s=state();fn(s);save(s);return s}
  function onUpdate(fn){window.addEventListener('storage',e=>{if(e.key===KEY)fn()});window.addEventListener('prototype-update',fn);channel?.addEventListener('message',fn)}
  function escape(value){return String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
  function money(n){return Number(n||0).toLocaleString('zh-CN')}
  function date(ts){return new Date(ts).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'})}
  function uid(prefix){return `${prefix}-${Date.now().toString(36).toUpperCase().slice(-6)}`}
  function toast(message){const el=document.querySelector('#toast');el.textContent=message;el.classList.add('visible');clearTimeout(toast.timer);toast.timer=setTimeout(()=>el.classList.remove('visible'),3500)}
  function modal(html){document.querySelector('#modalRoot').innerHTML=`<div class="modal-backdrop" id="backdrop"><section class="modal" role="dialog" aria-modal="true">${html}</section></div>`;document.querySelector('#backdrop').addEventListener('click',e=>{if(e.target.id==='backdrop'||e.target.closest('[data-close]'))closeModal()})}
  function closeModal(){document.querySelector('#modalRoot').innerHTML=''}
  function setTheme(theme){document.documentElement.dataset.theme=theme;mutate(s=>{s.settings.theme=theme})}
  function initTheme(){document.documentElement.dataset.theme=state().settings.theme||'night';document.querySelector('#themeBtn')?.addEventListener('click',()=>setTheme(document.documentElement.dataset.theme==='night'?'ivory':'night'))}
  window.CloudDemo={state,save,mutate,onUpdate,escape,money,date,uid,toast,modal,closeModal,initTheme,KEY};
})();
