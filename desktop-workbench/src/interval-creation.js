// 从零创作沿用普通视频提交队列；将已确认的分段时间线冻结为一份创作快照。
import {intervalOutputRanges} from './interval-plan.js';

export function intervalCreationDraft(draft,plan) {
  if(plan.source_id)throw new Error('原片编辑请使用分段回拼流程');
  if(!Number.isFinite(plan.duration)||plan.duration<=0||plan.duration>15)throw new Error('从零分段创作的总时长须在 0–15 秒内');
  if(!plan.parts?.length||plan.parts.some(part=>!['edit','global'].includes(part.kind)))throw new Error('创作方案没有可生成的区间');
  const {ranges,duration}=intervalOutputRanges(plan.parts);
  const lines=plan.parts.map((part,index)=>{
    const length=part.end-part.start;
    if(!Number.isFinite(length)||length<=0)throw new Error('创作区间时长无效');
    const text=part.compiled_instruction||part.instruction;
    if(typeof text!=='string'||!text.trim())throw new Error('请填写每段和空白时段的创作要求');
    const {start,end}=ranges[index];
    return `${start.toFixed(3)}–${end.toFixed(3)} 秒${part.kind==='edit'?`（${part.name} 段，${part.operation}，作用对象：${part.target}）`:'（全局创作）'}：${text}`;
  });
  if(Math.abs(duration-plan.duration)>1/24)throw new Error('创作区间与输出时长不一致');
  const brief=`生成 ${plan.duration.toFixed(3)} 秒视频，严格按以下时间线依次呈现各段要求，保持人物与场景连续；区间时间是同一个视频内的时间，不是分别生成的片段。时间重叠处共享同一画面并衔接前后剧情，兼容要求同时生效，冲突时以较后的区间要求为准。\n${lines.join('\n')}`;
  if(Array.from(brief).length>7000)throw new Error('分段创作提示词超过 7000 字符，请精简要求');
  const copy=structuredClone(draft);
  if(copy.mode==='references'&&!copy.references.length)copy.mode='keyframes';
  return {...copy,brief,duration:String(plan.duration),cached:null,intervalPlan:structuredClone(plan)};
}
