// 镜头检测只读取源视频；不上传素材、不启动 H3，也不把生成窗口当作切镜。
export const SHOT_FPS=24;
const MIN_SHOT_FRAMES=3;
const MAX_SHOTS=1000;

export function frameSignature(rgba) {
  const pixels=rgba.length/4,histogram=new Float32Array(48),values=new Uint8Array(pixels*3);
  for(let p=0;p<pixels;p++)for(let c=0;c<3;c++){
    const value=rgba[p*4+c];values[p*3+c]=value;histogram[c*16+(value>>4)]+=1/pixels;
  }
  return {histogram,values};
}

export function frameDifference(a,b) {
  let histogram=0,spatial=0;
  for(let i=0;i<a.histogram.length;i++)histogram+=Math.abs(a.histogram[i]-b.histogram[i]);
  for(let i=0;i<a.values.length;i++)spatial+=Math.abs(a.values[i]-b.values[i]);
  return histogram/6*.65+spatial/(a.values.length*255)*.35;
}

export class ShotBoundaryDetector {
  constructor({threshold=.18}={}){this.threshold=threshold;this.recent=[];this.cuts=[];this.previous=null;this.pending=null;}
  push(frame,signature){
    if(!this.previous){this.previous=signature;return;}
    const score=frameDifference(this.previous,signature);
    let flash=false;
    if(this.pending){
      const distance=frameDifference(this.pending.before,signature);
      if(distance<this.pending.threshold*.55){this.pending=null;flash=true;}
      else if(frame-this.pending.frame>=2){
        if(distance>this.pending.threshold*.7)this.cuts.push(this.pending.frame);
        this.pending=null;
      }
    }
    const ordered=this.recent.slice().sort((a,b)=>a-b),baseline=ordered[Math.floor(ordered.length/2)]||0;
    const threshold=Math.max(this.threshold,baseline*3.2);
    if(!flash&&!this.pending&&frame-(this.cuts.at(-1)||0)>=MIN_SHOT_FRAMES&&score>=threshold)
      this.pending={frame,before:this.previous,threshold};
    this.recent.push(score);if(this.recent.length>24)this.recent.shift();
    this.previous=signature;
    if(this.cuts.length>=MAX_SHOTS)throw new Error('镜头数量过多，请缩短源视频后重新探测；未截断结果。');
  }
  finish(duration){return shotsFromBoundaries(this.cuts,duration);}
}

export function sourceShots(cuts,frameTimes,duration){
  if(!Number.isFinite(duration)||duration<=0||duration>7200||!frameTimes.length)throw new Error('源视频时长或帧时间无效');
  const boundaries=[...new Set(cuts)].filter(index=>Number.isInteger(index)&&index>0&&index<frameTimes.length).sort((a,b)=>a-b);
  if(boundaries.length>=MAX_SHOTS)throw new Error('镜头数量过多，请缩短源视频；未截断结果');
  const edges=[0,...boundaries,frameTimes.length];
  return edges.slice(1).map((end,index)=>({start_frame:edges[index],end_frame:end,start:index?frameTimes[edges[index]]:0,end:end<frameTimes.length?frameTimes[end]:duration,time_base:'source-pts'}));
}
export function sourceClock(frameTimes){
  const deltas=frameTimes.slice(1).map((time,index)=>time-frameTimes[index]).filter(value=>value>0);
  const ordered=deltas.slice().sort((a,b)=>a-b),median=ordered[Math.floor(ordered.length/2)]||1/24;
  const variable=deltas.some(value=>Math.abs(value-median)>Math.max(.0001,median*.02));
  const measured=1/median,common=[24000/1001,24,25,30000/1001,30,48,50,60000/1001,60,100,120000/1001,120,144,240];
  const fps=variable?measured:common.find(value=>Math.abs(value-measured)/value<.0005)||measured;
  return {fps,variable,frame_count:frameTimes.length,time_base:'source-pts'};
}
export function sourceFrameStep(times,value,direction,end=times.at(-1)){
  let first=0,last=times.length;
  while(first<last){const mid=(first+last)>>1;if(times[mid]<value-1e-7)first=mid+1;else last=mid;}
  if(direction>0){while(first<times.length&&times[first]<=value+1e-7)first++;return first<times.length?times[first]:end;}
  return times[Math.max(0,first-1)];
}
export async function sourceFrameCache(key,times){
  return new Promise((resolve,reject)=>{
    const open=indexedDB.open('minimax-shot-timelines-v1',1);
    open.onupgradeneeded=()=>open.result.createObjectStore('timelines');open.onerror=()=>reject(open.error);
    open.onsuccess=()=>{
      const db=open.result,tx=db.transaction('timelines',times?'readwrite':'readonly');
      const request=times?tx.objectStore('timelines').put(Float64Array.from(times),key):tx.objectStore('timelines').get(key);
      let result;request.onsuccess=()=>{result=request.result;};
      tx.oncomplete=()=>{db.close();resolve(result);};tx.onerror=tx.onabort=()=>{db.close();reject(tx.error);};
    };
  });
}
export function predictionCuts(single,many){
  const cuts=[];let start=-1,peak=-1;
  // 单帧峰值分别处理，避免 many-hot 覆盖一段快切时将几个镜头合成一个。
  for(let i=0;i<=single.length;i++){
    if(i<single.length&&single[i]>.5){if(start<0){start=i;peak=i;}if(single[i]>single[peak])peak=i;}
    else if(start>=0){cuts.push(Math.min(single.length-1,peak+1));start=-1;}
  }
  for(let i=0;i<=many.length;i++){
    if(i<many.length&&many[i]>.5){if(start<0)start=i;}
    else if(start>=0){if(!cuts.some(cut=>cut>=start&&cut<=i+1))cuts.push(Math.min(single.length-1,Math.floor((start+i-1)/2)+1));start=-1;}
  }
  return [...new Set(cuts)].sort((a,b)=>a-b);
}

export function shotsFromBoundaries(boundaries,duration){
  const total=Math.floor(duration*SHOT_FPS+1e-6);
  if(!Number.isFinite(duration)||total<1||duration>7200)throw new Error('请使用最长 2 小时、至少一帧的有效视频');
  const edges=[0];
  for(const frame of [...new Set(boundaries)].sort((a,b)=>a-b))
    if(Number.isInteger(frame)&&frame-edges.at(-1)>=MIN_SHOT_FRAMES&&total-frame>=MIN_SHOT_FRAMES)edges.push(frame);
  edges.push(total);
  return edges.slice(1).map((end,index)=>({start_frame:edges[index],end_frame:end,start:edges[index]/SHOT_FPS,end:end/SHOT_FPS}));
}

export function shotIntervals(segments,shots,{replace=false,createId=()=>crypto.randomUUID()}={}){
  const existing=replace?[]:structuredClone(segments).sort((a,b)=>a.start-b.start);
  for(let i=0;i<existing.length;i++){
    const row=existing[i];
    if(!Number.isFinite(row.start)||!Number.isFinite(row.end)||row.start<0||row.end<=row.start||row.end>shots.at(-1).end+1e-6||i&&row.start<existing[i-1].end)
      throw new Error('已有区间时间无效或重叠，请先修正，或选择重新建立镜头区间。');
  }
  const edges=[...new Set([...shots.flatMap(shot=>[shot.start,shot.end]),...existing.flatMap(row=>[row.start,row.end])])].sort((a,b)=>a-b);
  const used=new Set(),names=new Set(),colors=new Set(existing.map(row=>row.colorIndex).filter(Number.isInteger));
  return edges.slice(1).map((end,index)=>{
    const first=edges[index],source=existing.find(row=>row.start<=first+1e-9&&row.end>=end-1e-9);
    const fresh=!source||used.has(source.id);
    let name=source&&!used.has(source.id)?source.name:null;
    if(!name||names.has(name)){let number=0;do{name=number<26?String.fromCharCode(65+number):String(number+1);number++;}while(names.has(name)||existing.some(row=>row.name===name));}
    names.add(name);if(source)used.add(source.id);
    let colorIndex=source?.colorIndex;if(fresh){colorIndex=0;while(colors.has(colorIndex))colorIndex++;colors.add(colorIndex);}
    return {...(source?structuredClone(source):{operation:'自定义',target:'本镜头画面',refs:[],instruction:'',preserve:['动作','镜头','构图'],edit_enabled:false}),
      id:fresh?createId():source.id,name,start:first,end,origin:'shot-detection',
      ...(shots[0]?.time_base==='source-pts'?{time_base:'source-pts'}:{}),
      colorIndex};
  });
}

export function shotDecoderUrl(moduleUrl=import.meta.url){
  const base=new URL(moduleUrl);
  return new URL(base.pathname.endsWith('/studio/shot-detection.js')?'../clone-center/vendor/mediabunny.js':'./clone-center/vendor/mediabunny.js',base).href;
}

export async function detectVideoShots({file,url,duration},{mode='fast',signal,onProgress=()=>{},onStatus=()=>{}}={}){
  const check=()=>{if(signal?.aborted)throw new DOMException('已取消镜头探测','AbortError');};
  check();if(!Number.isFinite(duration)||duration<=0||duration>7200)throw new Error('请使用最长 2 小时的有效源视频');
  if(!globalThis.VideoDecoder)throw new Error('当前环境不支持视频解码，请使用最新版 Chrome / Edge，并通过 HTTPS 或本机地址访问。');
  const {Input,BlobSource,UrlSource,ALL_FORMATS,VideoSampleSink}=await import(shotDecoderUrl());
  check();
  const source=file instanceof Blob?new BlobSource(file):url?new UrlSource(url,{maxCacheSize:8*1024*1024,getRetryDelay:attempt=>attempt<2?.25:null}):null;
  if(!source)throw new Error('请先导入主源视频');
  const input=new Input({source,formats:ALL_FORMATS});
  const abort=()=>input.dispose();signal?.addEventListener('abort',abort,{once:true});
  let model;
  try{
    const track=await input.getPrimaryVideoTrack();check();
    if(!track||!await track.canDecode())throw new Error('浏览器无法解码此视频，请转为 H.264 MP4 后重试。');
    if(!['fast','precise'].includes(mode))throw new Error('镜头检测模式无效');
    if(mode==='precise')model=await (await import('./shot-model.js')).createShotModel({signal,onStatus});
    const width=mode==='precise'?48:96,height=mode==='precise'?27:54;
    const canvas=typeof OffscreenCanvas==='function'?new OffscreenCanvas(width,height):Object.assign(document.createElement('canvas'),{width,height});
    const context=canvas.getContext('2d',{willReadFrequently:true});
    if(!context)throw new Error('无法读取视频画面，请更新浏览器后重试。');
    const detector=new ShotBoundaryDetector(),times=[],single=[],many=[],buffer=[];let bufferStart=0,nextWindow=0;
    const infer=async(final=false)=>{
      while(model&&(final?nextWindow<times.length:nextWindow+75<=times.length)){
        const batch=new Uint8Array(100*48*27*3);
        for(let i=0;i<100;i++){
          const index=Math.max(0,Math.min(times.length-1,nextWindow+i-25));
          batch.set(buffer[index-bufferStart],i*48*27*3);
        }
        onStatus(`TransNet V2 · 分析 ${Math.min(nextWindow+50,times.length)} 帧`);
        const output=await model.predict(batch);check();
        for(let i=0;i<Math.min(50,times.length-nextWindow);i++){single[nextWindow+i]=output.single[25+i];many[nextWindow+i]=output.many[25+i];}
        nextWindow+=50;
        const discard=Math.max(0,nextWindow-25-bufferStart);buffer.splice(0,discard);bufferStart+=discard;
      }
    };
    let decoded=0;onProgress(0);onStatus(mode==='precise'?'TransNet V2 · 读取源帧':'快速检测 · 读取源帧');
    for await(const sample of new VideoSampleSink(track).samples()){
      try{
        check();
        if(sample.timestamp+sample.duration<=0)continue;
        const timestamp=Math.max(0,sample.timestamp);
        if(timestamp>=duration+.001)throw new Error('视频声明时长小于实际帧时间，请重新封装文件后探测；未丢弃末尾镜头。');
        if(times.length&&timestamp<=times.at(-1))continue;
        sample.draw(context,0,0,width,height);const pixels=context.getImageData(0,0,width,height).data;
        if(model){const rgb=new Uint8Array(width*height*3);for(let i=0;i<width*height;i++){rgb[i*3]=pixels[i*4];rgb[i*3+1]=pixels[i*4+1];rgb[i*3+2]=pixels[i*4+2];}buffer.push(rgb);}
        else detector.push(times.length,frameSignature(pixels));
        times.push(timestamp);decoded++;
      }
      finally{sample?.close();}
      await infer();
      if(decoded%12===0){onProgress(Math.min(99,times.at(-1)/duration*100));await new Promise(resolve=>setTimeout(resolve,0));check();}
    }
    check();if(!decoded)throw new Error('未能读取有效画面，请检查视频文件。');
    await infer(true);check();
    const clock=sourceClock(times),cuts=model?predictionCuts(single,many):detector.cuts;
    onProgress(100);return {schema:'studio.shots/v2',mode,clock,frame_times:times,fps:clock.fps,shots:sourceShots(cuts,times,duration)};
  }catch(error){check();throw error;}
  finally{model?.close();signal?.removeEventListener('abort',abort);input.dispose();}
}
