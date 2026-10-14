import { cpSync, mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const source = resolve(here, "../../web/clone-center");
const target = resolve(here, "../src/clone-center");

mkdirSync(target, { recursive: true });
cpSync(source, target, { recursive: true, force: true });
cpSync(resolve(here, '../../web/generation-eta.js'), resolve(here, '../src/generation-eta.js'));
