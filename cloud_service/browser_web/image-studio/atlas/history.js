(() => {
  'use strict';

  const histories = new Map();
  const fileIds = new WeakMap();
  const MAX_UNDO = 100;
  let nextFileId = 1;
  let activeId = null;
  let blocked = false;

  function fileId(file) {
    if (!fileIds.has(file)) fileIds.set(file, nextFileId++);
    return fileIds.get(file);
  }
  function capture() {
    const files = {...state.files};
    const snapshot = {slots: structuredClone(slots), files, selected: state.selected};
    snapshot.signature = JSON.stringify(snapshot.slots) + '|' + Object.entries(files)
      .sort(([a], [b]) => Number(a) - Number(b))
      .map(([index, file]) => `${index}:${fileId(file)}`).join(',');
    return snapshot;
  }
  function current() { return histories.get(activeId); }
  function updateButtons() {
    const history = current();
    const undo = document.querySelector('#undoBtn');
    const redo = document.querySelector('#redoBtn');
    if (!undo || !redo) return;
    const local=window.atlasLocalEditor;
    const localMode=local?.shouldHandleHistory();
    undo.disabled = blocked || (localMode?!local.hasUndo():(!history || history.index === 0));
    redo.disabled = blocked || (localMode?!local.hasRedo():(!history || history.index === history.snapshots.length - 1));
    undo.title = localMode?'撤销局部修改 Ctrl+Z':`撤销 Ctrl+Z（可回退 ${history?.index || 0}/${MAX_UNDO} 步）`;
    redo.title = '重做 Ctrl+Shift+Z / Ctrl+Y';
    document.querySelector('#undoCount').textContent = localMode?'局部':`${history?.index || 0}/${MAX_UNDO}`;
  }
  function activate(documentId) {
    activeId = documentId;
    if (documentId && !histories.has(documentId)) histories.set(documentId, {snapshots:[capture()], labels:[], index:0});
    updateButtons();
  }
  function syncBaseline() {
    const history = current();
    if (history && history.index === 0 && history.snapshots.length === 1) history.snapshots[0] = capture();
    updateButtons();
  }
  function record(label) {
    const history = current();
    if (!history || blocked) return;
    const snapshot = capture();
    if (snapshot.signature === history.snapshots[history.index].signature) return;
    history.snapshots.length = history.index + 1;
    history.labels.length = history.index;
    history.snapshots.push(snapshot);
    history.labels.push(label);
    if (history.snapshots.length > MAX_UNDO + 1) {
      history.snapshots.shift();
      history.labels.shift();
    }
    history.index = history.snapshots.length - 1;
    updateButtons();
  }
  function restore(snapshot) {
    Object.values(state.urls).forEach(url => URL.revokeObjectURL(url));
    state.files = {...snapshot.files};
    state.urls = {};
    for (const [index, file] of Object.entries(state.files)) state.urls[index] = URL.createObjectURL(file);
    slots.length = 0;
    slots.push(...structuredClone(snapshot.slots));
    state.selected = Math.min(snapshot.selected, Math.max(0, slots.length - 1));
    build();
    document.dispatchEvent(new CustomEvent('atlas-history-restored', {detail:{documentId:activeId}}));
  }
  function undo() {
    if(window.atlasLocalEditor?.shouldHandleHistory()){if(!window.atlasLocalEditor.hasUndo())return false;window.atlasLocalEditor.undo();return true;}
    const history = current();
    if (blocked || !history || history.index === 0) return false;
    const label = history.labels[history.index - 1];
    history.index--;
    restore(history.snapshots[history.index]);
    updateButtons();
    toast(`已撤销：${label}`);
    return true;
  }
  function redo() {
    if(window.atlasLocalEditor?.shouldHandleHistory()){if(!window.atlasLocalEditor.hasRedo())return false;window.atlasLocalEditor.redo();return true;}
    const history = current();
    if (blocked || !history || history.index >= history.snapshots.length - 1) return false;
    const label = history.labels[history.index];
    history.index++;
    restore(history.snapshots[history.index]);
    updateButtons();
    toast(`已重做：${label}`);
    return true;
  }
  document.querySelector('#undoBtn').addEventListener('click', undo);
  document.querySelector('#redoBtn').addEventListener('click', redo);
  document.addEventListener('keydown', event => {
    if (event.isComposing || event.altKey || !(event.ctrlKey || event.metaKey)) return;
    if (event.target.closest?.('input,textarea,select,[contenteditable="true"]')) return;
    if (document.querySelector('.modal.show,#taskDetails[open]')) return;
    const key = event.key.toLowerCase();
    const action = key === 'z' ? (event.shiftKey ? redo : undo) : key === 'y' ? redo : null;
    if (action && action()) { event.preventDefault(); event.stopImmediatePropagation(); }
  }, true);
  window.atlasHistory = {activate, syncBaseline, record, undo, redo, setBlocked(value){blocked=!!value;updateButtons();}};
  document.addEventListener('atlas-local-updated',updateButtons);
  updateButtons();
})();
