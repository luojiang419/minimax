"""长视频限位、实际裁切与既有 H3 子任务编排；父任务不占用 GPU 执行器。"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote

from .config import ROOT_DIR, WEB_OUTPUT_DIR
from .clone_depth_runtime import find_tool
from .video_names import reserve_video_name

FPS=24
LIMIT_FRAMES=15*FPS
EXECUTION_SCHEMA='studio.interval-execution/v2'
FLAGS=getattr(subprocess,'CREATE_NO_WINDOW',0) if os.name=='nt' else 0


def execution_plan(segments, duration):
    if isinstance(duration,bool) or not isinstance(duration,(int,float)) or not math.isfinite(duration) or not 0<duration<=7200:
        raise ValueError('源视频时长无效，最长支持 2 小时')
    total=math.floor(duration*FPS+1e-6)
    windows=[{'index':index,'start_frame':start,'end_frame':min(total,start+LIMIT_FRAMES),
              'start':start/FPS,'end':min(total,start+LIMIT_FRAMES)/FPS}
             for index,start in enumerate(range(0,total,LIMIT_FRAMES))]
    if not isinstance(segments,list) or not segments:
        raise ValueError('请添加至少一个编辑区间')
    seen=set();edits=[]
    for segment in segments:
        if not isinstance(segment,dict) or not isinstance(segment.get('id'),str) or segment['id'] in seen:
            raise ValueError('区间编号无效或重复')
        seen.add(segment['id'])
        if segment.get('edit_enabled') is False or not str(segment.get('instruction') or '').strip():
            continue
        start,end=segment.get('start'),segment.get('end')
        if any(isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) for value in (start,end)):
            raise ValueError('区间起止时间必须为有效数字')
        first,last=math.floor(start*FPS+.5),min(total,math.floor(end*FPS+.5))
        if start<0 or end>duration+1e-6 or first<0 or last<=first:
            raise ValueError('区间超出源片范围')
        for window in windows:
            a,b=max(first,window['start_frame']),min(last,window['end_frame'])
            if b<=a:
                continue
            edits.append({'segment_id':segment['id'],'segment_name':str(segment.get('name','')),
                         'window_index':window['index'],'start_frame':a,'end_frame':b,'start':a/FPS,'end':b/FPS,
                         'source_start':max(start,window['start']),'source_end':min(end,window['end']),
                         'alignment_start_ms':(a/FPS-max(start,window['start']))*1000,'alignment_end_ms':(b/FPS-min(end,window['end']))*1000,
                         'local_start':(a-window['start_frame'])/FPS,'local_end':(b-window['start_frame'])/FPS,
                         'trim_start_frame':a-window['start_frame'],'trim_frames':b-a})
    if not edits:
        raise ValueError('请填写需要修改区间的本段要求；其余区间保留原片')
    edits.sort(key=lambda row:row['start_frame'])
    if any(b['start_frame']<a['end_frame'] for a,b in zip(edits,edits[1:])):
        raise ValueError('编辑区间不能重叠')
    jobs=[]
    for window in windows:
        spans=[edit for edit in edits if edit['window_index']==window['index']]
        if not spans:
            continue
        start,end=spans[0]['start_frame'],spans[-1]['end_frame'];actual=end-start;frames=max(2*FPS,actual)
        jobs.append({**window,'start_frame':start,'end_frame':end,'start':start/FPS,'end':end/FPS,
                     'window_index':window['index'],'segment_name':' / '.join(edit['segment_name'] for edit in spans),
                     'clip_start_frame':start,'clip_end_frame':end,'clip_start':start/FPS,'clip_end':end/FPS,
                     'generation_frames':frames,'generation_duration':frames/FPS,'pad_frames':frames-actual,
                     'edits':[{**edit,'local_start':(edit['start_frame']-start)/FPS,'local_end':(edit['end_frame']-start)/FPS,
                               'trim_start_frame':edit['start_frame']-start} for edit in spans]})
    return {'schema':EXECUTION_SCHEMA,'fps':FPS,'total_frames':total,'duration':total/FPS,'limit_seconds':15,'windows':windows,'jobs':jobs}


class IntervalBatchService:
    def __init__(self,manager,*,output_dir=None,allow_generation=True):
        self.manager=manager
        self.output=Path(output_dir or WEB_OUTPUT_DIR)
        self.output.mkdir(parents=True,exist_ok=True)
        self.allow_generation=allow_generation
        self.executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='interval-batch')
        self.running=set()

    def submit(self,payload):
        if payload.get('execution_schema',EXECUTION_SCHEMA)!=EXECUTION_SCHEMA:
            raise ValueError('分段执行协议不兼容，请更新工作台与算力节点')
        source=self.manager.asset(payload.get('source_id'),'video')
        request=copy.deepcopy(payload)
        plan=execution_plan(request.get('segments'),source['duration'])
        request['output']=request.get('output','full')
        if request['output'] not in ('full','selected'):
            raise ValueError('输出范围无效')
        if type(request.get('prepare_only',False)) is not bool:
            raise ValueError('切片准备参数无效')
        if not self.allow_generation and not request.get('prepare_only'):
            raise ValueError('此隔离服务只验证裁切，不执行 H3 生成')
        images=request.get('image_assets',[])
        if not isinstance(images,list) or len(images)>9 or any(not isinstance(item,dict) or not isinstance(item.get('key'),str) for item in images):
            raise ValueError('参考图片清单无效，最多 9 张')
        if len({item['key'] for item in images})!=len(images):
            raise ValueError('参考图片编号不能重复')
        for image in images:
            self.manager.asset(image.get('asset_id'),'image')
        if not isinstance(request.get('settings'),dict):
            raise ValueError('缺少生成参数')
        # 在裁切或提交任何子任务前验证整批要求与素材映射。
        for job in plan['jobs']:
            self.child_request(request,request['segments'],job,'0'*32)
        token=request.get('request_id')
        if not isinstance(token,str) or not 8<=len(token)<=160:
            raise ValueError('缺少有效批次请求编号')
        batch_id=hashlib.sha256(token.encode()).hexdigest()[:32]
        fingerprint=hashlib.sha256(json.dumps(request,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
        with self.manager.lock:
            existing=self.manager.tasks.get(batch_id)
            if existing:
                if existing.get('fingerprint')!=fingerprint:
                    raise ValueError('请求编号已用于另一份区间快照，请勿重复复用')
                return self.manager.get(batch_id)
            self.manager.folder(batch_id).mkdir(parents=True,exist_ok=True)
            now=time.time()
            row={'id':batch_id,'kind':'interval-batch','status':'queued','phase':'cropping','percent':0,
                 'created_at':now,'updated_at':now,'message':'等待裁切区间','request':request,
                 'fingerprint':fingerprint,'plan':plan,'children':[]}
            self.manager.store.save(row);self.manager.tasks[batch_id]=row
            self.running.add(batch_id)
        self.executor.submit(self.run,batch_id)
        return self.manager.get(batch_id)

    def retry(self,batch_id):
        with self.manager.lock:
            row=self.manager.get(batch_id)
            if row.get('kind')!='interval-batch' or row['status'] not in ('error','canceled') or batch_id in self.running:
                raise ValueError('仅已停止的失败或取消批次可重试')
            row.update(status='queued',phase='cropping',message='等待重试未完成片段',percent=0,updated_at=time.time())
            row.pop('error',None)
            self.manager.store.save(row);self.manager.tasks[batch_id]=row
            self.running.add(batch_id)
        self.executor.submit(self.run,batch_id)
        return self.manager.get(batch_id)

    @staticmethod
    def child_request(request,segment,job,clip_id):
        # 已持久化的 v1 批次仍按原单区间切片和局部起点重试，不重新分组。
        segments=[segment] if isinstance(segment,dict) else segment
        spans=job.get('edits',[job])
        by_id={row['id']:row for row in segments}
        rows=[by_id[span['segment_id']] for span in spans]
        for row in rows:
            text=row.get('compiled_instruction') or row.get('instruction','')
            if not isinstance(text,str) or not text.strip() or '[已移除素材：' in text:
                raise ValueError('每个编辑区间都需要有效的生成要求')
            refs=row.get('refs',[])
            if not isinstance(refs,list) or any(not isinstance(key,str) for key in refs):
                raise ValueError('区间素材绑定无效')
            if not isinstance(row.get('target',''),str) or not isinstance(row.get('preserve',[]),list) or any(not isinstance(value,str) for value in row.get('preserve',[])):
                raise ValueError('区间对象或保留要求无效')
        refs=set(key for row in rows for key in row.get('refs',[]))
        images=request.get('image_assets',[])
        selected=[item for item in images if item['key'] in refs]
        if len({item['key'] for item in selected})!=len(refs):
            raise ValueError('区间引用的图片不存在')
        mapping={index+1:selected.index(image)+1 for index,image in enumerate(images) if image in selected}
        instructions=[];timed_edits=[]
        for span,row in zip(spans,rows):
            allowed=set(row.get('refs',[]))
            def remap(text):
                def replace(match):
                    kind,number=match[1].capitalize(),int(match[2])
                    if kind=='Video' and number==1:
                        return '<Video 1>'
                    if kind!='Picture' or number not in mapping or images[number-1]['key'] not in allowed:
                        raise ValueError('分段生成仅支持一个主源视频和本段绑定的图片，请检查 @ 引用')
                    return f'<Picture {mapping[number]}>'
                return re.sub(r'<(Picture|Video|Audio)\s+(\d+)>',replace,text,flags=re.I)
            start=span['trim_start_frame']/FPS;end=start+span['trim_frames']/FPS
            bound='、'.join(f'<Picture {index+1}>' for index,image in enumerate(selected) if image['key'] in allowed) or '无'
            timed_edits.append({'start_frame':span['trim_start_frame'],'end_frame':span['trim_start_frame']+span['trim_frames'],
                                'target':remap(row.get('target','')),'instruction':remap(row.get('compiled_instruction') or row['instruction']),
                                'preserve':[remap(value) for value in row.get('preserve',[])],
                                'pictures':[f'<Picture {index+1}>' for index,image in enumerate(selected) if image['key'] in allowed]})
            instructions.append(f'区间 {len(instructions)+1}：本次视频 {start:.6f}–{end:.6f} 秒，按 [起点,终点) 执行。\n'
                                f'作用对象：{remap(row.get("target",""))}。本区间绑定图片：{bound}。\n'
                                f'本区间要求：{remap(row.get("compiled_instruction") or row["instruction"])}\n'
                                f'希望保留：{remap("、".join(row.get("preserve",[])))}。')
        prompt=(f'编辑 <Video 1>。本次是一个生成请求，包含 {len(spans)} 个独立编辑区间。\n'
                f'参考视频来自原片 {job["clip_start"]:.6f}–{job["clip_end"]:.6f} 秒；'
                f'本次输入时间从 0 秒开始，总长 {job["generation_duration"]:.6f} 秒。\n'
                '以下时间均相对此次输入视频，不是原片绝对时间。严格按区间切换要求和绑定图片，禁止把一个区间的要求或图片应用到其他区间。'
                '未列出的时段保持参考视频原样；保持原片镜头、动作、位置及连续性，不增加转场。\n'
                +'\n'.join(instructions))
        if len(prompt)>7000:
            raise ValueError('同一生成窗口的要求合计超过 7000 字符，请缩短该窗口的区间描述；未截断要求')
        settings=request['settings']
        payload={'input_mode':'materials','reference_mode':'prompt_video','source_id':clip_id,
                'start':0,'end':job['generation_duration'],'reference_images':[item['asset_id'] for item in selected],
                'user_prompt':prompt,'prompt':prompt,'prepare_prompt':True,'manual_prompt':True,'auto_prompt':False,
                **({'interval_edit_plan':{'schema':'studio.interval-window/v1','fps':FPS,'generation_frames':job['generation_frames'],'edits':timed_edits}} if 'edits' in job else {}),
                'source_name':f'{job.get("segment_name","")} · {job["start"]:.2f}–{job["end"]:.2f}s',
                **{key:settings[key] for key in ('resolution','steps','seed','upscale') if key in settings}}
        if 'interval_edit_plan' in payload:
            from .clone_materials import compile_interval_window_prompt
            manifest=[{'kind':'Video','tag':'<Video 1>'}]+[{'kind':'Picture','tag':f'<Picture {index+1}>','number':index+1} for index in range(len(selected))]
            # 整批先编译检查长度和时间契约，避免前几个窗口已入队才发现后续窗口不可用。
            compile_interval_window_prompt(payload,manifest)
        return payload

    def command(self,batch_id,args):
        if self.manager.get(batch_id)['status']=='canceled':
            raise InterruptedError('批次已取消')
        tool=find_tool(ROOT_DIR,'ffmpeg') or 'ffmpeg'
        result=subprocess.run([tool,'-nostdin','-v','error','-y',*map(str,args)],capture_output=True,
                              text=True,encoding='utf-8',errors='replace',timeout=1800,creationflags=FLAGS)
        if result.returncode:
            raise RuntimeError(result.stderr.strip()[-1000:] or '视频裁切/拼接失败')
        if self.manager.get(batch_id)['status']=='canceled':
            raise InterruptedError('批次已取消')

    def cut(self,batch_id,index,job,source):
        clip_id=hashlib.sha256(f'{batch_id}:clip:{index}'.encode()).hexdigest()[:32]
        folder=self.manager.folder(clip_id);folder.mkdir(exist_ok=True)
        path=folder/'source.mp4';temporary=folder/'clip.partial.mp4'
        metadata=folder/'asset.json'
        cached=False
        if path.is_file() and metadata.is_file():
            try:
                saved=json.loads(metadata.read_text(encoding='utf-8'))
                cached=saved.get('id')==clip_id and saved.get('duration')==job['generation_duration'] and path.stat().st_size>0
            except (OSError,ValueError):
                pass
        if not cached:
            original=self.manager.folder(source['id'])/source['file']
            actual=job['clip_end_frame']-job['clip_start_frame']
            filters=f'fps={FPS},trim=end_frame={actual},setpts=PTS-STARTPTS,scale=ceil(iw/2)*2:ceil(ih/2)*2,tpad=stop_mode=clone:stop_duration=2'
            self.command(batch_id,['-ss',job['clip_start'],'-i',original,'-vf',filters,
                                  '-frames:v',job['generation_frames'],'-an','-c:v','libx264','-pix_fmt','yuv420p','-preset','fast','-crf','18',temporary])
            from .clone_center import probe
            info=probe(temporary)
            if info['duration']>15.000001 or abs(info['duration']-job['generation_duration'])>1/FPS+.001:
                raise RuntimeError('裁切长度校验失败，未提交 H3')
            temporary.replace(path)
            data={'id':clip_id,'kind':'video','name':f'区间-{job["start"]:.2f}-{job["end"]:.2f}.mp4',
                  'file':path.name,**info,'url':f'/api/clone/assets/{clip_id}/media'}
            metadata.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
        return clip_id

    def run(self,batch_id):
        with self.manager.lock:
            self.running.add(batch_id)
        try:
            batch=self.manager.get(batch_id);request=batch['request'];plan=batch['plan']
            source=self.manager.asset(request['source_id'],'video')
            self.manager.update(batch_id,status='running',phase='cropping',message='正在按 15 秒限位裁切')
            children=copy.deepcopy(batch.get('children',[]))
            for index,job in enumerate(plan['jobs']):
                clip_id=self.cut(batch_id,index,job,source)
                payload=self.child_request(request,request['segments'],job,clip_id)
                payload.update(interval_batch_id=batch_id,interval_job_index=index)
                self.manager.validate_generation(payload)
                existing=next((row for row in children if row['index']==index),None)
                if existing is None:
                    existing={'index':index,'job':job,'source_id':clip_id,'payload':payload};children.append(existing)
                if not request.get('prepare_only'):
                    # 崩溃发生在子任务创建和父快照保存之间时按批次标签找回，避免重复提交。
                    with self.manager.lock:
                        candidates=[row for row in self.manager.tasks.values() if row.get('interval_batch_id',row.get('request',{}).get('interval_batch_id'))==batch_id and row.get('interval_job_index',row.get('request',{}).get('interval_job_index'))==index and row['status'] not in ('error','canceled')]
                        known=self.manager.tasks.get(existing.get('task_id'))
                        found=known if known and known['status'] not in ('error','canceled') else max(candidates,key=lambda row:row.get('created_at',0),default=None)
                        if found and found['status']=='done' and (not found.get('result',{}).get('video') or not self.result_path(found['result']['video']).is_file()):
                            found=None
                    if found is None:
                        found=self.manager.submit('generate-prepared',payload)
                    existing['task_id']=found['id']
                self.manager.update(batch_id,children=children,percent=round((index+1)/len(plan['jobs'])*20),message=f'已裁切 {index+1}/{len(plan["jobs"])} 个片段')
            if request.get('prepare_only'):
                self.manager.update(batch_id,status='done',phase='prepared',percent=100,message='切片和提交参数已验证；未调用 H3',result={'prepare_only':True,'clip_count':len(children)})
                return
            while True:
                if self.manager.get(batch_id)['status']=='canceled':
                    raise InterruptedError('批次已取消')
                rows=[self.manager.get(child['task_id']) for child in children]
                failed=next((row for row in rows if row['status'] in ('error','canceled')),None)
                if failed:
                    raise RuntimeError(f'子任务失败，成功结果已保留：{failed.get("message",failed["id"])}')
                completed=sum(row['status']=='done' for row in rows)
                self.manager.update(batch_id,phase='generating',message=f'已完成 {completed}/{len(rows)} 个生成片段',percent=20+round(70*completed/len(rows)))
                if completed==len(rows):
                    break
                time.sleep(.5)
            self.manager.update(batch_id,phase='composing',message='正在按原时间轴回拼，保留原声音轨',percent=92)
            result=self.compose(batch_id,request,plan,children,source)
            self.manager.update(batch_id,status='done',phase='done',percent=100,message='分段生成与回拼完成',result=result)
        except InterruptedError:
            self.cancel_children(batch_id)
        except Exception as error:
            self.manager.update(batch_id,status='error',message=str(error),error=str(error))
            self.cancel_children(batch_id)
        finally:
            with self.manager.lock:
                self.running.discard(batch_id)

    def cancel_children(self,batch_id):
        for child in self.manager.get(batch_id).get('children',[]):
            if not child.get('task_id'):
                continue
            try:
                if self.manager.get(child['task_id'])['status'] not in ('done','error','canceled'):
                    self.manager.cancel(child['task_id'])
            except ValueError:
                pass

    def compose(self,batch_id,request,plan,children,source):
        original=self.manager.folder(source['id'])/source['file']
        folder=self.manager.folder(batch_id)
        first=self.manager.get(children[0]['task_id'])
        from .clone_center import probe
        first_path=self.result_path(first['result']['video'])
        info=probe(first_path);width,height=info['width'],info['height']
        parts=[];selected_spans=[];cursor=0
        for child in children:
            job=child['job']
            output=self.manager.get(child['task_id'])['result']['video']
            for span in job.get('edits',[job]):
                if request['output']=='full' and span['start_frame']>cursor:
                    parts.append((original,cursor,span['start_frame']-cursor))
                parts.append((self.result_path(output),span['trim_start_frame'],span['trim_frames']))
                selected_spans.append(span)
                cursor=span['end_frame']
        if request['output']=='full' and cursor<plan['total_frames']:
            parts.append((original,cursor,plan['total_frames']-cursor))
        clips=[]
        for index,(path,start,frames) in enumerate(parts):
            clip=folder/f'compose-{index}.mp4'
            vf=f'fps={FPS},scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,tpad=stop_mode=clone:stop_duration=2'
            self.command(batch_id,['-ss',start/FPS,'-i',path,'-vf',vf,'-frames:v',frames,'-an','-c:v','libx264','-pix_fmt','yuv420p','-preset','fast','-crf','18',clip])
            clips.append(clip)
        listing=folder/'concat.txt'
        listing.write_text(''.join(f"file '{path.name}'\n" for path in clips),encoding='utf-8')
        joined=folder/'joined.mp4'
        self.command(batch_id,['-f','concat','-safe','0','-i',listing,'-c','copy',joined])
        final=self.output/reserve_video_name(self.output)
        temporary=folder/'composed.partial.mp4'
        audio=self.has_audio(original)
        if not audio:
            self.command(batch_id,['-i',joined,'-map','0:v:0','-c:v','copy','-movflags','+faststart',temporary])
        elif request['output']=='full':
            self.command(batch_id,['-i',joined,'-i',original,'-map','0:v:0','-map','1:a:0','-c:v','copy','-c:a','aac','-t',plan['duration'],'-movflags','+faststart',temporary])
        else:
            filters=[];labels=[]
            for index,span in enumerate(selected_spans):
                filters.append(f'[1:a:0]atrim=start={span["start"]}:end={span["end"]},asetpts=PTS-STARTPTS[a{index}]');labels.append(f'[a{index}]')
            filters.append(''.join(labels)+f'concat=n={len(labels)}:v=0:a=1[audio]')
            self.command(batch_id,['-i',joined,'-i',original,'-filter_complex',';'.join(filters),'-map','0:v:0','-map','[audio]','-c:v','copy','-c:a','aac','-movflags','+faststart',temporary])
        duration=sum(frames for _,_,frames in parts)/FPS
        if abs(probe(temporary)['duration']-duration)>.1 or audio and not self.has_audio(temporary):
            raise RuntimeError('回拼时长或原声音轨校验失败，未发布成片')
        temporary.replace(final)
        return {'video':f'/outputs/{final.name}','duration':duration,'child_count':len(children)}

    def result_path(self,url):
        if not isinstance(url,str) or not url.startswith('/outputs/'):
            raise ValueError('子任务没有可用的本地视频结果')
        return self.output/Path(unquote(url)).name

    @staticmethod
    def has_audio(path):
        tool=find_tool(ROOT_DIR,'ffprobe') or 'ffprobe'
        result=subprocess.run([tool,'-v','error','-select_streams','a:0','-show_entries','stream=index','-of','csv=p=0',str(path)],capture_output=True,text=True,timeout=30,creationflags=FLAGS)
        if result.returncode:
            raise RuntimeError(result.stderr.strip()[-500:] or '无法读取原声音轨')
        return bool(result.stdout.strip())
