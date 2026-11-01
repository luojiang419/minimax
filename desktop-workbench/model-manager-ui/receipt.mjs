import{createHash}from'node:crypto';
import{readFileSync,readdirSync,writeFileSync}from'node:fs';
import{resolve,relative}from'node:path';
import{fileURLToPath}from'node:url';
const directory=fileURLToPath(new URL('.',import.meta.url)),root=resolve(directory,'../..'),output=resolve(directory,'../src/model-manager');
const hash=path=>createHash('sha256').update(readFileSync(path)).digest('hex');
const sources=Object.fromEntries(['main.jsx','bridge.js','base.css','style.css','vite.config.js','index.html','package.json','package-lock.json','receipt.mjs'].map(name=>{const path=resolve(directory,name);return[relative(root,path).replaceAll('\\','/'),hash(path)]}));
function entries(directory){return readdirSync(directory,{withFileTypes:true}).flatMap(item=>item.isDirectory()?entries(resolve(directory,item.name)):item.name==='source-receipt.json'?[]:[resolve(directory,item.name)])}
for(const name of ['index.html','demo-runtime.js','workflow-manager.js','image-studio/app.js','image-studio/workflow-options.js']){const path=resolve(directory,'../src',name);sources[relative(root,path).replaceAll('\\','/')]=hash(path)}
const assets=Object.fromEntries(entries(output).map(path=>[relative(root,path).replaceAll('\\','/'),hash(path)]));
writeFileSync(resolve(output,'source-receipt.json'),JSON.stringify({schema:1,sources,assets},null,2)+'\n');
