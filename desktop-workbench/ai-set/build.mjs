import { build } from 'esbuild';
import { mkdir, readFile, writeFile, copyFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { resolve } from 'node:path';

const root = import.meta.dirname;
const output = resolve(root, '../src/ai-set');
const three = resolve(root, 'third_party/three-0.160.0.module.js');
const options = { absWorkingDir: root, bundle: true, format: 'esm', target: 'chrome110',
  minify: true, charset: 'utf8', loader: { '.svg': 'text' }, outdir: output };
const threePlugin = (external) => ({
  name: 'ai-set-three',
  setup(builder) {
    builder.onResolve({ filter: /^(?:three|\/static\/vendor\/js\/three-0\.160\.0\.module\.js)$/ },
      () => external ? {path:'./three.js',external:true} : {path:three});
  },
});
const manifest = JSON.parse(await readFile(resolve(root, 'third_party/three-r160-addons/manifest.json'), 'utf8'));
for (const file of manifest.files) {
  const contents = (await readFile(resolve(root, 'third_party/three-r160-addons', file.path), 'utf8')).replace(/\r\n/g, '\n');
  if (createHash('sha256').update(contents).digest('hex') !== file.sha256) throw new Error('Three.js 资源校验失败：'+file.path);
}
if(process.argv.includes('--lite')){
  const liteOutput=resolve(root,'../lite/ai-set');
  await mkdir(liteOutput,{recursive:true});
  await build({...options,outdir:liteOutput,entryPoints:[{in:'workbench.mjs',out:'lite-workbench'}],plugins:[threePlugin(true)]});
  for(const name of ['lite-workbench.js','lite-workbench.css']){
    const path=resolve(liteOutput,name);
    await writeFile(path,(await readFile(path,'utf8')).replace(/[\t ]+$/gm,''));
  }
  process.exit(0);
}
await mkdir(output, {recursive:true});
await build({...options,entryPoints:['workbench.mjs'],plugins:[threePlugin(true)]});
await build({...options,entryPoints:['shared.mjs'],plugins:[threePlugin(false)]});
await build({...options,entryPoints:['program-worker.mjs'],external:['node:*']});
await build({...options,entryPoints:[{in:three,out:'three'}]});
const wasm = await readFile(resolve(root, 'node_modules/@jitl/quickjs-wasmfile-release-sync/dist/emscripten-module.wasm'));
await writeFile(resolve(output, 'program-runtime.wasm'), wasm);
await writeFile(resolve(output, 'program-runtime.json'), JSON.stringify({
  version: '0.31.0', sha256: createHash('sha256').update(wasm).digest('hex'), bytes: wasm.length,
}, null, 2)+'\n');
await copyFile(resolve(root, 'LICENSE-SHIYIN-AI'), resolve(output, 'LICENSE-SHIYIN-AI'));
for (const name of ['workbench.js', 'shared.js', 'three.js']) {
  const path = resolve(output, name);
  await writeFile(path, (await readFile(path, 'utf8')).replace(/[\t ]+$/gm, ''));
}
