import {mkdir,cp,readFile,writeFile,rm,readdir} from 'node:fs/promises';
import {resolve,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
const desktop=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const out=resolve(desktop,'lite-dist');
// 只清理固定的构建输出；完整页面直接复用桌面源码。
await rm(out,{recursive:true,force:true});
await mkdir(out,{recursive:true});
await cp(resolve(desktop,'src'),out,{recursive:true});
await cp(resolve(desktop,'lite'),resolve(out,'lite'),{recursive:true});
await cp(resolve(desktop,'lite/ai-set'),resolve(out,'ai-set'),{recursive:true});
const version=JSON.parse(await readFile(resolve(desktop,'package.json'),'utf8')).version;
let html=await readFile(resolve(out,'index.html'),'utf8');
html=html.replaceAll('0.4.200',version);
html=html.replaceAll('MiniMax Studio','MiniMax Lite').replace(/<script type="module" src="\.\/demo-runtime\.js[^>]*><\/script>/,'<script type="module" src="./lite/bridge.js"></script>');
html=html.replace('</head>','<link rel="stylesheet" href="./lite/lite.css"></head>');
await writeFile(resolve(out,'index.html'),html);
for(const file of ['updater-ui.js','updater.html']){
 const path=resolve(out,file);
 await writeFile(path,(await readFile(path,'utf8')).replaceAll('MiniMax Studio','MiniMax Lite').replaceAll('MiniMax H3','MiniMax Lite'));
}
console.log('Lite 完整工作台资源已准备：'+out);

async function embedMedia(directory){
 for(const entry of await readdir(directory,{withFileTypes:true})){
  const path=resolve(directory,entry.name);
  if(entry.isDirectory())await embedMedia(path);
  else if(entry.name.endsWith('.html')&&path!==resolve(out,'index.html')&&path!==resolve(out,'updater.html')){
   const prefix=path.slice(out.length+1).split(/[\\/]/).slice(0,-1).map(()=> '..').join('/')||'.';
   let document=await readFile(path,'utf8');
   if(path===resolve(out,'ai-set/index.html'))document=document.replace('./workbench.js','./lite-workbench.js');
   document=document.replace('<head>','<head><script>window.MinimaxLite={apiBase:new URLSearchParams(location.search).get("apiBase")||parent.MinimaxLite.apiBase};</script><script type="module" src="'+prefix+'/lite/media-client.js"></script>');
   await writeFile(path,document);
  }
 }
}
await embedMedia(out);
