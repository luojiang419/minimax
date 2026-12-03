const KEY = 'minimax-upscale-records';
const DLSS_SUFFIX = /-(dlss5?)-([0-9]+(?:\.[0-9]{1,2})?)x\.mp4$/i;

export function isUpscaleVideo(filename) {
  return /-2x\.mp4$/i.test(filename) || DLSS_SUFFIX.test(filename);
}

export function upscaleSourceName(filename) {
  return filename.replace(/(?:-dlss5?-[0-9]+(?:\.[0-9]{1,2})?x|(?:-topaz-[a-z0-9-]+|-vosr2|-seedvr2)?-2x)\.mp4$/i, '.mp4');
}

export function upscaleVideoLabel(filename) {
  const match = DLSS_SUFFIX.exec(filename);
  const scale = match?.[2];
  if (match?.[1].toLowerCase() === 'dlss5') return `DLSS 5 ${scale}× 超分`;
  return `${scale || '2'}× 超分`;
}
function persistRecords(records) {
  localStorage.setItem(KEY, JSON.stringify(records));
  window.__TAURI__?.core?.invoke('persist_workbench_state', {kind:'upscales',data:records}).catch(() => {});
}

export function upscaleRecords() {
  try {
    const records = JSON.parse(localStorage.getItem(KEY) || '[]');
    return Array.isArray(records) ? records : [];
  } catch { return []; }
}

export function upscaleRecord(sourceId) {
  return upscaleRecords().find(item => item.sourceId === sourceId);
}

export function saveUpscaleRecord(record) {
  const records = upscaleRecords().filter(item => item.sourceId !== record.sourceId);
  records.unshift(record);
  persistRecords(records.filter((item,index)=>index < 200 || item.returnedOutput ||
    (item.expectLocalCopy || item.returnToClient) && item.taskId && !item.taskFailed && item.status !== 'done'));
}

export function removeUpscaleRecord(sourceId) {
  persistRecords(upscaleRecords().filter(item => item.sourceId !== sourceId));
}
