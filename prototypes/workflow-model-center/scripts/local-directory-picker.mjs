import { access, readdir, realpath, stat } from 'node:fs/promises';
import { homedir } from 'node:os';
import { dirname, join, parse } from 'node:path';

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
      server.middlewares.use('/api/demo/directories', async (req, res) => {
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
          if (!(await stat(path)).isDirectory()) return reply(400, { error: '请选择文件夹，不能选择文件。' });
          const entries = await readdir(path, { withFileTypes: true });
          const folders = entries.filter(entry => entry.isDirectory())
            .sort((a, b) => a.name.localeCompare(b.name, 'zh-CN', { numeric: true }))
            .map(entry => ({ name: entry.name, path: join(path, entry.name) }));
          reply(200, { path, parent: dirname(path), root: parse(path).root, roots: await directoryRoots(), folders });
        } catch (error) {
          reply(error.code === 'ENOENT' ? 404 : 400, { error: error.code === 'EACCES' || error.code === 'EPERM'
            ? '没有权限读取该文件夹，请选择其他目录。' : '文件夹不存在或无法读取，请检查路径或选择其他目录。' });
        }
      });
    },
  };
}
