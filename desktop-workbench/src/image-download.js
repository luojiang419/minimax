// 桌面图片页通过父窗口调用原生保存；Web 使用浏览器下载。
export function bindImageDownloads(root, {invoke, base, prepare = async()=>true}) {
  window.addEventListener('message', async event=>{
    if(window.MinimaxBrowser || event.data?.type!=='image-studio-download')return;
    const frame=root.querySelector('.image-studio-frame');
    if(!frame?.hasAttribute('src') || event.source!==frame.contentWindow || event.origin!==new URL(frame.src).origin)return;
    const {nonce,imageId,filename}=event.data;
    try{
      if(!/^[a-f0-9]{32}$/.test(imageId||''))throw new Error('图片 ID 无效，请刷新后重试');
      const result=await prepare() ? await invoke('download_node_work', {
        baseUrl:await base(),output:`/api/image-studio/images/${imageId}/file`,
        suggestedFilename:typeof filename==='string'?filename:`${imageId}.png`,
      }) : {saved:false};
      event.source.postMessage({type:'image-studio-download-result',nonce,result},event.origin);
    }catch(error){event.source.postMessage({type:'image-studio-download-result',nonce,error:String(error.message||error)},event.origin);}
  });
}
