import {cameraSlots,enabledCameraSlots,cameraEnabled} from './camera-track.mjs';
import {Viewport} from './viewport.mjs';
const $=s=>document.querySelector(s),base=document.body.dataset.base;let viewport,project,role='view',time=0,playing=false,following=true,clock=performance.now(),shotMode=false,signature='',fetching=false,disposed=false;
async function command(command,value){if(role!=='control')return;const r=await fetch(base+'/commands',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({command,value})});if(!r.ok){const v=await r.json();throw new Error(v.detail||'控制指令未发送');}$('#message').textContent='已发送控制指令，等待电脑片场处理';}
function error(e){$('#error').style.display='block';$('#error').textContent=e.message;}
async function refresh(){if(fetching)return;fetching=true;try{const r=await fetch(base+'/state',{cache:'no-store'});if(!r.ok){const v=await r.json();throw new Error(v.detail||'链接已失效');}const data=await r.json();role=data.role;$('#role').textContent=role==='control'?'手机控制 · 可撤销限时授权':'只读分享';const next=JSON.stringify(data.project);if(next!==signature){project=data.project;signature=next;if(!viewport){viewport=new Viewport($('#viewport'),{onError:e=>{$('#message').textContent=e;}});viewport.tool='view';viewport.renderer.domElement.addEventListener('pointerup',()=>{following=false;if(role==='control')command('view',viewport.view()).catch(error);});}const view=viewport.view();viewport.setProject(project);viewport.setView(view);$('#name').textContent=project.name;$('#seek').max=project.duration;const available=enabledCameraSlots(project);$('#shots').innerHTML='<option value="">世界视角</option>'+available.map(s=>`<option value="${s.index}"></option>`).join('');[...$('#shots').options].slice(1).forEach((e,i)=>e.textContent=available[i].shot.name);if(viewport.cameraId&&!cameraEnabled(project,viewport.cameraId)){viewport.cameraId='';shotMode=false;}if(project.mapAttribution){$('#attribution').hidden=false;$('#attribution').href=project.mapAttribution.license;}}
    if(following&&data.live?.view){viewport.setView(data.live.view);time=Math.min(project.duration,Number(data.live.time)||0);playing=!!data.live.playing;shotMode=false;}$('#follow').classList.toggle('active',following);$('#error').style.display='none';
  }catch(e){error(e);}finally{fetching=false;}}
$('#play').onclick=()=>{playing=!playing;following=false;command(playing?'play':'pause').catch(error);};$('#home').onclick=()=>{following=false;shotMode=false;viewport?.home();command('home').catch(error);};$('#seek').oninput=()=>{time=Number($('#seek').value);following=false;playing=false;command('seek',time).catch(error);};$('#shots').onchange=()=>{const index=Number($('#shots').value);following=false;shotMode=$('#shots').value!=='';if(!shotMode){viewport.cameraId='';viewport.home();}else {time=cameraSlots(project)[index].start;viewport.cameraId=project.shots[index].id;viewport.setView(project.shots[index].from);command('shot',index).catch(error);}};$('#follow').onclick=()=>{following=!following;$('#follow').classList.toggle('active',following);};
let frameId=0;function tick(now){if(disposed || document.hidden){frameId=0;return;}const dt=Math.min(.1,(now-clock)/1000);clock=now;if(project&&viewport){if(playing){time=Math.min(project.duration,time+dt);if(time>=project.duration)playing=false;}viewport.render(time,{shot:shotMode,clean:true});$('#seek').value=time;$('#time').textContent=time.toFixed(1)+'s';$('#play').textContent=playing?'Ⅱ 暂停':'▶ 播放';$('#subtitle').textContent=(project.script||[]).filter(l=>time>=l.time&&time<l.time+l.duration).map(l=>`${l.who}：${l.text}`).join('\n');}frameId=requestAnimationFrame(tick);}
let timer;
function syncActivity(){
  clearInterval(timer);
  if(document.hidden){
    cancelAnimationFrame(frameId);
    frameId=0;
    return;
  }
  void refresh();
  timer=setInterval(refresh,1600);
  if(!frameId){
    clock=performance.now();
    frameId=requestAnimationFrame(tick);
  }
}
document.addEventListener('visibilitychange',syncActivity);
syncActivity();
addEventListener('pagehide',()=>{
  disposed=true;
  clearInterval(timer);
  cancelAnimationFrame(frameId);
  viewport?.dispose();
});
