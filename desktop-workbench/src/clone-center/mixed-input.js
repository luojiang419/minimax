// 进阶模式复用现有源视频和图片槽，简洁模式恢复原节点与事件。
export function classifyMixedFiles(files, imageCount = 0) {
  const videos=[], images=[];
  for (const file of Array.from(files)) {
    if (file.type.startsWith('video/') || /\.(mp4|webm|mov|m4v)$/i.test(file.name)) videos.push(file);
    else if (file.type.startsWith('image/') || /\.(png|jpe?g|webp|jfif)$/i.test(file.name)) images.push(file);
    else throw new Error('请选择视频或图片文件。');
  }
  if (videos.length > 1) throw new Error('一次请选择一个主源视频，可同时添加多张参考图片。');
  if (imageCount + images.length > 9) throw new Error('最多添加 9 张参考图片，请减少本次选择。');
  return {video:videos[0] || null, images};
}

export class CloneMixedInput {
  constructor(options) {
    this.options=options;
    this.panel=options.panel;
    this.root=document.createElement('section');this.root.className='clone-mixed-input';this.root.hidden=true;
    this.root.setAttribute('aria-label','视频与图片混合素材');
    this.root.innerHTML='<div class="clone-mixed-summary"><span>混合输入</span><small data-mixed-count></small></div><div class="clone-mixed-grid" aria-label="混合拖入视频和图片"><div class="clone-mixed-video"><span class="clone-mixed-badge">视频 1 · 主源</span><button type="button" class="clone-mixed-video-name" data-mixed-replace></button></div><button type="button" class="clone-mixed-add" data-mixed-add><span aria-hidden="true">＋</span><span>添加素材</span></button></div><div class="clone-mixed-errors"></div><small class="clone-mixed-hint">可一起选入或拖入视频、图片</small><input type="file" accept="video/*,image/*,.mp4,.webm,.mov,.m4v,.jfif" multiple hidden data-mixed-files />';
    this.panel.querySelector('.guide-scroll').append(this.root);
    this.input=this.root.querySelector('[data-mixed-files]');
    this.root.querySelector('[data-mixed-add]').onclick=()=>this.input.click();
    this.root.querySelector('[data-mixed-replace]').onclick=()=>options.videoInput.click();
    this.input.onchange=event=>{const files=Array.from(event.target.files);event.target.value='';this.receive(files);};
    options.bindDrop(this.root,files=>this.receive(files));
    this.root.addEventListener('drop',event=>{
      const files=Array.from(event.dataTransfer?.files || []);if(!files.length)return;
      event.preventDefault();event.stopImmediatePropagation();
      this.root.classList.remove('is-file-dragging');this.root.querySelectorAll('.is-file-dragging').forEach(el=>el.classList.remove('is-file-dragging'));
      this.receive(files);
    },true);
    this.nodes=[options.video,options.images,...options.errors].map(node=>{
      const anchor=document.createComment('mixed-input-original-position');node.before(anchor);
      return {node,anchor};
    });
  }
  async receive(files) {
    if (!files.length) return;
    try {
      const batch=classifyMixedFiles(files,this.options.getState().imageCount);
      if(batch.video)await this.options.importVideo(batch.video);
      if(batch.images.length)await this.options.importImages(batch.images);
    } catch(error) {this.options.notify(error.message || '素材读取失败，请重试。');}
  }
  sync(enabled) {
    this.root.hidden=!enabled;this.panel.classList.toggle('uses-mixed-input',enabled);
    if(enabled){
      const source=this.root.querySelector('.clone-mixed-video');
      if(this.nodes[0].node.parentElement!==source)source.insertBefore(this.nodes[0].node,source.firstChild);
      const grid=this.root.querySelector('.clone-mixed-grid');
      if(this.nodes[1].node.parentElement!==grid)grid.insertBefore(this.nodes[1].node,this.root.querySelector('[data-mixed-add]'));
      for(const {node} of this.nodes.slice(2))if(node.parentElement!==this.root.querySelector('.clone-mixed-errors'))this.root.querySelector('.clone-mixed-errors').append(node);
    }else{
      for(const {node,anchor} of this.nodes)if(node.parentNode!==anchor.parentNode)anchor.after(node);
    }
    const state=this.options.getState();
    this.root.querySelector('.clone-mixed-video').hidden=!state.url;
    const name=this.root.querySelector('[data-mixed-replace]');name.textContent=state.name || '选择主源视频';name.title=state.name || '选择主源视频';
    this.root.querySelector('[data-mixed-count]').textContent=`视频 ${state.url?1:0} · 图片 ${state.imageCount}/9`;
  }
}
