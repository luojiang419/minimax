// BlobSource 按需读取本地文件；只将选区解码/重编码，不向服务器发送原视频。
export async function clipVideo(file,start,end,{progress=()=>{},check=()=>{},format='webm',maxDimension=0,frameRate,maxBytes=50*1024*1024}={}) {
  if(globalThis.MinimaxLite?.processVideo)return globalThis.MinimaxLite.processVideo(file,{start,end,progress,check,maxBytes,maxDimension,frameRate});
  if(!Number.isFinite(start)||!Number.isFinite(end)||start<0||end-start<2||end-start>15.001)
    throw new Error('请选择 2–15 秒的视频区间');
  if(!globalThis.VideoEncoder)
    throw new Error('当前浏览器不支持本地视频裁切，请使用最新版 Chrome 或 Edge，并通过 HTTPS 访问');
  const {Input,BlobSource,ALL_FORMATS,Output,WebMOutputFormat,Mp4OutputFormat,BufferTarget,Conversion,QUALITY_HIGH,canEncodeVideo,canEncodeAudio}=await import('./vendor/mediabunny.js');
  const input=new Input({source:new BlobSource(file),formats:ALL_FORMATS});
  let conversion;
  try{
    check();
    const video=await input.getPrimaryVideoTrack();
    if(!video)throw new Error('素材没有可读取的视频轨道');
    const audio=await input.getPrimaryAudioTrack();
    if(!await video.canDecode()||audio&&!await audio.canDecode())throw new Error('当前浏览器无法解码此视频或音轨，请转换为 H.264/AAC 后重试');
    const width=await video.getDisplayWidth(),height=await video.getDisplayHeight();
    const scale=maxDimension?Math.min(1,maxDimension/Math.max(width,height)):1;
    const size=maxDimension?{width:Math.max(2,Math.floor(width*scale/2)*2),height:Math.max(2,Math.floor(height*scale/2)*2),fit:'contain'}:{};
    let mp4=false;
    if(format==='auto')mp4=await canEncodeVideo('avc',{...size,frameRate:frameRate||30})&&(!audio||await canEncodeAudio('aac',{numberOfChannels:2,sampleRate:48000}));
    const codec=mp4?'avc':'vp8',audioCodec=mp4?'aac':'opus';
    if(!await canEncodeVideo(codec,{...size,frameRate:frameRate||30})||audio&&!await canEncodeAudio(audioCodec,{numberOfChannels:2,sampleRate:48000}))
      throw new Error('当前浏览器不支持视频转码，请使用支持 WebCodecs 的最新版 Chrome 或 Edge');
    const target=new BufferTarget();
    const output=new Output({format:mp4?new Mp4OutputFormat({fastStart:'in-memory'}):new WebMOutputFormat(),target});
    conversion=await Conversion.init({input,output,tracks:'primary',trim:{start,end},
      video:{codec,...size,...(frameRate?{frameRate}:{}),...(maxDimension?{bitrate:Math.min(4000000,Math.max(128000,Math.floor(maxBytes*8/(end-start)*.8)-128000))}:{quality:QUALITY_HIGH}),forceTranscode:true,allowTransformationMetadata:false},
      audio:{codec:audioCodec,numberOfChannels:2,sampleRate:48000,bitrate:128000,forceTranscode:true},showWarnings:false});
    if(!conversion.isValid||conversion.discardedTracks.length)
      throw new Error('浏览器无法完整裁切此视频的音画轨道，请换用支持的 MP4/WebM 文件或更新浏览器');
    conversion.onProgress=value=>{check();progress(Math.max(0,Math.min(100,100*value)));};
    await conversion.execute();check();
    if(!target.buffer?.byteLength)throw new Error('视频裁切结果为空');
    if(target.buffer.byteLength>maxBytes)throw new Error('浏览器转码结果超过容量限制，请缩短选区后重试');
    progress(100);
    return new File([target.buffer],`${file.name.replace(/\.[^.]+$/,'')}-clip-${start.toFixed(2)}-${end.toFixed(2)}.${mp4?'mp4':'webm'}`,{type:mp4?'video/mp4':'video/webm'});
  }catch(error){
    await conversion?.cancel().catch(()=>{});
    throw error;
  }finally{input.dispose();}
}
