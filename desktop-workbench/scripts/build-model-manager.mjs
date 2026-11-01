// 固定生成资源与源码一致；普通构建无需手动进入子目录，升级包不包含 node_modules。
import{createHash}from'node:crypto';
import{existsSync,readFileSync}from'node:fs';
import{dirname,resolve}from'node:path';
import{fileURLToPath}from'node:url';
import{spawnSync}from'node:child_process';
const root=resolve(dirname(fileURLToPath(import.meta.url)),'../..'),ui=resolve(root,'desktop-workbench/model-manager-ui');
const receipt=resolve(root,'desktop-workbench/src/model-manager/source-receipt.json');
const hash=path=>createHash('sha256').update(readFileSync(path)).digest('hex');
let valid=false;
try{const data=JSON.parse(readFileSync(receipt,'utf8'));valid=Object.entries({...data.sources,...data.assets}).every(([path,expected])=>hash(resolve(root,path))===expected)}catch{}
if(!valid){
  if(process.argv.includes('--check'))throw Error('模型管理界面源码与生成资源不一致，请运行桌面构建同步');
  const npm=process.env.npm_execpath||resolve(dirname(process.execPath),'node_modules/npm/bin/npm-cli.js');
  function run(args){const result=spawnSync(process.execPath,[npm,...args],{cwd:ui,stdio:'inherit'});if(result.error||result.status!==0)throw result.error||Error('模型管理界面构建失败')}
  if(!existsSync(resolve(ui,'node_modules/vite/bin/vite.js'))){if(!existsSync(npm))throw Error('请先在 desktop-workbench/model-manager-ui 执行 npm install');run(['install','--prefer-offline','--no-audit','--no-fund'])}
  run(['run','build']);
}
