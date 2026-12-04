import { resolutionAspect } from './resolution-selectors.js';

const decimal = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 1, useGrouping: false });
const shanghai = new Intl.DateTimeFormat('sv-SE', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', second: '2-digit',
});
const opaqueVideo = /^(?:(?:cluster-.+?--)?(?:node|lan|lan-upscale-input)-[a-f\d]{16,}|H3-\d{8}-\d{6}-[a-f\d]{16,})(?:-[\w.-]+)?\.(?:mp4|webm|mov)$/i;

export function workCardName(work, image) {
  const names = [work.source_filename, work.filename].filter(Boolean);
  const original = names[0];
  if (image) return original || '图片作品';
  const named = names.find(name => !opaqueVideo.test(name) && !/^cluster-.+?--/.test(name));
  if (named) return named;
  const timestamp = Number(work.created_at);
  if (!Number.isFinite(timestamp) || timestamp <= 0) return 'H3 视频';
  const stamp = shanghai.format(timestamp * 1000).replace(/\D/g, '');
  const extension = original?.match(/\.(mp4|webm|mov)$/i)?.[0] || '.mp4';
  const upscale = work.isUpscaleVariant ? original?.match(/-(dlss5?-[0-9]+(?:\.[0-9]+)?x|(?:topaz-[a-z0-9-]+-|vosr2-|seedvr2-)?2x)(?=\.[^.]+$)/i)?.[1] : '';
  return `H3-${stamp.slice(0, 8)}-${stamp.slice(8)}${upscale ? '-' + upscale : ''}${extension}`;
}

export function workCardInfo(work, { image, node, elapsed }) {
  const info = document.createElement('div');
  info.className = 'work-info work-card-info';
  const heading = document.createElement('div');
  heading.className = 'work-card-heading';
  const title = document.createElement('strong');
  title.textContent = workCardName(work, image);
  title.title = work.source_filename || work.filename || title.textContent;
  const type = document.createElement('span');
  type.textContent = image ? '图片' : '视频';
  heading.append(title, type);

  const dimensions = String(work.resolution || '').match(/(\d+)\s*[x×]\s*(\d+)/i);
  const area = dimensions ? Number(dimensions[1]) * Number(dimensions[2]) / 1e6
    : Number(String(work.resolution || '').match(/([\d.]+)\s*MP/i)?.[1]);
  const duration = Number(work.duration);
  const stats = [
    ['分辨率', dimensions ? `${dimensions[1]}×${dimensions[2]}` : work.resolution],
    ['画幅', work.ratio || resolutionAspect(work.resolution)],
    ['像素量', area > 0 ? `${decimal.format(area)} MP` : ''],
    ...(!image ? [['视频时长', Number.isFinite(duration) && duration > 0 ? `${decimal.format(duration)} 秒` : '']] : []),
    ['算力节点', node],
    ['生成耗时', elapsed?.replaceAll(' ', '')],
  ];
  const grid = document.createElement('dl');
  grid.className = 'work-card-stats';
  for (const [label, value] of stats) {
    const cell = document.createElement('div');
    const term = document.createElement('dt');
    const definition = document.createElement('dd');
    term.textContent = label;
    definition.textContent = value || '—';
    definition.title = definition.textContent;
    cell.append(term, definition);
    grid.append(cell);
  }
  info.append(heading, grid);
  return info;
}

export function workCardActions(actions, buttons) {
  const more = document.createElement('div');
  more.className = 'work-card-menu';
  more.popover = 'auto';
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'work-card-more';
  toggle.textContent = '⋯';
  toggle.setAttribute('aria-label', '更多操作');
  toggle.popoverTargetElement = more;
  toggle.addEventListener('click', event => event.stopPropagation());
  for (const button of buttons) {
    if (button.dataset.action === 'download') actions.append(button);
    else if (['creation-reference', 'reference'].includes(button.dataset.action)) actions.prepend(button);
    else more.append(button);
  }
  actions.append(toggle, more);
  return more;
}
