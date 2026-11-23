// 可回填案例只引用随应用发布的素材，不触发生成或模型下载。
const asset=(file,name,label,role='reference')=>({src:new URL(`./workflow-guide-assets/${file}`,import.meta.url).href,name,label,role});
const person=()=>asset('krea-v4-stage-1.webp','示例人物.webp','图1 · 人物外貌与服装');
const city=()=>asset('example-city.webp','示例城市夜景.webp','图2 · 城市场景与光线');
const mysticSource={label:'Mystic V5 作者案例与原始工作流',url:'https://civitai.com/models/2856467?modelVersionId=3416478'};
const mysticArchive={label:'Mystic V5 作者资料存档（备用）',url:'https://civarchive.com/models/2856467?modelVersionId=3416478'};
const authorExamples={
  'mystic-fl-flow':{title:'Mystic V5 · 首尾帧作者案例',author:'alcaitiff',version:'V5 · FL2VA',workflowFile:'WorkFlow.json',sources:[mysticSource,
    {label:'Mystic V5 作者版本说明',url:'https://www.seaart.ai/models/detail/39842d5d9bd79cec915f61e75ac76a76'},mysticArchive]},
  'mystic-ref-flow':{title:'Mystic V5 · 多参考作者案例',author:'alcaitiff',version:'V5 · REF2VA',workflowFile:'REF2VA-Workflow.json',sources:[mysticSource,
    {label:'Mystic V5 作者版本说明',url:'https://www.seaart.ai/models/detail/39842d5d9bd79cec915f61e75ac76a76'},mysticArchive]},
  'slop-director':{title:'Slop Bounce · 作者文生视频案例',author:'bhopping',version:'3250381 · epoch 5',sources:[
    {label:'Slop Bounce 作者案例与原始工作流',url:'https://civitai.com/models/2876282?modelVersionId=3250381'},
    {label:'Slop 作者说明与案例来源存档',url:'https://huggingface.co/Sentinel7/h3/commit/dd33d34bb3e67555662e2ebf717c2ed275f92c21'},
    {label:'Slop 作者资料存档（备用）',url:'https://civarchive.com/models/2876282?modelVersionId=3250381'}]},
};
const portraitPrompt='一位穿着白色衬衫和蓝色外套的成年人物坐在明亮的茶室，自然肤质，细腻的织物纹理，柔和窗光，半身构图，衣着完整，无文字。';
const referencePrompt='subject_definitions:\n<Subject 1> 是 <Picture 1> 中穿白衬衫和蓝色外套的成年人物，保留外貌和服装。\n<Subject 2> 是 <Picture 2> 的城市夜景，用作背景环境。\n\nsummary:\n[reference generation] 人物站在城市夜景前，轻轻转头后点头。\n\nretention_analysis:\n<Subject 1>: fully_preserved，保留人物外貌与服装。\n<Subject 2>: partially_preserved，参考城市建筑、色调和灯光。\n\ndetailed_description:\n[Shot 1] 镜头缓慢推进，人物先看向侧面，再轻轻点头，动作自然，保持一个连续镜头，无字幕。\n\noverall_soundscape:\n安静的城市环境声，无对白。\n\nnon_diegetic_music:\n无背景音乐。';

export function workflowExample(workflow={},kind='图片',guide={}){
  const family=workflow.family||(kind==='视频'?'H3':'Qwen2.1'),id=workflow.id||'',recipe=workflow.recipe||'';
  const original=authorExamples[id]||(workflow.director==='slop'?authorExamples['slop-director']:null);
  if(kind==='视频'&&original)return {...original,sourceOnly:true,prompt:'',materials:[],
    note:'当前提供作者原版案例入口；完整的作者输入素材尚未随应用提供，暂不支持一键回填。',
    walkthrough:[`打开“${original.sources[0].label}”，核对作者 ${original.author} 和版本 ${original.version}。`,
      original.workflowFile?`使用该案例对应的 ${original.workflowFile}，并准备作者提供的原始输入素材。`:'使用作者示例视频中附带的完整工作流与参数。',
      '按同一案例的提示词、素材、种子和采样参数验证；参数有改动时以实际输出为准。']};
  let demo={title:'人物画面生成',prompt:portraitPrompt,materials:[],size:'512x640',steps:workflow.steps||20,seed:2026111501,
    expected:'一张衣着完整、光线柔和的人物图片，观察构图和布料纹理。',note:'示例素材和练习提示词随应用提供，最终输出以实际生成结果为准。'};
  if(kind==='视频'){
    const reference=workflow.route==='REF2VA'||id==='mystic-ref-flow'||id==='h3-ref-turbo4-flow';
    const action='图1中的成年人物先缓慢看向侧面，再轻轻点头，保持外貌与服装，自然光，固定镜头。';
    const still=person();still.role='first_frame';still.label='首帧 · 示例人物';
    demo={...demo,title:reference?'人物与城市夜景短片':'人物首帧小幅动作',mode:reference?'references':'keyframes',duration:3,steps:workflow.steps,
      materials:reference?[person(),city()]:[still],
      prompt:reference?referencePrompt:`integrated_multimodal_description:\nFor the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n[Shot 1] ${action}保持一个连续镜头，无字幕。\n\noverall_soundscape:\n安静的环境声，无对白。\n\nnon_diegetic_music:\n无背景音乐。`,
      expected:reference?'人物外貌参考图1、夜景环境参考图2的短镜头。':'一个动作简单、便于检查人物和镜头连续性的短片。',
      note:reference?'两张图片各司其职：图1提供人物，图2提供环境；不要把它们放到首尾帧槽位。':'先用3秒小幅动作试片，再增加动作复杂度或时长。'};
  }else if(family==='Qwen2.1'||family==='MiniMaxImage'){
    demo={...demo,title:'人物换到城市夜景',materials:[person(),city()],prompt:'保留图1中成年人物的脸部、发型、白衬衫和蓝色外套，将人物放到图2的城市夜景前。光线自然协调，保持半身构图，不添加其他人物，不添加文字。',
      expected:'身份与服装来自图1、背景与色调参考图2的人物合成图。',note:'示例先用两张图验证参考图编辑；人物一致性和背景融合程度以实际生成结果为准。'};
  }else if(family==='MOSS'){
    demo={...demo,title:'中文旅行海报排版',materials:[],size:'1024x1024',prompt:'极简旅行海报，奶油色背景，下半部是蓝色山峰插画。顶部居中准确写着“去远方”，副标题是“周末出发”。文字清晰，留白充足，画面简洁，不出现其他文字。',
      expected:'主标题和副标题位置清楚、配有蓝色山峰插画的海报。',note:'此例不使用参考图。配套助手开启时可整理排版输入；最终尺寸跟随页面选择，不会自动变成4K。'};
  }else if(family==='ZImage'){
    demo={...demo,title:'参考肖像重新细化',materials:[person()],prompt:'参考图1的半身构图、人物姿态、白衬衫和蓝色外套，重新生成一张自然光写实肖像。细化织物纹理和发丝，背景为柔和的茶室环境，无文字。',
      expected:'根据同一张参考肖像重新生成、带有布料和发丝细节的画面。',note:'这是参考图重绘，不是精确局部修图；人物特征和布局可能重新生成。'};
  }else if(family==='Krea2'){
    if(guide.comparison){demo={...demo,title:'复现同图阶段对比',prompt:guide.comparison.prompt,seed:guide.comparison.seed,steps:guide.comparison.steps,
      expected:'布料纹理、肤质和各阶段画面的变化。',note:'提示词、初始种子和请求尺寸与本机实测案例一致；模型或高级设置变化仍会影响结果。'};}
    else if(['krea','krea-v5'].includes(recipe)){demo={...demo,title:'参考肖像风格生图',materials:[person()],prompt:'参考图1的自然光、色彩与摄影风格，生成一位穿白色衬衫和蓝色外套的成年人物肖像，茶室背景，柔和窗光，细腻织物纹理，衣着完整，无文字。',
      expected:'参考原图摄影风格的全新肖像，经过细化和放大。',note:'这里的参考图用于风格与画面条件，不保证精确复制身份。'};}
  }
  if(kind==='图片'&&(workflow.max_references===0||family==='ZImage'&&!recipe&&!workflow.max_references)&&demo.materials.length){
    demo={...demo,title:'自然光肖像生成',materials:[],prompt:portraitPrompt,expected:'一张自然光、白衬衫和蓝色外套的人物图片。',note:'此工作流不接收参考图，本例使用纯文字验证基础生成。'};
  }
  if(kind==='图片'&&workflow.max_references>0&&demo.materials.length>workflow.max_references){
    demo.materials=demo.materials.slice(0,workflow.max_references);demo.prompt='保留图1人物的外貌和服装，将背景改为柔和的城市夜景，自然光影融合，半身构图，无文字。';
  }
  if(family==='MiniMaxImage'){demo.steps=6;demo.note+=' 此模型固定6步，低于4MP的请求先采样再缩小，小尺寸不一定减少采样耗时。';}
  if(recipe==='zib-zit')demo.note+=' 基础模型与加速模型依次参与生成，留意人物比例、构图和布料细节。';
  if(recipe==='zit-i2i')demo.note+=' 此例会根据参考图重绘，再进行细化与放大。';
  const count=demo.materials.length;
  demo.walkthrough=[`点击“使用示例素材”，载入“${demo.title}”的提示词${count?`和 ${count} 张示例图片`:'，此例不需要参考图片'}。`,
    kind==='视频'?`确认${demo.mode==='references'?'多参考素材':count?'首尾帧':'首尾帧（不上传图片即可文生视频）'}模式、3秒时长及素材位置；先沿用页面默认步数。`:`${count?'核对参考图编号':'确认参考区为空'}，检查画幅、采样步数和种子；先生成1张验证。`,
    `点击“${kind==='视频'?'开始生成':'生成图片'}”，观察${demo.expected.replace(/[。！]$/,'')}；需要时使用“撤销示例回填”恢复原输入。`];
  return demo;
}

export async function loadExampleMaterials(example,{signal}={}){
  if(example.sourceOnly)throw Error('作者案例尚未提供完整输入素材，请查看作者原版案例。');
  return Promise.all(example.materials.map(async material=>{
    const response=await fetch(material.src,{signal});if(!response.ok)throw Error('示例素材读取失败，请刷新后重试');
    const blob=await response.blob(),type=/^image\/(png|jpeg|webp)/.test(blob.type)?blob.type:material.src.endsWith('.webp')?'image/webp':'';
    if(!type||blob.size>24*1024*1024)throw Error('示例图片格式或大小不符合要求');
    try{const image=await createImageBitmap(blob);image.close();}catch{throw Error('示例图片无法读取，请刷新或修复应用资源后重试');}
    if(signal?.aborted)throw new DOMException('已取消示例载入','AbortError');
    return {...material,file:new File([blob],material.name,{type,lastModified:1})};
  }));
}
