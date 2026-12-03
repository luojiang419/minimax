import { watch } from 'node:fs';
import { readFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { createRequire } from 'node:module';
import { extname, isAbsolute, relative, resolve } from 'node:path';
import { parseArgs } from 'node:util';

const desktop = resolve(import.meta.dirname, '..');
const source = resolve(desktop, 'src');
const aiSet = resolve(desktop, 'ai-set');
const fixtures = resolve(desktop, '../prototypes/clone-center/assets');
const { values: { port } } = parseArgs({ options: { port: { type: 'string', default: '18788' } } });
const mime = {
  '.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8',
  '.json': 'application/json', '.svg': 'image/svg+xml', '.png': 'image/png',
  '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp',
  '.ico': 'image/x-icon', '.mp4': 'video/mp4', '.wasm': 'application/wasm',
  '.woff2': 'font/woff2', '.txt': 'text/plain; charset=utf-8',
};
const shared = new Set(['media-upload.js', 'submission-queue.js', 'cloud-error-zh.js', 'viewport.js',
  'lan-client.js', 'references.js', 'references.css', 'task-time.js']);
const preview = '/__layout-preview';
const workspace = '/api/ai-set/workspaces/workbench';
const video = { id: 'preview-video', status: 'done', media_type: 'video', filename: '布局预览.mp4',
  output: `${preview}/sample.mp4`, output_available: true, prompt: '布局预览示例视频',
  created_at: Date.now() / 1000, elapsed_seconds: 78, duration: 15, steps: 20, resolution: '960x506' };
const image = { id: 'preview-image', media_type: 'image', filename: '布局预览.jpg',
  url: `${preview}/reference-example.jpg`, prompt: '布局预览示例图片', created_at: video.created_at };
const config = { defaults: { duration: 5, steps: 20, resolution: '0.6MP 16:9 - 1056x608' },
  resolutions: ['0.6MP 16:9 - 1056x608', '0.6MP 9:16 - 608x1056', 'Square 768x768'],
  settings: { steps: 20, depth_mode: 'portrait', depth_model: 'small' }, acceleration_mode: 'standard' };
let project = null;
const api = new Map([
  ['/api/config', config], ['/api/clone/config', config],
  ['/api/status', { ready: false, h3_nodes: { ok: false }, queue: {}, works_count: 2 }],
  ['/api/job-history', { items: [video], total: 1 }], ['/api/job-stats', { completed: 1 }],
  ['/api/image-studio/images', { images: [image] }], ['/api/image-studio/images/preview-image', image],
  ['/api/ai-set/assistant/providers', { providers: [] }],
  [`${workspace}/versions`, { versions: [] }], [`${workspace}/links`, { links: [] }],
]);
let revision = Date.now();
let aiSetBundle;
const watchers = [
  watch(source, { recursive: true }, () => { revision++; }),
  watch(aiSet, (_, name) => {
    if (!name || !/\.(mjs|css)$/.test(name)) return;
    aiSetBundle = undefined;
    revision++;
  }),
];

async function buildAISet() {
  const { build } = createRequire(resolve(aiSet, 'package.json'))('esbuild');
  const { outputFiles } = await build({
    absWorkingDir: aiSet, entryPoints: ['workbench.mjs'], outdir: resolve(source, 'ai-set'),
    bundle: true, format: 'esm', target: 'chrome110', write: false, loader: { '.svg': 'text' },
    plugins: [{ name: 'ai-set-preview-three', setup(builder) {
      builder.onResolve({ filter: /^(?:three|\/static\/vendor\/js\/three-0\.160\.0\.module\.js)$/ },
        () => ({ path: './three.js', external: true }));
    } }],
  });
  return new Map(outputFiles.map(file => [extname(file.path), file.contents]));
}

function serve(req, res, status, content, type = 'application/json', headers = {}) {
  const body = ArrayBuffer.isView(content) ? content : Buffer.from(content);
  res.writeHead(status, { 'Content-Type': type, 'Content-Length': body.byteLength, ...headers });
  res.end(req.method === 'HEAD' ? undefined : body);
}

async function handle(req, res) {
  res.setHeader('Cache-Control', 'no-store');
  const url = new URL(req.url, 'http://127.0.0.1');
  const path = decodeURIComponent(url.pathname);
  const json = (data, status = 200) => serve(req, res, status, JSON.stringify(data));
  if (req.method === 'PUT' && path === workspace) {
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    ({ project } = JSON.parse(Buffer.concat(chunks)));
    return json({ project });
  }
  if (!['GET', 'HEAD'].includes(req.method)) return json({ detail: '布局预览使用示例数据，生成及服务操作请在正式工作台进行。' }, 405);
  if (path === `${preview}/revision`) return json(revision);
  if (path === `${preview}/bridge.js`) {
    return serve(req, res, 200, await readFile(resolve(import.meta.dirname, 'layout-preview-bridge.js')), mime['.js']);
  }
  if (path === workspace) return json({ project });
  if (path === '/api/works/page') {
    const media = url.searchParams.get('media_type');
    const query = (url.searchParams.get('query') || '').trim().toLowerCase();
    const items = [video, image].filter(item => (!media || media === 'all' || item.media_type === media)
      && item.filename.toLowerCase().includes(query));
    return json({ items, total: items.length });
  }
  if (path.startsWith('/api/work-thumbnail/')) {
    return serve(req, res, 200, await readFile(resolve(fixtures, 'poster.jpg')), mime['.jpg']);
  }
  if (path.startsWith('/api/')) return json(api.get(path) || { items: [], total: 0 });
  if (path === `${preview}/sample.mp4`) {
    const body = await readFile(resolve(fixtures, 'sample.mp4'));
    const range = /^bytes=(\d+)-(\d*)$/.exec(req.headers.range || '');
    if (!range) return serve(req, res, 200, body, mime['.mp4'], { 'Accept-Ranges': 'bytes' });
    const start = Number(range[1]);
    const end = Math.min(range[2] ? Number(range[2]) : body.length - 1, body.length - 1);
    if (start > end) return serve(req, res, 416, '', mime['.mp4'], { 'Content-Range': `bytes */${body.length}` });
    return serve(req, res, 206, body.subarray(start, end + 1), mime['.mp4'], {
      'Accept-Ranges': 'bytes', 'Content-Range': `bytes ${start}-${end}/${body.length}`,
    });
  }
  if (path === `${preview}/reference-example.jpg`) {
    return serve(req, res, 200, await readFile(resolve(fixtures, 'reference-example.jpg')), mime['.jpg']);
  }

  let name = path.replace(/^\/(?:assets\/)?/, '');
  if (path.endsWith('/')) name += 'index.html';
  const sharedFile = /^(?:clone-center|image-studio)\/([^/]+)$/.exec(name);
  if (shared.has(sharedFile?.[1])) name = sharedFile[1];
  const file = resolve(source, name);
  const within = relative(source, file);
  if (within.startsWith('..') || isAbsolute(within)) return json({ detail: '未找到预览资源' }, 404);
  const extension = extname(file);
  if (name === 'ai-set/workbench.js' || name === 'ai-set/workbench.css') {
    const bundle = await (aiSetBundle ??= buildAISet());
    return serve(req, res, 200, bundle.get(extension), mime[extension]);
  }
  const servedRevision = revision;
  let data = await readFile(file);
  if (extension === '.html') {
    data = data.toString('utf8').replace('</head>',
      `<script src="${preview}/bridge.js" data-revision="${servedRevision}"></script></head>`);
  }
  serve(req, res, 200, data, mime[extension] || 'application/octet-stream');
}

const server = createServer((req, res) => {
  handle(req, res).catch(error => {
    const missing = ['ENOENT', 'EISDIR', 'ENOTDIR'].includes(error.code);
    if (!missing) console.error(error);
    serve(req, res, missing ? 404 : 500, missing ? '未找到预览资源' : '预览资源加载失败', mime['.txt']);
  });
});
server.on('close', () => watchers.forEach(watcher => watcher.close()));
server.listen(Number(port), '127.0.0.1', () => {
  console.log(`工作台布局预览 http://127.0.0.1:${server.address().port}/`);
});
