import { cpSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from 'node:child_process';

const here = dirname(fileURLToPath(import.meta.url));
const source = resolve(here, "../../web/clone-center");
const target = resolve(here, "../src/clone-center");

mkdirSync(target, { recursive: true });
for (const folder of ['clone-center','image-studio']) cpSync(resolve(here,'../src/media-upload.js'),resolve(here,'../../web',folder,'media-upload.js'));
for (const folder of ['clone-center','image-studio']) {
  cpSync(resolve(here,'../../web/submission-queue.js'),resolve(here,'../../web',folder,'submission-queue.js'));
  cpSync(resolve(here,'../src/cloud-error-zh.js'),resolve(here,'../../web',folder,'cloud-error-zh.js'));
}
cpSync(resolve(here,'../../web/task-time.js'),resolve(here,'../../web/image-studio/task-time.js'));
cpSync(resolve(here, '../src/cloud-error-zh.js'), resolve(here, '../../web/cloud-error-zh.js'));
// @ 菜单与编号规则直接复用工作台模块，克隆页副本由同步流程生成。
cpSync(resolve(here, '../src/references.js'), resolve(source, 'references.js'));
cpSync(source, target, { recursive: true, force: true });
cpSync(resolve(here, '../../web/generation-eta.js'), resolve(here, '../src/generation-eta.js'));
cpSync(resolve(here, '../../web/generation-service.js'), resolve(here, '../src/generation-service.js'));
cpSync(resolve(here, '../../web/task-time.js'), resolve(here, '../src/task-time.js'));
cpSync(resolve(here, '../../web/image-studio'), resolve(here, '../src/image-studio'), {recursive:true,force:true});
cpSync(resolve(here, '../../web/submission-queue.js'), resolve(here, '../src/submission-queue.js'));
cpSync(resolve(here, '../../web/resolution-selectors.js'), resolve(here, '../src/resolution-selectors.js'));
for (const file of ['motion.js', 'motion.css']) cpSync(resolve(here, '../../web', file), resolve(here, '../src', file));
// Web 页面使用 /assets 路由，桌面离线副本从相邻文件加载脚本和样式。
const imageIndex = resolve(here, '../src/image-studio/index.html');
writeFileSync(imageIndex, readFileSync(imageIndex, 'utf8').replaceAll('/assets/image-studio/', './'));
// 浏览器和桌面只有一份界面源；升级包递归携带生成后的 web/studio。
const root = resolve(here, '../..');
const localPython = resolve(root, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');
const python = process.env.MINIMAX_PYTHON || (existsSync(localPython) ? localPython : process.platform === 'win32' ? 'python' : 'python3');
const sync = spawnSync(python, [resolve(root, 'scripts/sync_browser_workbench.py')], {stdio:'inherit'});
if (sync.error || sync.status !== 0) throw sync.error || new Error('浏览器工作台同步失败');
