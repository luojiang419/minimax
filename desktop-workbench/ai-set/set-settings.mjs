const oneOf=(...valid)=>value=>valid.includes(value);
const boolean=value=>typeof value==='boolean';
const number=(min,max)=>value=>Number.isFinite(value)&&value>=min&&value<=max;
const identifier=(value,max=200)=>typeof value==='string'&&value.length<=max;
const fields={
  resolution:oneOf('1280x720','1920x1080','720x1280','1024x1024'),
  burnSubtitles:boolean,
  navigation:oneOf('orbit','walk','fly'),
  viewportFov:number(1,140),
  cameraInterpolation:oneOf('smooth','linear','hold'),
  pathsVisible:boolean,
  timelineCollapsed:boolean,
  inspectorCollapsed:boolean,
  monitorCollapsed:boolean,
  toolsCollapsed:boolean,
  assistantCollapsed:boolean,
  timelineHeight:number(140,3000),
  libraryWidth:number(160,600),
  inspectorWidth:number(240,800),
  assistantDock:oneOf('floating','right'),
  monitorCamera:value=>identifier(value,100),
  assistantChoice:value=>value&&typeof value==='object'&&!Array.isArray(value)&&Object.keys(value).length===2&&
    identifier(value.provider)&&!!value.provider&&identifier(value.model)&&!!value.model
};

export function validateSetSettings(settings){
  if(!settings||typeof settings!=='object'||Array.isArray(settings))throw new Error('片场设置无效');
  for(const [key,value] of Object.entries(settings)){
    if(!Object.hasOwn(fields,key)||!fields[key](value))throw new Error(`片场设置无效：${key}`);
  }
}

export function sameSetSetting(a,b){
  return a===b||!!a&&!!b&&typeof a==='object'&&typeof b==='object'&&a.provider===b.provider&&a.model===b.model;
}

export const SETTINGS_HELP='settings {changes:{resolution:"1280x720|1920x1080|720x1280|1024x1024",burnSubtitles:布尔值,navigation:"orbit|walk|fly",viewportFov:1～140,cameraInterpolation:"smooth|linear|hold",pathsVisible:布尔值,timelineCollapsed:布尔值,inspectorCollapsed:布尔值,monitorCollapsed:布尔值,toolsCollapsed:布尔值,assistantCollapsed:布尔值,timelineHeight:像素,libraryWidth:像素,inspectorWidth:像素,assistantDock:"floating|right",monitorCamera:机位ID或空字符串自动切镜,assistantChoice:{provider:已配置平台ID,model:已配置聊天模型ID}}} 修改片场工作台与出片设置，只提供要改变的字段。模型从read settings返回的assistantChoices中选择，应用后从下一轮切换。';
