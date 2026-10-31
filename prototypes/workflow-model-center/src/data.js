// 来源与容量：2026-10-31“汇总黄果短剧模型资源”。安装状态均为演示。
export const resources=[];
function add(id,name,category,family,version,size,source='魔搭',state='未下载',extra={}){resources.push({id,name,category,family,version,size,source,state,percent:state==='已下载'?100:state==='下载中'?42:0,...extra})}
add('qwen','Qwen Image 2.1','图片主模型','Qwen2.1','工作台默认',null,'魔搭','已下载');
add('qwen-enc','Qwen2.1 文本编码器','文本编码器','Qwen2.1','工作台默认',null,'魔搭','已下载');
add('qwen-vae','Qwen2.1 VAE','VAE','Qwen2.1','64 通道',null,'魔搭','已下载');
add('h3-fl','MiniMax H3 FL2VA','视频主模型','H3','INT8 ConvRot',20.97,'魔搭','已下载',{route:'FL2VA'});
add('h3-ref','MiniMax H3 REF2VA','视频主模型','H3','INT8 ConvRot',20.97,'魔搭','已下载',{route:'REF2VA'});
add('h3-enc','Qwen3-VL 32B H3','文本编码器','H3','INT8 ConvRot',27.14,'魔搭','已下载');
add('h3-vae','H3 Video VAE','VAE','H3','FP16',5.21,'魔搭','已下载');
add('h3-audio','H3 Audio VAE','音频 VAE','H3','FP32',.605,'魔搭','已下载');
add('h3-turbo','H3 FL2V Turbo','LoRA','H3','8-step v1.0',1.956,'魔搭','已下载',{route:'FL2VA'});
[['bf16','BF16',24.48],['fp8','FP8',12.84],['int8','INT8',12.84],['int4','INT4',7.02],['nvfp4','NVFP4',7.74]].forEach(([id,v,s])=>add('krea9-'+id,'Moody Krea 2 Mix','图片主模型','Krea2','V9.1 · '+v,s,'原站','未下载',{note:'国内同版本来源未核实；原站代理需求待检测。INT4 / NVFP4 需验证加载器与硬件。'}));
add('krea7','Moody Krea Mix','图片主模型','Krea2','V7 · FP8',null,'国内镜像','未下载',{note:'旧版 V7，不等于 V9.1；容量待核实。'});
[['bf16','BF16',11.46],['fp8','FP8',5.73],['int8','INT8',5.73]].forEach(([id,v,s])=>add('pro-'+id,'Moody Pro Mix','图片主模型','ZImage','典藏版 · '+v,s,id==='fp8'?'原站':'国内镜像',id==='int8'?'下载中':'未下载',{note:id==='fp8'?'FP8 国内来源未核实；BF16 / INT8 有直连镜像。':'已核实 hf-mirror.net 文件直连；第三方镜像。'}));
add('real7','Moody Real Mix','图片主模型','ZImage','V7 Global · FP8',6.15,'国内镜像');
[['bf16','BF16',8.88],['fp8','FP8',5.24],['int8','INT8',4.86]].forEach(([id,v,s])=>add('krea-enc-'+id,'Qwen3-VL 4B Krea2','文本编码器','Krea2',v,s));
add('krea-vae','qwen_image_vae','VAE','Krea2','16 通道',.254);
add('z-enc','Qwen3 4B ZImage','文本编码器','ZImage','FP8 Mixed',5.63,'魔搭','已下载');
add('z-enc-bf16','Qwen3 4B ZImage','文本编码器','ZImage','BF16',8.04,'魔搭','未下载',{note:'仓库列有此版本；前一会话未逐文件直连验证。'});
add('z-vae','ae.safetensors','VAE','ZImage','标准',.335,'魔搭','已下载');
[['seed3fp8','3B FP8',3.39],['seed3fp16','3B FP16',6.78],['seed7fp8','7B FP8',8.24],['seed7fp16','7B FP16',16.5]].forEach(([id,v,s])=>add(id,'SeedVR2','超分模型','SeedVR2',v,s));
add('seed-vae','SeedVR2 ema_vae','VAE','SeedVR2','FP16',.501);
add('bounce','slop bounce H3','LoRA','H3','收藏对应版本',.2958,'国内镜像');
add('twerk','slop twerk H3','LoRA','H3','V0.2 · epoch 7',.2958,'国内镜像');
add('mystic-fl','Mystic H3','LoRA','H3','V5 · FL2VA',.28508,'国内镜像','未下载',{route:'FL2VA'});
add('mystic-ref','Mystic H3','LoRA','H3','V5 · REF2VA',.13193,'国内镜像','未下载',{route:'REF2VA'});
add('special','H3 专项动作 LoRA','LoRA','H3','v1.1_H3',.14792,'国内镜像');
[['wild','Moody Wild Mix','图片主模型','ZImage'],['gufeng','Moody Gufeng Mix','图片主模型','Krea2'],['redcraft','RedCraft / 红潮造相','图片主模型','待核实'],['dori','Moody Gal Dori','LoRA','ZImage'],['detail','DetailDeamonZ','LoRA','ZImage'],['dpo','ZImage DPO','LoRA','ZImage'],['lsp','LSP','LoRA','待核实'],['zitmystic','ZIT Mystic','LoRA','ZImage'],['realism','Realism Enhancer Krea2','LoRA','Krea2'],['outfit','Ancient Chinese Outfit Pro','LoRA','待核实'],['krea-style','Krea2 Style Reference','LoRA','Krea2'],['seed-node','ComfyUI-SeedVR2_VideoUpscaler','节点依赖','SeedVR2'],['bbox-node','BBox / 局部修复依赖','节点依赖','Krea2'],['fps-node','视频补帧依赖','节点依赖','后处理']].forEach(([id,n,c,f])=>add(id,n,c,f,'版本待核实',null,'待核实','待核实',{note:'分析中提到的候选；版本、依赖及来源未完成核验，暂不提供一键下载。'}));
[['workflow-krea','Moody Krea2 Simple Workflow','Krea2','V4.0',.00008476],['workflow-fps','Moody Video Upscale + FPS Boost','后处理','V1.0 ZIP',.00000425],['workflow-mystic-fl','Mystic FL2VA Workflow','H3','V5 配套',.00003916],['workflow-mystic-ref','Mystic REF2VA Workflow','H3','V5 配套',.00003295]].forEach(([id,n,f,v,s])=>add(id,n,'工作流文件',f,v,s,'原站','未下载',{note:'原始工作流文件；体积不含模型、节点及运行时。下载文件不等于完成工作台适配。来源可查，原站路由仍需检测。'}));
[['skill-krea','Moody Krea2 Prompt Writing Skill','Krea2'],['skill-h3','Moody MiniMax H3 Prompt Writing Skill','H3'],['wildcards','Swarm Wildcards','提示词'],['gguf-moody','Moody V10 DPO GGUF','ZImage'],['gguf-zimage','Z-Image Turbo Finetune GGUFs','ZImage']].forEach(([id,n,f])=>add(id,n,id.startsWith('gguf')?'量化模型':'提示词资源',f,'候选版本待核实',null,'待核实','待核实',{note:'前一会话中的补充资源，不作为生成必装项。版本、文件和来源需核实后开放下载。'}));
export const familyConfig={
  'Qwen2.1':{main:'qwen',encoder:'qwen-enc',vae:'qwen-vae',steps:20,cfg:4},
  'Krea2':{main:'krea9-fp8',encoder:'krea-enc-int8',vae:'krea-vae',steps:8,cfg:1},
  'ZImage':{main:'pro-int8',encoder:'z-enc',vae:'z-vae',steps:9,cfg:1},
  'H3':{main:'h3-fl',encoder:'h3-enc',vae:'h3-vae',audio:'h3-audio',steps:8,cfg:1},
  'SeedVR2':{main:'seed3fp8',vae:'seed-vae',steps:1,cfg:1}
};
const preset=(id,name,type,family,description,overrides={})=>({id,name,type,family,description,builtin:true,loras:[],...familyConfig[family],...overrides});
export const presets=[
  preset('qwen-default','Qwen2.1 · 默认图片','图片','Qwen2.1','工作台现有文生图与图片编辑。'),
  preset('h3-default','H3 · 默认视频','视频','H3','首尾帧与参考素材生成，沿用现有默认组件。',{loras:[{id:'h3-turbo',strength:1,enabled:true}],route:'FL2VA'}),
  preset('krea-simple','Moody Krea2 Simple V4','图片','Krea2','双阶段采样、分块放大与局部修复。',{review:true,dependencies:['bbox-node']}),
  preset('krea-basic','Krea2 · 基础文生图','图片','Krea2','基础组合模板；可更换同架构底模与精度。'),
  preset('pro-simple','Moody Pro · ZIT Simple','图片','ZImage','自然写实方向，ZImage Turbo 组合模板。',{review:true}),
  preset('real-simple','Moody Real · V7 Global','图片','ZImage','泛用写实方向，独立于 Pro 典藏版。',{main:'real7',review:true}),
  preset('mystic-fl-flow','Mystic V5 · FL2VA','视频','H3','FL2VA 专属 LoRA 与工作流。',{loras:[{id:'mystic-fl',strength:.7,enabled:true}],route:'FL2VA',steps:20,review:true}),
  preset('mystic-ref-flow','Mystic V5 · REF2VA','视频','H3','参考驱动路线，使用独立 REF2VA LoRA。',{main:'h3-ref',loras:[{id:'mystic-ref',strength:.7,enabled:true}],route:'REF2VA',steps:20,review:true}),
  preset('seed-upscale','SeedVR2 · 超分','后处理','SeedVR2','独立后处理组合，不占用默认生成入口。',{review:true,dependencies:['seed-node']}),
  preset('moody-fps','Moody Video Upscale + FPS Boost V1','后处理','SeedVR2','视频放大、补帧与速度调整。',{review:true,dependencies:['fps-node','seed-node']}),
  preset('zit-i2i','Moody ZIT · 图生图 V1','图片','ZImage','扩展预设，需核对原工作流及输入接口。',{review:true}),
  preset('zib-zit','Moody ZIB + ZIT','图片','ZImage','Base + Turbo 双阶段；节点映射待核实。',{review:true,dependencies:['bbox-node']})
];
export const componentFields=[['main','主模型',['图片主模型','视频主模型','超分模型']],['encoder','文本编码器',['文本编码器']],['vae','VAE',['VAE']],['audio','音频 VAE',['音频 VAE']]];
export function referenced(w){return [...new Set([...componentFields.map(([k])=>w[k]).filter(Boolean),...w.loras.filter(l=>l.enabled).map(l=>l.id),...(w.dependencies||[])])];}
export function sizeText(size){return size==null?'待核实':size>=1?`${size.toFixed(2)} GB`:size<.001?`${(size*1e6).toFixed(2)} KB`:`${(size*1000).toFixed(1)} MB`;}
