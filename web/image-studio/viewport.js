// 地址栏和软键盘改变可见高度时，主页面和 iframe 使用相同的尺寸规则。
let scheduled = false;
function updateViewport() {
  scheduled = false;
  const viewport = window.visualViewport;
  if (viewport && Math.abs(viewport.scale - 1) > .01) return;
  const height = Math.round(viewport?.height || window.innerHeight);
  document.documentElement.style.setProperty('--app-height', `${height}px`);
  const focused = document.activeElement?.matches('input,textarea,[contenteditable="true"],iframe');
  document.documentElement.classList.toggle('keyboard-open', Boolean(focused && window.innerHeight - height > 120));
}
function schedule() {
  if (scheduled) return;
  scheduled = true;
  requestAnimationFrame(updateViewport);
}
window.visualViewport?.addEventListener('resize', schedule, {passive:true});
window.addEventListener('resize', schedule, {passive:true});
document.addEventListener('focusin', schedule);
document.addEventListener('focusout', schedule);
updateViewport();
