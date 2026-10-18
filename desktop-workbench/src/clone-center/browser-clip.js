// BlobSource 按需读取本地文件；只将选区解码/重编码，不向服务器发送原视频。
export async function clipVideo(file,start,end,{progress=()=>{},check=()=>{}}={}) {
  if(!Number.isFinite(start)||!Number.isFinite(end)||start<0||end-start<2||end-start>15.001)
    throw new Error('请选择 2–15 秒的视频区间');
  if(!globalThis.VideoEncoder||!globalThis.AudioEncoder)
    throw new Error('当前浏览器不支持本地视频裁切，请使用最新版 Chrome 或 Edge，并通过 HTTPS 访问');
  const {Input,BlobSource,ALL_FORMATS,Output,WebMOutputFormat,BufferTarget,Conversion,QUALITY_HIGH}=await import('./vendor/mediabunny.js');
  const input=new Input({source:new BlobSource(file),formats:ALL_FORMATS});
  let conversion;
  try{
    check();
    const video=await input.getPrimaryVideoTrack();
    if(!video)throw new Error('素材没有可读取的视频轨道');
    const target=new BufferTarget();
    const output=new Output({format:new WebMOutputFormat(),target});
    conversion=await Conversion.init({input,output,tracks:'primary',trim:{start,end},
      video:{codec:'vp8',quality:QUALITY_HIGH,forceTranscode:true,allowTransformationMetadata:false},
      audio:{codec:'opus',forceTranscode:true},showWarnings:false});
    if(!conversion.isValid||conversion.discardedTracks.length)
      throw new Error('浏览器无法完整裁切此视频的音画轨道，请换用支持的 MP4/WebM 文件或更新浏览器');
    conversion.onProgress=value=>{check();progress(Math.max(0,Math.min(100,100*value)));};
    await conversion.execute();check();
    if(!target.buffer?.byteLength)throw new Error('视频裁切结果为空');
    progress(100);
    return new File([target.buffer],`${file.name.replace(/\.[^.]+$/,'')}-clip-${start.toFixed(2)}-${end.toFixed(2)}.webm`,{type:'video/webm'});
  }catch(error){
    await conversion?.cancel().catch(()=>{});
    throw error;
  }finally{input.dispose();}
}
