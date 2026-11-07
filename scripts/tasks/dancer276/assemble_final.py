"""Compose only the completed single-run 768P native groups, preserving source timing."""
from pathlib import Path
import sys,json,hashlib,subprocess,time
ROOT=Path('/root/minimax-node/outputs/runtime/dancer276-final-768p50-20261107')
def run(args):return subprocess.run(['ffmpeg','-nostdin','-v','error','-y']+args,check=True)
def probe(p):return json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-show_streams','-of','json',str(p)]))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
manifest=json.loads((ROOT/'manifest.json').read_text());state=json.loads((ROOT/'state.json').read_text());plan=json.loads((ROOT/'assembly-plan.json').read_text())
assert all(e['status']=='done' for e in state['groups'].values()) and len(state['groups'])==15
source=Path(plan['source']);assert sha(source)==plan['source_sha256']
routes={}
offsets={1:0,2:19,3:29,4:0,5:120,9:0,10:62,15:0,23:0}
for group in manifest['groups']:
 e=state['groups'][group['label']];assert sha(Path(e['file']))==e['sha256']
 for shot in group['shots']:routes[shot]={'file':e['file'],'start':offsets.get(shot,0),'prompt_id':e['prompt_id'],'group':group['label']}
routes[16]={'file':manifest['locked_user_approved16']['file'],'start':0,'prompt_id':'fb0986e984434390ba208d5e2f9a9b7c','group':'userlocked16'}
# The generated two-view glasses group may move its original dissolve. Record
# the observed native cut and apply only whole-sequence temporal conformance.
timing=ROOT/'G910-cut.json'
assert timing.exists(),'native G910 camera-cut inspection required before final composition'
cut=json.loads(timing.read_text());native_cut=cut['native_cut_seconds'];source_cut=62/30;total=172/30
glasses=ROOT/'G910-conformed.mp4';rate1=source_cut/native_cut;rate2=(total-source_cut)/(total-native_cut)
flt=f'[0:v]split=2[x][y];[x]trim=end={native_cut},setpts=(PTS-STARTPTS)*{rate1}[a];[y]trim=start={native_cut}:end={total},setpts=(PTS-STARTPTS)*{rate2}[b];[a][b]concat=n=2:v=1:a=0,fps=30,trim=end_frame=172,setpts=N/(30*TB)[v]'
run(['-i',state['groups']['G910']['file'],'-filter_complex',flt,'-map','[v]','-an','-frames:v','172','-c:v','libx264','-threads','4','-preset','fast','-crf','16',str(glasses)])
for i in [9,10]:routes[i]['file']=str(glasses)
parts=ROOT/'parts';parts.mkdir(exist_ok=True);paths=[];rows=[];offset=0
for row in plan['shots']:
 i=row['shot'];n=90 if i==14 else row['frames'];route=routes.get(i);assert route or row['action']=='preserve_original'
 f=route['file'] if route else str(source);start=route['start'] if route else row['source_start_frame'];out=parts/f'{row["timeline_index"]:02d}-shot-{i:02d}.mp4'
 run(['-i',f,'-vf',f'fps=30,trim=start_frame={start}:end_frame={start+n},setpts=N/(30*TB),scale=1376:768:flags=lanczos,setsar=1','-frames:v',str(n),'-an','-c:v','libx264','-threads','4','-preset','fast','-crf','16','-pix_fmt','yuv420p','-video_track_timescale','30000',str(out)])
 v=next(x for x in probe(out)['streams'] if x['codec_type']=='video');assert int(v['nb_read_frames'])==n
 rows.append({'shot':i,'output_frames':[offset,offset+n],'source_frames':[row['source_start_frame'],row['source_end_frame']],'route':route});paths.append(out);offset+=n
assert offset==1267
editorial=[]
for before,after,n,fade_start,clean_end in [(11,12,49,41,None),(18,19,26,20,21)]:
 ix=next(i for i,r in enumerate(rows) if r['shot']==before);iy=next(i for i,r in enumerate(rows) if r['shot']==after);out=paths[ix].with_name(paths[ix].stem+'-dissolve.mp4');end=n-1;alpha=f'clip((T-{fade_start}/30)/({end-fade_start}/30),0,1)'
 head=f'trim=end_frame={clean_end},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration=1,fps=30,trim=end_frame={n},' if clean_end else ''
 flt=f'[0:v]{head}settb=1/30000,setpts=N/(30*TB)[a];[1:v]trim=end_frame=1,setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration=2,fps=30,trim=end_frame={n},settb=1/30000,setpts=N/(30*TB)[b];[a][b]blend=all_expr=\'A*(1-({alpha}))+B*({alpha})\'[v]'
 run(['-i',str(paths[ix]),'-i',str(paths[iy]),'-filter_complex',flt,'-map','[v]','-frames:v',str(n),'-an','-c:v','libx264','-threads','4','-preset','fast','-crf','16','-video_track_timescale','30000',str(out)]);paths[ix]=out;editorial.append([before,after,fade_start,n])
listing=ROOT/'concat.txt';listing.write_text(''.join("file '"+str(p)+"'\n" for p in paths))
out=ROOT/'Timeline-2-final-768P50.mp4'
af='[1:a]asplit=3[a0][a1][a2];[a0]atrim=end_sample=1259200,asetpts=PTS-STARTPTS[b0];[a1]atrim=start_sample=1259200:end_sample=1332800,asetpts=PTS-STARTPTS,atempo=0.511111111111,apad,atrim=end_sample=144000[b1];[a2]atrim=start_sample=1332800,asetpts=PTS-STARTPTS[b2];[b0][b1][b2]concat=n=3:v=0:a=1,apad,atrim=end_sample=2027200[a]'
run(['-f','concat','-safe','0','-i',str(listing),'-i',str(source),'-filter_complex',af,'-map','0:v:0','-map','[a]','-vf','setpts=N/(30*TB)','-r','30','-frames:v','1267','-c:v','libx264','-threads','4','-preset','fast','-crf','16','-pix_fmt','yuv420p','-video_track_timescale','30000','-c:a','aac','-b:a','320k','-ar','48000','-t',str(1267/30),'-movflags','+faststart',str(out)])
p=probe(out);v=next(x for x in p['streams'] if x['codec_type']=='video');assert (v['width'],v['height'])==(1376,768) and int(v['nb_read_frames'])==1267 and v['avg_frame_rate']=='30/1'
run(['-i',str(out),'-f','null','-'])
report={'status':'assembled_awaiting_final_visual_review','file':str(out),'sha256':sha(out),'bytes':out.stat().st_size,'probe':p,'parts':rows,'editorial':editorial,'duration':1267/30,'steps':50,'fps':30,'frames':1267,'full_decode':True,'single_generation_per_group':True,'locked16':'fb0986e984434390ba208d5e2f9a9b7c','finished_at':time.time()}
(ROOT/'delivery.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps({k:v for k,v in report.items() if k not in ['probe','parts']},ensure_ascii=False))
