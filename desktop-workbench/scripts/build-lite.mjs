import {mkdir,copyFile,cp} from 'node:fs/promises';
import {resolve,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
const desktop=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const out=resolve(desktop,'lite-dist');
await mkdir(out,{recursive:true});
await cp(resolve(desktop,'lite'),out,{recursive:true});
for(const name of ['remote-tasks.js','cloud-error-zh.js','task-cleanup.js','lan-client.js']) await copyFile(resolve(desktop,'src',name),resolve(out,name));
console.log('Lite 静态资源已准备：'+out);
