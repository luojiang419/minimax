// Qwen2.1 接受 64～4096 的整数宽高，最长与最短边之比不超过 4。
const ASPECTS = ['1:1', '4:3', '3:4', '3:2', '2:3', '16:9', '9:16',
  '21:9', '9:21', '2:1', '1:2', '4:1', '1:4', '5:4', '4:5', '16:10', '10:16'];
const RESOLUTIONS = [['512', '512 · 预览'], ['1024', '1K'], ['2048', '2K'], ['4096', '4K · 放大']];

function presetSize(aspect, resolution) {
  const [x, y] = aspect.split(':').map(Number);
  const gcd = (a, b) => b ? gcd(b, a % b) : a;
  const divisor = gcd(x, y), unitWidth = x / divisor, unitHeight = y / divisor;
  // 输出保持精确比例；采样网格对齐由后端处理，再还原为所选输出尺寸。
  const scale = Math.floor(Math.min(Number(resolution) / Math.sqrt(unitWidth * unitHeight), 4096 / Math.max(unitWidth, unitHeight)));
  return `${unitWidth * scale}x${unitHeight * scale}`;
}

export function bindImageSizeSelectors({size, aspect, resolution, custom, width, height, hint, initialResolution, nativeModel=()=>false}) {
  let tier = '1024';
  aspect.replaceChildren(...ASPECTS.map(value => new Option(value, value)), new Option('自定义', 'custom'));

  function options(selectedSize) {
    const items = aspect.value === 'custom' ? [] : RESOLUTIONS.map(([value, label]) => {
      const dimensions = presetSize(aspect.value, value);
      const option = new Option(`${label} · ${dimensions.replace('x', '×')}`, value);
      option.dataset.size = dimensions;
      return option;
    });
    items.push(new Option('自定义宽高…', 'custom'));
    resolution.replaceChildren(...items);
    if (selectedSize) resolution.value = items.find(option => option.value === tier && option.dataset.size === selectedSize)?.value
      || items.find(option => option.dataset.size === selectedSize)?.value || 'custom';
  }

  function validate() {
    const w = Number(width.value), h = Number(height.value);
    const valid = [w, h].every(value => Number.isInteger(value) && value >= 64 && value <= 4096);
    height.setCustomValidity(valid && Math.max(w, h) / Math.min(w, h) > 4 ? '画幅比例需在 1:4～4:1 之间' : '');
    const fourK=[...resolution.options].find(o=>o.value==='4096');if(fourK)fourK.textContent=nativeModel()?'4K · 原生':'4K · 放大';
    hint.textContent = nativeModel() ? 'MiniMax Image 支持原生4K；低于4MP的请求先采样再缩小导出' : custom.hidden ? '2K 为原生采样上限，4K 放大输出' : '宽高 64～4096，比例 1:4～4:1；超过 2K 采样预算后放大输出';
  }

  function showCustom(show) {
    custom.hidden = !show;
    width.disabled = height.disabled = !show;
    validate();
  }

  function setSize(value, preferredTier) {
    const match = /^(\d{2,4})\s*[x×]\s*(\d{2,4})$/i.exec(String(value));
    const [w, h] = match ? match.slice(1).map(Number) : [1024, 1024];
    const valid = [w, h].every(n => n >= 64 && n <= 4096) && Math.max(w, h) / Math.min(w, h) <= 4;
    size.value = valid ? `${w}x${h}` : '1024x1024';
    [width.value, height.value] = size.value.split('x');
    // 旧预设的宽高可能经过网格取整，按 2% 容差找回其画幅，精确尺寸始终保留。
    const ratio = Number(width.value) / Number(height.value);
    aspect.value = ASPECTS.find(value => RESOLUTIONS.some(([level]) => presetSize(value, level) === size.value)) || ASPECTS.find(value => {
      const [x, y] = value.split(':').map(Number);
      return Math.abs(ratio / (x / y) - 1) < 0.02;
    }) || 'custom';
    const matches = aspect.value === 'custom' ? [] : RESOLUTIONS.filter(([value]) => presetSize(aspect.value, value) === size.value);
    const matched = matches.find(([value]) => value === preferredTier) || matches[0];
    tier = matched?.[0] || String([512, 1024, 2048, 4096].reduce((best, value) =>
      Math.abs(Math.log(value / Math.sqrt(Number(width.value) * Number(height.value)))) <
      Math.abs(Math.log(best / Math.sqrt(Number(width.value) * Number(height.value)))) ? value : best));
    options(size.value);
    showCustom(!matched);
  }

  function changed() {
    size.dispatchEvent(new Event('input', {bubbles: true}));
  }
  aspect.addEventListener('change', () => {
    if (aspect.value === 'custom') {
      options(); resolution.value = 'custom'; showCustom(true);
    } else {
      size.value = presetSize(aspect.value, tier);
      [width.value, height.value] = size.value.split('x');
      options(size.value); showCustom(false);
    }
    changed();
  });
  resolution.addEventListener('change', () => {
    if (resolution.value === 'custom') {
      showCustom(true); width.focus();
    } else {
      tier = resolution.value;
      size.value = presetSize(aspect.value, tier);
      [width.value, height.value] = size.value.split('x');
      showCustom(false);
    }
    changed();
  });
  for (const field of [width, height]) field.addEventListener('input', () => {
    size.value = `${width.value}x${height.value}`;
    aspect.value = 'custom'; options(); resolution.value = 'custom'; validate(); changed();
  });
  setSize(size.value, initialResolution);
  return {setSize};
}
