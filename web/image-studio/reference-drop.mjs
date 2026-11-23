// 接收来自文件夹等外部来源的文件拖放，避免浏览器直接打开图片。
export function installReferenceDrop(area, onFiles, {document=globalThis.document, window=globalThis.window}={}) {
  let depth=0;
  const hasFiles=event=>Array.from(event.dataTransfer?.types||[]).includes('Files')||Array.from(event.dataTransfer?.items||[]).some(item=>item.kind==='file');
  const clear=()=>{depth=0;area.classList.remove('is-dragover');};
  document.addEventListener('dragenter',event=>{
    if(!hasFiles(event))return;
    event.preventDefault();
    if(depth++===0){area.classList.add('is-dragover');area.scrollIntoView({block:'nearest'});}
  });
  document.addEventListener('dragover',event=>{
    if(!hasFiles(event))return;
    event.preventDefault();event.dataTransfer.dropEffect='copy';
  });
  document.addEventListener('dragleave',()=>{depth=Math.max(0,depth-1);if(!depth)clear();});
  document.addEventListener('drop',event=>{
    const files=Array.from(event.dataTransfer?.files||[]);
    if(files.length||hasFiles(event)){event.preventDefault();clear();if(files.length)onFiles(files);}
    else clear();
  });
  document.addEventListener('dragend',clear);
  window.addEventListener('blur',clear);
}
