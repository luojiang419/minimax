/* 普通文本图层：仅在现有图像上排版文字，预览与导出共用同一渲染器。 */
(() => {
  'use strict';
  window.createAtlasTextRenderer=fonts=>{
    const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d');
  function fontFor(layer, size) {
    const family = fonts.get(layer.font)?.family || 'sans-serif';
    return `${layer.bold ? '700' : '400'} ${size}px ${family === 'sans-serif' ? family : '"' + family + '"'}`;
  }
  function layout(layer) {
    const padding = Math.max(2, Math.min(layer.w, layer.h) * .035), width = layer.w - padding * 2, height = layer.h - padding * 2;
    function wrap(size) {
      ctx.font = fontFor(layer, size);
      const lines = [];
      for (const paragraph of layer.text.replace(/\r\n?/g, '\n').split('\n')) {
        let line = '';
        for (const char of Array.from(paragraph)) {
          if (line && ctx.measureText(line + char).width > width) { lines.push(line); line = char; }
          else line += char;
        }
        lines.push(line);
      }
      return lines;
    }
    let size = layer.size, lines = wrap(size);
    if (layer.autoFit) {
      let low = 4, high = layer.size;
      for (let i = 0; i < 12; i++) {
        const mid = (low + high) / 2, check = wrap(mid);
        const fits = check.length * mid * layer.lineHeight <= height && check.every(line => ctx.measureText(line).width <= width);
        if (fits) low = mid; else high = mid;
      }
      size = Math.floor(low * 10) / 10; lines = wrap(size);
    }
    return { size, lines, padding, lineStep: size * layer.lineHeight, height };
  }
    return {
      canvas,
      resize(width,height){canvas.width=width;canvas.height=height;},
      paint(base,layers){
        ctx.clearRect(0,0,canvas.width,canvas.height);ctx.drawImage(base,0,0,canvas.width,canvas.height);
        const sizes={};
        for(const layer of layers){
          if(!layer.visible)continue;
          const info=layout(layer);sizes[layer.id]=info.size;
          ctx.save();ctx.beginPath();ctx.rect(layer.x,layer.y,layer.w,layer.h);ctx.clip();
          ctx.font=fontFor(layer,info.size);ctx.fillStyle=layer.color;ctx.textBaseline='middle';ctx.textAlign=layer.align;
          const x=layer.align==='left'?layer.x+info.padding:layer.align==='right'?layer.x+layer.w-info.padding:layer.x+layer.w/2;
          const y=layer.y+info.padding+info.lineStep/2;
          info.lines.forEach((line,i)=>ctx.fillText(line,x,y+i*info.lineStep));ctx.restore();
        }
        return sizes;
      }
    };
  };
})();
