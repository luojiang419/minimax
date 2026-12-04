import {bundledWorkflowCatalog} from './workflow-catalog.js';

const catalogKey = (base, kind) => `minimax-workflow-choices:${kind}:${base}`;

export function offlineWorkflowChoices(base, kind, useBundled = true) {
  let cached;
  try { cached = JSON.parse(localStorage.getItem(catalogKey(base, kind))); } catch {}
  return cached || (useBundled ? bundledWorkflowCatalog : {defaults:{}, workflows:[]});
}

export function rememberWorkflowChoices(base, kind, data) {
  const {defaults, allowed_families} = data;
  const workflows = data.workflows.filter(row => row.type === kind).map(row => ({...row, ready:null}));
  try { localStorage.setItem(catalogKey(base, kind), JSON.stringify({defaults, allowed_families, workflows})); } catch {}
}

export function workflowChoiceLabel(row) {
  if (row.supported === false) return `${row.name} · 待适配`;
  if (row.ready == null) return row.name;
  return `${row.name} · ${row.ready ? '可用' : '首次生成自动补齐'}`;
}
