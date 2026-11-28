import {bindCloneComparison, comparisonUpscaleScheme, renderComparisonPairs} from './clone-center/comparison.js';
import {comparisonDialog} from './video-comparison-dialog.js';
import {fileDataUrl} from './cloud-h3.js';
import {loadBatchDraft,storeBatchDraft} from './batch-draft-store.js';
import {transcodeCloudVideo} from './clone-center/cloud-video.js';

// 比较对象来自任务快照；不读取当前编辑器，避免切换素材后比较错原片。
export function bindVideoComparison({root,getApiBase,invoke,onError,resultUrl,upscaledWork}){
  root.insertAdjacentHTML('beforeend',comparisonDialog);
  const style=document.createElement('link');style.rel='stylesheet';style.href=new URL('./video-comparison.css',import.meta.url).href;document.head.append(style);
  const $=id=>root.querySelector('#'+id),owned=new Set();
  let current=null,sources=[],selected=0,revision=0,pair='';
  const url=(value,base)=>new URL(value,base+'/').href;
  const objectUrl=file=>{const value=URL.createObjectURL(file);owned.add(value);return value;};
  const player=bindCloneComparison({getApiBase,onError,exportComparison:async(job,value,comparisonView)=>{
    const work=value==='upscaled'?job.upscaled:job.original;
    const source=job.source;if(!source)throw new Error('请先选择对比原片');
    let blob;
    try {
      // 播放器的跨域预览可留下无 CORS 头的缓存，导出需要重新读取带 CORS 头的完整文件。
      const response=await fetch(source.url,{cache:'no-store'});
      if(!response.ok)throw new Error(`HTTP ${response.status}`);
      blob=await response.blob();
    } catch (error) {
      throw new Error('导出对比视频时无法读取原片，请检查原片所在服务，或重新选择本地原片。',{cause:error});
    }
    let file=new File([blob],'source.mp4',{type:'video/mp4'});
    const signature=new Uint8Array(await file.slice(4,8).arrayBuffer());
    if(String.fromCharCode(...signature)!=='ftyp'||file.size>50*1024*1024)file=await transcodeCloudVideo(file);
    const sourceDataUrl=await fileDataUrl(file),base=work.sourceBase||getApiBase();
    let resultVideo=work.output;
    const upscaled = value === 'upscaled';
    const upscaleScheme = upscaled ? job.upscaleScheme : undefined;
    if(window.MinimaxBrowser){
      const response=await fetch(`${base}/api/workbench/video/${encodeURIComponent(job.id)}/comparison`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({sourceDataUrl,resultVideo,comparisonView,upscaleOnly:job.upscaleOnly,upscaled,upscaleScheme})});
      if(!response.ok){const error=await response.json().catch(()=>({}));throw new Error(error.detail||'对比视频导出失败');}
      const download=URL.createObjectURL(await response.blob()),link=document.createElement('a');link.href=download;link.download=`视频-${job.id.slice(0,8)}-对比.mp4`;link.click();setTimeout(()=>URL.revokeObjectURL(download),60000);return;
    }
    if(work.localPath)resultVideo=work.localPath;
    else if(work.remoteNode){
      const archiveKey=work.archiveKey||`${base}|video|${job.id}`;
      const task={...work,archiveKey,sourceBase:base,externalUrl:url(resultVideo,base)};
      if(value==='upscaled'){
        task.archiveKey=`${archiveKey}|upscaled`;
        task.historyHidden=true;
      }
      const saved=await invoke('archive_node_work',{task});
      if(!saved.localPath)throw new Error('节点成片尚未保存到本机，请稍后重试');resultVideo=saved.localPath;
    }
    const result=await invoke('export_clone_comparison',{sourceDataUrl,taskId:job.id,resultVideo,comparisonView,upscaleOnly:job.upscaleOnly,upscaled,upscaleScheme});
    if(result?.saved)$('videoCompareTitle').textContent='对比视频已导出';
  }});
  function display(){
    const original={...current,output:current.result?.original_video||current.output||current.result?.video};
    const upscaled=upscaledWork(current);
    const originalUrl=resultUrl(original),upscaledUrl=upscaled?resultUrl(upscaled):null;
    const result={video:originalUrl,original_video:originalUrl,upscaled_video:upscaledUrl!==originalUrl?upscaledUrl:null};
    pair = renderComparisonPairs($('videoComparePair'), sources.length > 0, Boolean(result.upscaled_video), pair);
    const upscaleOnly = pair === 'generated-upscaled';
    const source = upscaleOnly ? {url:originalUrl} : sources[selected];
    const job = {id:current.id, title:current.filename||`视频 ${current.id.slice(0,8)}`, allow_empty_source:true,
      source_url:source?.url, source, result, original, upscaled, upscaleOnly,
      variant:pair.endsWith('-upscaled') ? 'upscaled' : 'original',
      upscaleScheme:comparisonUpscaleScheme(upscaled?.filename || upscaledUrl)};
    if ($('videoCompareDialog').open) player.update(job);
    else player.open(job);
    const picker=$('videoCompareSources');
    picker.replaceChildren(...sources.map((source,index)=>new Option(source.name,String(index),false,index===selected)));
    picker.closest('label').hidden=upscaleOnly||sources.length<2;
  }
  $('videoCompareDialog').addEventListener('close',()=>{if(!$('videoCompareDialog').open){for(const value of owned)URL.revokeObjectURL(value);owned.clear();}});
  $('videoComparePair').onchange=()=>{pair=$('videoComparePair').value;display();};
  $('videoCompareSources').onchange=()=>{selected=Number($('videoCompareSources').value);display();};
  $('videoComparePickSource').onclick=()=>$('videoCompareFile').click();
  $('videoCompareFile').onchange=()=>{const file=$('videoCompareFile').files[0];if(file){sources.push({name:file.name,url:objectUrl(file)});selected=sources.length-1;if(pair==='generated-upscaled')pair='source-upscaled';display();}$('videoCompareFile').value='';};
  return {close:()=>{revision++;player.close();for(const value of owned)URL.revokeObjectURL(value);owned.clear();},
    async open(job){
      if(job.status!=='done'||!(job.output||job.localPath||job.result?.video))return;
      const token=++revision;root.querySelectorAll('video').forEach(video=>video.pause());player.close();for(const value of owned)URL.revokeObjectURL(value);owned.clear();current=job;sources=[];selected=0;pair='';
      const base=job.sourceBase||getApiBase();
      if(!job.cloud&&!job.reference_videos&&!job.request){
        try{
          const response=await fetch(`${base}/api/${job.kind==='clone'?'clone/tasks':'jobs'}/${encodeURIComponent(job.id)}`);
          if(response.ok){
            const details=await response.json();
            job={...details,...job,reference_videos:details.reference_videos,request:details.request};
          }
        }catch{/* 本地任务详情不可用时仍可使用已有成片。 */}
        if(token!==revision)return;
        current=job;
      }
      const request=job.cloneRequest||job.request;
      if(request?.source_id||request?.depth_id){const smart=job.kind==='openjutsu'||job.request?.engine==='openjutsu';sources.push({name:request.source_name||'原参考视频',url:url(`/api/clone/${smart?'openjutsu/':''}tasks/${encodeURIComponent(job.id)}/source`,base)});}
      for(const path of job.reference_videos||[]){sources.push({name:path.split(/[\\/]/).pop(),url:url('/api/reference-input/'+path.replace(/^\/api\/reference-input\//,'').split('/').map(encodeURIComponent).join('/'),base)});}
      if(!sources.length){
        try{const files=await loadBatchDraft('video-comparison:'+base+':'+job.id);if(token!==revision)return;
          if(files?.length)sources=files.map(file=>({name:file.name,url:objectUrl(file)}));
        }catch(error){if(token===revision)onError('原片快照读取失败：'+error.message);}
      }
      if(token===revision)display();
    }};
}

export async function saveComparisonSources(base,id,references){
  const files=references.filter(item=>item.video&&item.file).map(item=>item.file);
  if(files.length)await storeBatchDraft('video-comparison:'+base+':'+id,files);
}
