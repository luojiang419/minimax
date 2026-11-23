import {workflowExample} from './workflow-examples.js';
// 教程按官方基础用法及作者流程整理；文字示例不是已生成结果。
const source=(label,url)=>({label,url});
const SOURCES={
  qwen:source('通义万相官方说明与案例','https://huggingface.co/Qwen/Qwen-Image-2.1'),
  krea:source('Krea2 官方模型与案例','https://huggingface.co/krea/Krea-2-Turbo'),
  moody:source('Moody Krea2 作者工作流说明','https://civarchive.com/models/2743636?modelVersionId=3309448'),
  zimage:source('Z图像官方说明与案例','https://huggingface.co/Tongyi-MAI/Z-Image-Turbo'),
  zib:source('双模型流程作者说明归档','https://sweettea.co/resources/moody-zib-zimage-base-zit-zimage-turbo-simple-workflow-v6-0-zib-zit-civitai-workflow-2345999-release-2876955'),
  moss:source('MOSS 官方用法与排版案例','https://github.com/OpenMOSS/MOSS-Image/blob/main/USERGUIDE.md'),
  mossAuthor:source('Moody MOSS 作者配套流程说明','https://www.seaart.ai/models/detail/53df26b2072e2292b5a2c9fc51a0eea1'),
  minimaxImage:source('MiniMax 官方图片模型与案例','https://huggingface.co/MiniMaxAI/MiniMax-H3-Image'),
  h3:source('MiniMax 官方视频能力与案例','https://huggingface.co/MiniMaxAI/MiniMax-H3'),
  turbo:source('LightX2V 作者加速流程与案例','https://huggingface.co/lightx2v/Minimax-h3-Turbo'),
  mystic:source('Mystic V5 作者版本说明','https://www.seaart.ai/models/detail/39842d5d9bd79cec915f61e75ac76a76'),
  director:source('导演编排节点作者文档','https://github.com/darksidewalker/ComfyUI-DaSiWa-Nodes/blob/main/docs/minimax_h3_director.md'),
  slop:source('Slop 效果 LoRA 作者说明存档','https://huggingface.co/Sentinel7/h3/commit/dd33d34bb3e67555662e2ebf717c2ed275f92c21'),
};
const CASES={
  'Qwen2.1':['qwen.webp','官方复杂文字与图表生成案例',SOURCES.qwen],
  Krea2:['krea.webp','Krea2 官方插画风格与构图案例',SOURCES.krea],
  ZImage:['zimage.webp','Z图像官方中英文字与海报案例',SOURCES.zimage],
  MOSS:['moss.webp','MOSS 官方多风格与文字画面案例',SOURCES.moss],
  MiniMaxImage:['minimax-image.webp','MiniMax 官方文字与复杂版面案例',SOURCES.minimaxImage],
  H3:['h3.webp','H3 官方文生视频案例截帧',SOURCES.h3],
};
const COMPARISONS={
  "krea-simple": {
    "summary": "固定提示词与初始种子，同一条生成链的阶段原始输出；最终作品按页面所选尺寸保存。",
    "seed": 2026111501,
    "steps": 8,
    "model": "Moody-Krea-Mix-v7_00002__clean_fp8.safetensors",
    "prompt": "An editorial documentary portrait of an adult woman in a fully buttoned ivory linen shirt and a blue jacket, seated in a bright tea house, natural skin texture, fine woven fabric, soft daylight, waist-up composition, calm expression, fully clothed, no text, no watermark.",
    "job_id": "7f69b1ad1cb74c23afe239bd776f2f11",
    "prompt_id": "b9270a81-216d-4b54-b9e8-08798bf8042d",
    "stages": [
      {
        "name": "初次生成",
        "file": "krea-v4-stage-1.webp",
        "width": 512,
        "height": 640,
        "sha256": "46b3b058821301fd2e4d8bdaf078f387d7ac6b9a7b0b123caebaa727567850eb",
        "original_sha256": "06d5e62b48674a6ca5bd0b7a539e174094b775d25c4855e43edb38bdfdf3cc0a"
      },
      {
        "name": "二次细化",
        "file": "krea-v4-stage-2.webp",
        "width": 576,
        "height": 720,
        "sha256": "e69b57b03e359270bca1570ad5d526e00a36e1a043e236aca403a85fe49bfbe8",
        "original_sha256": "bac21a7f0ee3761311f3263ef1de3273963af8576a255a4799d80ff14967d5bd"
      },
      {
        "name": "分块放大",
        "file": "krea-v4-stage-3.webp",
        "width": 720,
        "height": 896,
        "sha256": "8d02997bce2fbf51095bb64ca058f003651a4f169562c630c752df237b0d2eb5",
        "original_sha256": "53efc0bee4e5b4664ac76f758ccc9b90a75c7fb71be85c4ccd299f82b3bf479b"
      }
    ]
  },
  "krea-v5": {
    "summary": "固定提示词与初始种子，同一条生成链的阶段原始输出；最终作品按页面所选尺寸保存。",
    "seed": 2026111501,
    "steps": 8,
    "model": "Moody-Krea2-Mix-V9.1_int8_convrot.safetensors",
    "prompt": "An editorial documentary portrait of an adult woman in a fully buttoned ivory linen shirt and a blue jacket, seated in a bright tea house, natural skin texture, fine woven fabric, soft daylight, waist-up composition, calm expression, fully clothed, no text, no watermark.",
    "job_id": "606eaf2db3634928a2fcd872fe250cb1",
    "prompt_id": "6f8c9289-7958-4414-8f81-862ea7325c20",
    "stages": [
      {
        "name": "初次生成",
        "file": "krea-v5-stage-1.webp",
        "width": 512,
        "height": 640,
        "sha256": "6024b7e8601054c3ed19862c7a693d779198ed169e9f2ac35c255bd0902c2f18",
        "original_sha256": "2f1baac0118263d44679c5b73b5f1686962d97f79f727f622d2cf4d94befe98b"
      },
      {
        "name": "二次细化",
        "file": "krea-v5-stage-2.webp",
        "width": 768,
        "height": 960,
        "sha256": "516b288a0ff8c3ec98aa977a12331ae32d9308018a6f2d294f213944d37e80e3",
        "original_sha256": "67b89dda36e2cb3129be2ec1cb0cdee431a2c24b4fc44ae6aa1d9e9c7e6eb5fe"
      },
      {
        "name": "分块放大",
        "file": "krea-v5-stage-3.webp",
        "width": 1496,
        "height": 1872,
        "sha256": "d1c26aa5881ac82ca83f1e0e4bf38c8930e5ecbb313dfb9e366ae97e208273b7",
        "original_sha256": "ead96494f6ed6bd37fbe9adb5966d11fb892a682fa9564c663de85ac85dc0217"
      }
    ]
  }
};
const BASE={
  'Qwen2.1':{
    short:'按文字生成图片，或结合参考图编辑人物、场景和文字。',
    materials:'文生图无需素材；编辑时添加待修改的图片。',
    steps:['选择画幅和分辨率，先从较小尺寸试图。','写清主体、场景、风格；编辑时说明哪些内容改变、哪些保留。','点击生成，查看结果后只调整不满意的部分。'],
    example:'雨夜的街边小店，招牌准确写着“晚风咖啡”，霓虹灯倒映在湿润路面，电影感摄影。',
    result:'带指定中文招牌、雨夜灯光和路面倒影的街景。',
    note:'示例参考官方霓虹招牌案例改写；替换背景时可写“保留图1主体，将背景改为日落海滩”。',sources:[SOURCES.qwen],
  },
  Krea2:{
    short:'按文字生成图像；细化预设可进一步补充肤质、纹理并放大。',materials:'基础文生图不需要素材；支持参考图的预设会在页面提供上传入口。',
    steps:['选择基础出图或细节增强流程，先沿用它的默认步数。','描述主体、光线、镜头和材质，避免同时要求多种冲突风格。','生成后检查细节；增强流程包含额外细化和放大，通常耗时更长。'],
    example:'一只黑猫穿过安静的旧街，低机位，柔和散射光，蓝色单色调，细腻的半调印刷纹理。',
    result:'具有统一蓝色调和印刷纹理的黑猫街景。',note:'示例按 Krea2 官方黑猫街景用法缩写。作者多阶段预设与官方基础单次生成不同。',sources:[SOURCES.krea],
  },
  ZImage:{
    short:'根据文字快速生图；增强或双模型流程可进一步细化画面。',materials:'文生图无需素材；参考图重绘流程可添加一张原图。',
    steps:['按目的选择基础生图、细节增强、重绘或双模型流程。','写清主体、构图、光线和需要出现的文字。','先小尺寸预览，再保留同一提示词提高分辨率。'],
    example:'一张咖啡店海报，奶油色背景，中央是一杯拿铁，上方中文标题“早安咖啡”，简洁清晰的平面设计。',
    result:'主体和中文标题明确的咖啡海报。',note:'示例按官方写实与中英文字渲染能力编写；不代表所有第三方模型都有相同效果。',sources:[SOURCES.zimage],
  },
  MOSS:{
    short:'生成图片及文字设计，可用自然语言描述标题位置和画面排版。',materials:'通常无需参考图；准备要呈现的准确文字、主体和位置要求。',
    steps:['在提示词里明确画面内容与需要逐字呈现的文字。','需要排版时描述标题、插图和留白的位置；配套助手开启后可整理成排版输入。','先检查文字和布局，再调整尺寸或选用高清细化流程。'],
    example:'极简旅行海报，奶油色背景，下半部是蓝色山峰插画，顶部居中准确写着“去远方”，保持充足留白。',
    result:'标题位于上方、山峰插画位于下方的简洁海报。',note:'示例按官方旅行海报排版案例改写；作者预设的步数和多阶段细化不同于官方基础模型配置。',sources:[SOURCES.moss],
  },
  MiniMaxImage:{
    short:'原生文生图和多图编辑，适合按指令生成画面或融合参考素材。',materials:'文字生成无需素材；编辑时上传需要修改或组合的图片。',
    steps:['选择画幅和分辨率，页面自动匹配原生图片模型的步数。','用图1、图2等编号说明素材用途，并写清需要保留的主体。','先生成单张确认效果，再增加图片数量。'],
    example:'保留图1中杯子的形状与标志，将它放在浅色木桌上，背景改为清晨的咖啡馆，自然窗光，真实产品摄影。',
    result:'保留参考杯子特征，同时更换环境和光线的产品图。',note:'示例按官方参考图编辑用法编写；需要先添加一张杯子参考图。',sources:[SOURCES.minimaxImage],
  },
  H3:{
    short:'根据文字、首尾帧或参考素材生成带声音的视频。',materials:'文生视频无需素材；首尾帧使用起点/终点图片，多参考使用人物、场景等素材。',
    steps:['选择生成方式，上传相应素材，先用较短时长试片。','按时间顺序描述人物动作、镜头运动与声音，明确哪些特征保持一致。','确认画幅、时长和采样步数后生成，再根据结果调整。'],
    example:'镜头固定，一只小鸟站在树枝上，先转头观察，再轻轻扇动翅膀。清晨自然光，远处传来鸟鸣，无字幕。',
    result:'动作顺序清楚、配有环境声音的连续短镜头。',note:'示例按官方音视频联合生成用法编写；实际输出以模型结果为准。',sources:[SOURCES.h3],
  },
};
export function workflowGuide(workflow={},kind='图片'){
  const family=workflow.family||(kind==='视频'?'H3':'Qwen2.1');
  const base=BASE[family]||BASE[kind==='视频'?'H3':'Qwen2.1'];
  const guide={...base,sources:[...base.sources],steps:[...base.steps],title:workflow.name||'默认工作流'};
  const id=workflow.id||'',recipe=workflow.recipe||'';
  if(['krea','krea-v5'].includes(recipe)||['krea-simple','krea-v5'].includes(id)){
    guide.short='先生成，再细化肤质与纹理，最后匹配颜色并放大；适合补充画面细节。';
    guide.sources.push(SOURCES.moody);guide.materials='可只输入文字；有参考图时按页面提示添加，参考数量以上传区为准。';
  }
  if(recipe==='zit-i2i'||id==='zit-i2i'){
    guide.short='依据一张原图重绘，再进行细节细化与放大。';guide.materials='准备一张需要重绘的原图；不加图时按文字生成。';
    guide.example='保留图1的构图和主体轮廓，将画面改为清晨自然光，增强衣物与墙面纹理，不增加人物。';guide.result='构图接近原图、光线与纹理重新生成的图片。';
  }
  if(recipe==='zib-zit'||id==='zib-zit'){guide.short='基础版与加速版双模型配合，先生成构图，再细化与放大。';guide.sources.push(SOURCES.zib);}
  if(family==='MOSS'){guide.sources.push(SOURCES.mossAuthor);if(recipe==='moss-hd'||id==='moss-moody-hd'){guide.short='多阶段生成、高清细化和超分融合；适合更精细的成片，耗时更长。';guide.note+=' 最终尺寸跟随页面选择，不会自动变成4K。';}}
  if(workflow.route==='REF2VA'||id==='h3-ref-turbo4-flow'){
    guide.short='根据人物、场景、动作或声音等参考素材生成视频；四步版适合快速试片。';
    guide.materials='添加人物或场景图片；需要借用动作、构图或声音时再添加对应视频/音频。';
    guide.example='图1中的人物在图2的咖啡馆内，抬头看向窗外，再轻轻点头。保留人物外貌和服装，镜头缓慢推进，安静的环境声，无字幕。';
    guide.result='人物外貌和场景分别参考两张素材的连续短片。';guide.note='先用少量明确素材和简单动作预览；不要把多参考素材当成首尾帧。';guide.sources.push(SOURCES.turbo);
  }
  if(id.startsWith('mystic-')){
    guide.short=workflow.route==='REF2VA'?'成人写实人体细节增强，按人物和场景等参考素材生成视频。':'成人写实人体细节增强，支持文字、首帧或首尾帧生成。';
    guide.sources.push(SOURCES.mystic);
  }
  if(id==='slop-director'||workflow.director==='slop'){
    guide.short='胸部弹动和摆动效果增强，结合作者的导演编排链路；并非通用导演增强。';
    guide.sources.push(SOURCES.slop,SOURCES.director);
  }
  guide.short=workflow.description||guide.short;
  guide.settings=workflow.steps?`本预设默认 ${workflow.steps} 步；先沿用默认值，再按效果调整。`:'先沿用页面默认参数。';
  const media=CASES[family]||CASES[kind==='视频'?'H3':'Qwen2.1'];
  guide.caseImage={src:new URL(`./workflow-guide-assets/${media[0]}`,import.meta.url).href,caption:media[1],source:media[2]};
  guide.diagram=new URL(`./workflow-guide-assets/steps-${kind==='视频'?'video':'image'}.svg`,import.meta.url).href;
  guide.diagramMobile=new URL(`./workflow-guide-assets/steps-${kind==='视频'?'video':'image'}-mobile.svg`,import.meta.url).href;
  if(COMPARISONS[id])guide.comparison={...COMPARISONS[id],stages:COMPARISONS[id].stages.map(stage=>({...stage,src:new URL(`./workflow-guide-assets/${stage.file}`,import.meta.url).href}))};
  guide.demo=workflowExample(workflow,kind,guide);guide.steps=guide.demo.walkthrough;guide.example=guide.demo.prompt;guide.result=guide.demo.expected;guide.note=guide.demo.note;
  if(guide.demo.sourceOnly){
    guide.caseImage=null;guide.sources=guide.demo.sources;
    guide.materials='使用所选作者案例随附的原始输入素材；具体槽位以该案例工作流为准。';
    guide.settings='以所选作者案例内嵌的种子、步数、尺寸和模型组合为准。';
  }else guide.materials=guide.demo.materials.length?guide.demo.materials.map(item=>item.label).join('；'):'本例不需要参考素材，使用纯文字验证生成。';
  return guide;
}
