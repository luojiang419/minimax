import {Muxer,ArrayBufferTarget} from 'mp4-muxer';

// 时间戳来自原生时间轴，编码器启动或设备快慢都不改变片长。
export async function recordVideo({canvas,durationSeconds,renderFrame},{signal,onProgress=()=>{}}={}) {
  if(!Number.isFinite(durationSeconds)||durationSeconds<=0||durationSeconds>300)throw new Error('视频时长必须大于 0 且不超过 300 秒');
  if(typeof VideoEncoder==='undefined'||typeof VideoFrame==='undefined')throw new Error('当前环境不支持精确 MP4 导出，请更新 WebView2 或浏览器');
  signal?.throwIfAborted();
  const width=canvas.width,height=canvas.height,fps=30;
  const config={codec:'avc1.420028',width,height,bitrate:6000000,framerate:fps,avc:{format:'avc'}};
  if(!(await VideoEncoder.isConfigSupported(config)).supported)throw new Error('当前环境不支持 H.264 编码，请更新 WebView2 或浏览器');
  const capture=document.createElement('canvas');capture.width=width;capture.height=height;
  const context=capture.getContext('2d',{alpha:false});
  if(!context)throw new Error('无法创建视频输出画布');
  const target=new ArrayBufferTarget(),muxer=new Muxer({target,video:{codec:'avc',width,height,frameRate:fps},fastStart:'in-memory',firstTimestampBehavior:'offset'});
  let bytes=0,failure;
  const encoder=new VideoEncoder({
    output(chunk,meta){
      try{bytes+=chunk.byteLength;if(bytes>100*1024*1024)throw new Error('视频超过 100 MB，请缩短时长');muxer.addVideoChunk(chunk,meta);}
      catch(error){failure=error;}
    },error(error){failure=error;},
  });
  const frames=Math.max(1,Math.round(durationSeconds*fps)),deadline=Date.now()+600000;
  try{
    encoder.configure(config);
    for(let index=0;index<frames;index++){
      signal?.throwIfAborted();if(failure)throw failure;if(Date.now()>deadline)throw new Error('视频导出超时，请缩短时长后重试');
      renderFrame(index/fps);context.drawImage(canvas,0,0);
      const frame=new VideoFrame(capture,{timestamp:Math.round(index*1_000_000/fps),duration:Math.round(1_000_000/fps)});
      try{encoder.encode(frame,{keyFrame:index%60===0});}finally{frame.close();}
      onProgress(Math.round((index+1)/frames*90));
      if(encoder.encodeQueueSize>4)await encoder.flush();
      // 让出主线程处理取消和界面事件，采样时间不使用设备的墙钟。
      await new Promise(resolve=>setTimeout(resolve,0));
    }
    await encoder.flush();signal?.throwIfAborted();if(failure)throw failure;
    muxer.finalize();
    const blob=new Blob([target.buffer],{type:'video/mp4'});
    if(!blob.size||blob.size>100*1024*1024)throw new Error('视频内容为空或超过 100 MB');
    return blob;
  }finally{if(encoder.state!=='closed')encoder.close();capture.width=0;capture.height=0;}
}
