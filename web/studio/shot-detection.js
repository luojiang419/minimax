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
  const edges=[...new Set([...shots.flatMap(shot=>[shot.start_frame,shot.end_frame]),...existing.flatMap(row=>[Math.round(row.start*SHOT_FPS),Math.round(row.end*SHOT_FPS)])])].sort((a,b)=>a-b);
  const used=new Set(),names=new Set(),colors=new Set(existing.map(row=>row.colorIndex).filter(Number.isInteger));
  return edges.slice(1).map((end,index)=>{
    const first=edges[index],source=existing.find(row=>Math.round(row.start*SHOT_FPS)<=first&&Math.round(row.end*SHOT_FPS)>=end);
    const fresh=!source||used.has(source.id);
    let name=source&&!used.has(source.id)?source.name:null;
    if(!name||names.has(name)){let number=0;do{name=number<26?String.fromCharCode(65+number):String(number+1);number++;}while(names.has(name)||existing.some(row=>row.name===name));}
    names.add(name);if(source)used.add(source.id);
    let colorIndex=source?.colorIndex;if(fresh){colorIndex=0;while(colors.has(colorIndex))colorIndex++;colors.add(colorIndex);}
    return {...(source?structuredClone(source):{operation:'自定义',target:'本镜头画面',refs:[],instruction:'',preserve:['动作','镜头','构图'],edit_enabled:false}),
      id:fresh?createId():source.id,name,start:first/SHOT_FPS,end:end/SHOT_FPS,origin:'shot-detection',
      colorIndex};
  });
}

export function shotDecoderUrl(moduleUrl=import.meta.url){
  const base=new URL(moduleUrl);
  return new URL(base.pathname.endsWith('/studio/shot-detection.js')?'../clone-center/vendor/mediabunny.js':'./clone-center/vendor/mediabunny.js',base).href;
}

export async function detectVideoShots({file,url,duration},{signal,onProgress=()=>{}}={}){
  const check=()=>{if(signal?.aborted)throw new DOMException('已取消镜头探测','AbortError');};
  check();shotsFromBoundaries([],duration);
  if(!globalThis.VideoDecoder)throw new Error('当前环境不支持视频解码，请使用最新版 Chrome / Edge，并通过 HTTPS 或本机地址访问。');
  const {Input,BlobSource,UrlSource,ALL_FORMATS,VideoSampleSink}=await import(shotDecoderUrl());
  check();
  const source=file instanceof Blob?new BlobSource(file):url?new UrlSource(url,{maxCacheSize:8*1024*1024,getRetryDelay:attempt=>attempt<2?.25:null}):null;
  if(!source)throw new Error('请先导入主源视频');
  const input=new Input({source,formats:ALL_FORMATS});
  const abort=()=>input.dispose();signal?.addEventListener('abort',abort,{once:true});
  try{
    const track=await input.getPrimaryVideoTrack();check();
    if(!track||!await track.canDecode())throw new Error('浏览器无法解码此视频，请转为 H.264 MP4 后重试。');
    const canvas=typeof OffscreenCanvas==='function'?new OffscreenCanvas(96,54):Object.assign(document.createElement('canvas'),{width:96,height:54});
    const context=canvas.getContext('2d',{willReadFrequently:true});
    if(!context)throw new Error('无法读取视频画面，请更新浏览器后重试。');
    const total=Math.floor(duration*SHOT_FPS+1e-6),detector=new ShotBoundaryDetector();
    function* timestamps(){for(let frame=0;frame<total;frame++)yield frame/SHOT_FPS;}
    let frame=0,decoded=0;onProgress(0);
    for await(const sample of new VideoSampleSink(track).samplesAtTimestamps(timestamps())){
      try{check();if(sample){sample.draw(context,0,0,96,54);detector.push(frame,frameSignature(context.getImageData(0,0,96,54).data));decoded++;}}
      finally{sample?.close();}
      frame++;
      if(frame%12===0){onProgress(Math.min(99,frame/total*100));await new Promise(resolve=>setTimeout(resolve,0));check();}
    }
    check();if(!decoded)throw new Error('未能读取有效画面，请检查视频文件。');
    onProgress(100);return {schema:'studio.shots/v1',fps:SHOT_FPS,shots:detector.finish(duration)};
  }catch(error){check();throw error;}
  finally{signal?.removeEventListener('abort',abort);input.dispose();}
}
