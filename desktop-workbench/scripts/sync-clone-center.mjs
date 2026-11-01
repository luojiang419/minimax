import { existsSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';

// 桌面是全部创作页的唯一源；同步和只读检查共用同一份规则。
const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const ui = spawnSync(process.execPath, [resolve(root, 'desktop-workbench/scripts/build-model-manager.mjs'), ...process.argv.slice(2)], {stdio:'inherit'});
if (ui.error || ui.status !== 0) throw ui.error || new Error('模型管理界面同步失败');
const localPython = resolve(root, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');
const python = process.env.MINIMAX_PYTHON || (existsSync(localPython) ? localPython : process.platform === 'win32' ? 'python' : 'python3');
const sync = spawnSync(python, [resolve(root, 'scripts/sync_browser_workbench.py'), ...process.argv.slice(2)], {stdio:'inherit'});
if (sync.error || sync.status !== 0) throw sync.error || new Error('浏览器工作台同步失败');
