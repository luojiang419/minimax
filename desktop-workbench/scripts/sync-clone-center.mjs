import { cpSync, mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const source = resolve(here, "../../web/clone-center");
const target = resolve(here, "../src/clone-center");

mkdirSync(target, { recursive: true });
// @ 菜单与编号规则直接复用工作台模块，克隆页副本由同步流程生成。
cpSync(resolve(here, '../src/references.js'), resolve(source, 'references.js'));
cpSync(source, target, { recursive: true, force: true });
cpSync(resolve(here, '../../web/generation-eta.js'), resolve(here, '../src/generation-eta.js'));
