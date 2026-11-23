import { access, readdir, realpath, stat } from 'node:fs/promises';
import { homedir } from 'node:os';
import { basename, dirname, extname, join, parse, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const modelExtensions = new Set(['.safetensors', '.gguf', '.ckpt', '.pt', '.pth', '.bin']);

export function backendModelDirectory(environment = process.env, root = fileURLToPath(new URL('../../../', import.meta.url))) {
  let backend = environment.MINIMAX_COMFY_DIR?.trim() || join(root, 'vendor', 'ComfyUI');
  if (backend === '~' || /^~[\\/]/.test(backend)) backend = join(homedir(), backend.slice(1));
  return resolve(root, backend, 'models');
}

async function directoryRoots() {
  if (process.platform !== 'win32') return ['/'];
  const candidates = Array.from({ length: 26 }, (_, i) => `${String.fromCharCode(65 + i)}:\\`);
  const results = await Promise.allSettled(candidates.map(async path => { await access(path); return path; }));
  return results.filter(result => result.status === 'fulfilled').map(result => result.value);
}

// Only directory names are read. This preview never creates, moves, or deletes files.
export function localDirectoryPicker() {
  return {
    name: 'local-model-directory-picker',
    configureServer(server) {
      server.middlewares.use('/api/demo', async (req, res, next) => {
        const action = req.url.split('?')[0];
        if (!['/directories', '/inspect-model', '/backend-defaults'].includes(action)) return next();
        const reply = (status, body) => {
          res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
          res.end(JSON.stringify(body));
        };
        if (!['127.0.0.1', '::1', '::ffff:127.0.0.1'].includes(req.socket.remoteAddress)) {
          return reply(403, { error: '仅支持在本机预览中选择文件夹。' });
        }
        if (req.headers.origin) {
          try {
            if (new URL(req.headers.origin).host !== req.headers.host) return reply(403, { error: '不允许跨站调用。' });
          } catch { return reply(403, { error: '请求来源无效。' }); }
        }
        if (action === '/backend-defaults') {
          if (req.method !== 'GET') return reply(405, { error: '请求方式无效。' });
          return reply(200, { modelDirectory: backendModelDirectory() });
        }
        if (req.method !== 'POST') return reply(405, { error: '请使用选择文件夹按钮。' });
        let data;
        try {
          const chunks = [];
          let length = 0;
          for await (const chunk of req) {
            length += chunk.length;
            if (length > 8192) return reply(413, { error: '目录路径过长。' });
            chunks.push(chunk);
          }
          data = JSON.parse(Buffer.concat(chunks).toString('utf8') || '{}');
          if (typeof data.path !== 'string' || data.path.includes('\0')) throw new Error('Invalid path');
        } catch { return reply(400, { error: '目录路径无效。' }); }
        try {
          const path = await realpath(data.path.trim() || homedir());
          if (action === '/inspect-model') {
            const details = await stat(path);
            if (!details.isFile() || !modelExtensions.has(extname(path).toLowerCase())) {
              return reply(400, { error: '请选择 safetensors、GGUF 或其他支持的模型文件。' });
            }
            return reply(200, { path, name: basename(path), size: details.size, modified: details.mtimeMs });
          }
          if (!(await stat(path)).isDirectory()) return reply(400, { error: '请选择文件夹，不能选择文件。' });
          const entries = await readdir(path, { withFileTypes: true });
          const folders = entries.filter(entry => entry.isDirectory())
            .sort((a, b) => a.name.localeCompare(b.name, 'zh-CN', { numeric: true }))
            .map(entry => ({ name: entry.name, path: join(path, entry.name) }));
          const files = data.withModels ? entries.filter(entry => entry.isFile() && modelExtensions.has(extname(entry.name).toLowerCase()))
            .sort((a, b) => a.name.localeCompare(b.name, 'zh-CN', { numeric: true }))
            .map(entry => ({ name: entry.name, path: join(path, entry.name) })) : [];
          reply(200, { path, parent: dirname(path), root: parse(path).root, roots: await directoryRoots(), folders, files });
        } catch (error) {
          reply(error.code === 'ENOENT' ? 404 : 400, { roots: await directoryRoots(), error: error.code === 'EACCES' || error.code === 'EPERM'
            ? '没有权限读取该位置，请选择其他目录。' : '文件或文件夹不存在，请检查路径或选择其他位置。' });
        }
      });
    },
  };
}
