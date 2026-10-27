import {copyFileSync,mkdirSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
const root=new URL('../../desktop-workbench/src/clone-center/vendor/ort/',import.meta.url);
mkdirSync(root,{recursive:true});
for(const name of ['ort.wasm.min.mjs','ort-wasm-simd-threaded.mjs'])copyFileSync(new URL(`node_modules/onnxruntime-web/dist/${name}`,import.meta.url),new URL(name,root));
console.log(`ONNX Runtime JS copied to ${fileURLToPath(root)}; wasm/model stay in optional verified runtime cache.`);
