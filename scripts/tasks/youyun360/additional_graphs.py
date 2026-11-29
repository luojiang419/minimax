"""按镜像随附 Comfy-Org 原生模板组合其他图片、视频家族。"""
from pathlib import Path
import shutil
import subprocess
import json

SEED = 36020261129


def node(kind, **inputs): return {'class_type': kind, 'inputs': inputs}


def image(model, clip, clip_type, vae, prompt, steps=20, cfg=1, latent='EmptyLatentImage', sampler='euler', scheduler='simple', width=1024, height=1024):
    return {'1': node('UNETLoader', unet_name=model, weight_dtype='default'),
        '2': node('CLIPLoader', clip_name=clip, type=clip_type, device='default'),
        '3': node('VAELoader', vae_name=vae), '4': node('CLIPTextEncode', clip=['2', 0], text=prompt),
        '5': node(latent, width=width, height=height, batch_size=1),
        '6': node('KSampler', model=['1', 0], positive=['4', 0], negative=['10', 0], latent_image=['5', 0],
                  seed=SEED, steps=steps, cfg=cfg, sampler_name=sampler, scheduler=scheduler, denoise=1),
        '7': node('VAEDecode', samples=['6', 0], vae=['3', 0]),
        '8': node('SaveImage', images=['7', 0], filename_prefix='Youyun360'),
        '10': node('ConditioningZeroOut', conditioning=['4', 0])}


def checkpoint(name, prompt, width=1024):
    g = image('', '', '', '', prompt, steps=30, cfg=6, sampler='dpmpp_2m', scheduler='karras', width=width, height=width)
    g['1'] = node('CheckpointLoaderSimple', ckpt_name=name)
    del g['2'], g['3']
    g['4']['inputs']['clip']=['1',1]
    g['10'] = node('CLIPTextEncode',clip=['1',1],text='blurry, distorted, low quality, watermark, text')
    g['7']['inputs']['vae']=['1',2]
    return g


def advanced(g, cfg=1, scheduler=None):
    old=g['6']['inputs']
    g['6']=node('SamplerCustomAdvanced',noise=['15',0],guider=['16',0],sampler=['17',0],sigmas=['18',0],latent_image=['5',0])
    g['15']=node('RandomNoise',noise_seed=SEED)
    g['16']=node('CFGGuider',model=['1',0],positive=['4',0],negative=['10',0],cfg=cfg)
    g['17']=node('KSamplerSelect',sampler_name=old['sampler_name'])
    g['18']=scheduler or node('BasicScheduler',model=['1',0],steps=old['steps'],scheduler=old['scheduler'],denoise=1)
    return g


def flux2(prompt):
    g=image('flux/flux-2-klein-4b.safetensors','qwen_3_4b.safetensors','flux2','flux2-vae.safetensors',prompt,4,1,'EmptyFlux2LatentImage')
    return advanced(g,1,node('Flux2Scheduler',steps=4,width=1024,height=1024))


def flux1(prompt):
    g=image('flux/flux1-schnell.safetensors','','','z_image_vae.safetensors',prompt,4,1,'EmptySD3LatentImage')
    g['2']=node('DualCLIPLoader',clip_name1='clip_l.safetensors',clip_name2='t5xxl_fp16.safetensors',type='flux',device='default')
    return g


def minimax(prompt):
    from app.minimax_image_workflow import comfy_prompt
    g=comfy_prompt(prompt,2048,2048,6,SEED,[])
    g['1']['inputs']['unet_name']='Youyun360/minimax_h3_image_pruned_w4a8.safetensors'
    g['3']['inputs']['vae_name']='Youyun360/minimax_h3_image_vae_fp16.safetensors'
    return g


def wan(prompt, version='2.2'):
    g=image('Wan/Wan2_2-TI2V-5B_fp8_e4m3fn_scaled_KJ.safetensors','umt5_xxl_fp8_e4m3fn_scaled.safetensors','wan','Wan2_2_VAE_bf16.safetensors',prompt,20,5,'EmptyHunyuanLatentVideo',sampler='uni_pc',width=832,height=480)
    g['5']['inputs']['length']=81
    g['5']=node('Wan22ImageToVideoLatent',vae=['3',0],width=832,height=480,length=81,batch_size=1)
    g['11']=node('ModelSamplingSD3',model=['1',0],shift=8)
    g['6']['inputs']['model']=['11',0]
    g['10']=node('CLIPTextEncode',clip=['2',0],text='oversaturated, blurry, still image, distorted, low quality, subtitles, watermark')
    if version=='2.1':
        g['1']['inputs']['unet_name']='Wan/Wan2_1-T2V-1_3B_bf16.safetensors'
        g['3']['inputs']['vae_name']='Wan2_1_VAE_bf16.safetensors'
        g['5']=node('EmptyHunyuanLatentVideo',width=832,height=480,length=81,batch_size=1)
        g['6']['inputs'].update(steps=30,cfg=6,sampler_name='uni_pc')
    g['7']['class_type']='VAEDecodeTiled'
    g['7']['inputs'].update(tile_size=512,overlap=64,temporal_size=32,temporal_overlap=4)
    g['8']=node('CreateVideo',images=['7',0],fps=24)
    g['9']=node('SaveVideo',video=['8',0],filename_prefix='Youyun360',format='mp4',codec='h264')
    return g


def ltx(prompt):
    g=image('Ltx/ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors',
            'gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors','ltxv',
            'ltx-2.5-video-vae-bf16.safetensors',prompt,8,1,'EmptyLTXVLatentVideo',sampler='euler_ancestral',width=768,height=512)
    g=advanced(g)
    g['5']['inputs']['length']=97
    g['20']=node('VAELoader',vae_name='ltx-2.5-audio-vae-bf16.safetensors')
    g['21']=node('LTXVEmptyLatentAudio',frames_number=97,frame_rate=24,batch_size=1,audio_vae=['20',0])
    g['22']=node('LTXVConcatAVLatent',video_latent=['5',0],audio_latent=['21',0])
    g['23']=node('LTXVConditioning',positive=['4',0],negative=['10',0],frame_rate=24)
    g['16']=node('LTXVDualCFGGuider',model=['1',0],positive=['23',0],negative=['23',1],video_cfg=1,audio_cfg=1)
    g['18']=node('ManualSigmas',sigmas='1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0')
    g['6']['inputs']['latent_image']=['22',0]
    g['24']=node('LTXVSeparateAVLatent',av_latent=['6',0])
    g['7']=node('VAEDecodeTiled',samples=['24',0],vae=['3',0],tile_size=512,overlap=64,temporal_size=32,temporal_overlap=8)
    g['25']=node('LTXVAudioVAEDecode',samples=['24',1],audio_vae=['20',0])
    g['8']=node('CreateVideo',images=['7',0],audio=['25',0],fps=24)
    g['9']=node('SaveVideo',video=['8',0],filename_prefix='Youyun360',format='mp4',codec='h264')
    return g


def ideogram(prompt,fp8=False):
    g=image('ideogram/ideogram4_int8_convrot.safetensors','qwen3vl_8b_fp8_scaled.safetensors','ideogram4','flux2-vae.safetensors',prompt,20,7,'EmptyFlux2LatentImage')
    g=advanced(g,7,node('Ideogram4Scheduler',steps=20,width=1024,height=1024,mu=0.5,std=1.75))
    g['19']=node('UNETLoader',unet_name='ideogram/ideogram4_unconditional_int8_convrot.safetensors',weight_dtype='default')
    g['16']=node('DualModelGuider',model=['1',0],model_negative=['19',0],positive=['4',0],cfg=7)
    if fp8:
        g['1']['inputs']['unet_name']='ideogram/ideogram4_fp8_scaled.safetensors'
        g['19']['inputs']['unet_name']='ideogram/ideogram4_unconditional_fp8_scaled.safetensors'
    return g


def ideogram_native():
    prompt=json.dumps({'aspect_ratio':'1:1','high_level_description':
        'A watercolor landscape of distant blue mountains reflected in a tranquil lake at sunrise, '
        'pine trees and soft mist. No people, no writing, no logo.'},ensure_ascii=False)
    g=ideogram(prompt)
    g['18']['inputs']['mu']=0.0
    g['20']=node('CFGOverride',model=['1',0],cfg=3,start_percent=0.7,end_percent=1.0)
    g['16']['inputs'].update(model=['20',0],negative=['10',0])
    return g


def chroma(prompt):
    g=image('Chroma1/Chroma1-HD-fp8mixed.safetensors','t5xxl_fp8_e4m3fn.safetensors','chroma','z_image_vae.safetensors',prompt,26,3.5,'EmptySD3LatentImage',scheduler='beta')
    g['11']=node('ModelSamplingAuraFlow',model=['1',0],shift=1)
    g['6']['inputs']['model']=['11',0]
    g['10']=node('CLIPTextEncode',clip=['2',0],text='blurry, low quality, distorted, watermark')
    return g


def anima(prompt):
    return image('anima/anima-base-v1.0-int8convrot.safetensors','qwen_3_06b_base.safetensors','stable_diffusion',
                 'qwen_image_vae.safetensors','An anime illustration. '+prompt,30,4)


def boogu(prompt):
    return image('boogu/boogu_image_turbo_fp8_scaled.safetensors','qwen3vl_8b_fp8_scaled.safetensors','boogu',
                 'z_image_vae.safetensors',prompt,4,1,sampler='lcm',scheduler='sgm_uniform')


def longcat(prompt):
    return image('longcat/longcat_image_bf16.safetensors','qwen_2.5_vl_7b_fp8_scaled.safetensors','longcat_image',
                 'z_image_vae.safetensors',prompt,20,4,'EmptySD3LatentImage')


def pixeldit(prompt):
    return image('PixelDiT/pixeldit_1300m_1024px_bf16.safetensors','gemma_2_2b_it_elm_bf16.safetensors','pixeldit',
                 'pixel_space',prompt,30,4,'EmptyChromaRadianceLatentImage',sampler='er_sde')


def lens(prompt):
    g=image('Lens/lens_turbo_bf16.safetensors','gpt_oss_20b_mxfp4.safetensors','lens',
            'flux2-vae.safetensors',prompt,4,1,width=1440,height=1440)
    g['11']=node('ModelSamplingFlux',model=['1',0],max_shift=1.15,base_shift=0.5,width=1440,height=1440)
    g['6']['inputs']['model']=['11',0]
    return g


def flux3(prompt):
    return image('flux3/flux3_image_klein_sd_int8_convrot.safetensors','qwen3vl_4b_bf16.safetensors','flux3',
                 'flux2-vae.safetensors',prompt,16,1,'EmptyFlux2LatentImage')


def hunyuan(prompt):
    g=wan(prompt)
    g['1']['inputs']['unet_name']='hunyuan/hunyuanvideo1.5_480p_t2v_cfg_distilled_fp8_scaled.safetensors'
    g['2']=node('DualCLIPLoader',clip_name1='qwen_2.5_vl_7b_fp8_scaled.safetensors',
                clip_name2='byt5_small_glyphxl_fp16.safetensors',type='hunyuan_video_15',device='default')
    g['3']['inputs']['vae_name']='hunyuanvideo15_vae_fp16.safetensors'
    g['5']=node('EmptyHunyuanVideo15Latent',width=832,height=480,length=49,batch_size=1)
    g['11']['inputs']['shift']=7
    g['6']['inputs'].update(cfg=1,sampler_name='euler',steps=20)
    return g


def kandinsky(prompt):
    g=wan(prompt,'2.1')
    g['1']['inputs']['unet_name']='kandinsky/kandinsky5lite_t2v_sft_5s.safetensors'
    g['2']=node('DualCLIPLoader',clip_name1='clip_l.safetensors',clip_name2='qwen_2.5_vl_7b_fp8_scaled.safetensors',type='kandinsky5',device='default')
    g['3']['inputs']['vae_name']='hunyuan_video_vae_bf16.safetensors'
    g['5']=node('EmptyHunyuanLatentVideo',width=768,height=512,length=121,batch_size=1)
    g['6']['inputs'].update(steps=32,cfg=5,sampler_name='euler')
    g['11']['inputs']['shift']=10
    return g


def mochi(prompt):
    g=wan(prompt,'2.1')
    g['1']['inputs']['unet_name']='mochi/mochi_preview_bf16.safetensors'
    g['2']=node('CLIPLoader',clip_name='t5xxl_fp16.safetensors',type='mochi',device='default')
    g['3']['inputs']['vae_name']='mochi_vae.safetensors'
    g['5']=node('EmptyMochiLatentVideo',width=848,height=480,length=85,batch_size=1)
    g['6']['inputs'].update(steps=30,cfg=4.5,sampler_name='euler')
    g['8']['inputs']['fps']=30
    # Mochi 原生 shift=6、multiplier=1；不能用 SD3 的 multiplier=1000 覆盖。
    del g['11']
    g['6']['inputs']['model']=['1',0]
    return g


def svd():
    target=Path('/root/ComfyUI/input/youyun360-svd-reference.png')
    shutil.copy2('/root/ComfyUI/output/Youyun360/krea2-turbo_00001_.png',target)
    g={'1':node('ImageOnlyCheckpointLoader',ckpt_name='SVD/svd_xt.safetensors'),
       '2':node('LoadImage',image=target.name),
       '3':node('SVD_img2vid_Conditioning',clip_vision=['1',1],init_image=['2',0],vae=['1',2],
                width=1024,height=576,video_frames=25,motion_bucket_id=127,fps=6,augmentation_level=0),
       '4':node('VideoLinearCFGGuidance',model=['1',0],min_cfg=1),
       '6':node('KSampler',model=['4',0],positive=['3',0],negative=['3',1],latent_image=['3',2],
                seed=SEED,steps=20,cfg=2.5,sampler_name='euler',scheduler='karras',denoise=1),
       '7':node('VAEDecode',samples=['6',0],vae=['1',2]),
       '8':node('CreateVideo',images=['7',0],fps=6),
       '9':node('SaveVideo',video=['8',0],filename_prefix='Youyun360',format='mp4',codec='h264')}
    return g


def wan22_i2v(prompt):
    target=Path('/root/ComfyUI/input/youyun360-wan22-reference.png')
    subprocess.run(['ffmpeg','-v','error','-y','-ss','0.1','-i',
                    '/root/ComfyUI/output/Youyun360/h3-sage20_00001_.mp4','-frames:v','1',str(target)],check=True)
    g=wan(prompt,'2.1')
    g['1']['inputs']['unet_name']='Wan/wan2.2_i2v_high_noise_14B_int8_convrot.safetensors'
    g['30']=node('UNETLoader',unet_name='Wan/wan2.2_i2v_low_noise_14B_int8_convrot.safetensors',weight_dtype='default')
    g['31']=node('ModelSamplingSD3',model=['30',0],shift=5)
    g['11']['inputs']['shift']=5
    g['32']=node('LoadImage',image=target.name)
    g['5']=node('WanImageToVideo',positive=['4',0],negative=['10',0],vae=['3',0],width=832,height=480,length=81,batch_size=1,start_image=['32',0])
    g['6']=node('KSamplerAdvanced',model=['11',0],positive=['5',0],negative=['5',1],latent_image=['5',2],
                add_noise='enable',noise_seed=SEED,steps=30,cfg=3.5,sampler_name='euler',scheduler='simple',
                start_at_step=0,end_at_step=15,return_with_leftover_noise='enable')
    g['33']=node('KSamplerAdvanced',model=['31',0],positive=['5',0],negative=['5',1],latent_image=['6',0],
                 add_noise='disable',noise_seed=0,steps=30,cfg=3.5,sampler_name='euler',scheduler='simple',
                 start_at_step=15,end_at_step=30,return_with_leftover_noise='disable')
    g['7']['inputs']['samples']=['33',0]
    return g


def sd3(prompt):
    g=checkpoint('sd3_medium_incl_clips_t5xxlfp8.safetensors',prompt)
    g['5']['class_type']='EmptySD3LatentImage'
    g['11']=node('ModelSamplingSD3',model=['1',0],shift=3)
    g['6']['inputs'].update(model=['11',0],steps=28,cfg=4.5,sampler_name='euler',scheduler='sgm_uniform')
    return g


def hidream(prompt):
    return {'1':node('CheckpointLoaderSimple',ckpt_name='hidream_o1_image_dev_fp8_scaled.safetensors'),
       '2':node('ModelNoiseScale',model=['1',0],noise_scale=7.6),
       '3':node('BasicScheduler',model=['2',0],scheduler='normal',steps=28,denoise=1),
       '4':node('CLIPTextEncode',clip=['1',1],text=prompt),
       '5':node('EmptyHiDreamO1LatentImage',width=2048,height=2048,batch_size=1),
       '6':node('SamplerCustom',model=['2',0],add_noise=True,noise_seed=SEED,cfg=1,
                positive=['4',0],negative=['10',0],sampler=['11',0],sigmas=['3',0],latent_image=['5',0]),
       '7':node('VAEDecode',samples=['6',0],vae=['1',2]),
       '8':node('SaveImage',images=['7',0],filename_prefix='Youyun360'),
       '10':node('CLIPTextEncode',clip=['1',1],text=''),
       '11':node('SamplerLCM',s_noise=1,s_noise_end=1,noise_clip_std=2.5)}


def firered(bf16=False):
    target=Path('/root/ComfyUI/input/youyun360-firered-reference.png')
    shutil.copy2('/root/ComfyUI/output/Youyun360/krea2-turbo_00001_.png',target)
    g=image('FireRed/FireRed-Image-Edit-1.1_fp8mixed_comfy.safetensors','qwen_2.5_vl_7b_fp8_scaled.safetensors',
            'qwen_image','qwen_image_vae.safetensors','',40,4)
    g['20']=node('LoadImage',image=target.name)
    g['4']=node('TextEncodeQwenImageEditPlus',clip=['2',0],vae=['3',0],image1=['20',0],
                prompt='Change only the red apple into a green apple. Keep the blue teapot and all other objects and lighting unchanged.')
    g['10']=node('TextEncodeQwenImageEditPlus',clip=['2',0],vae=['3',0],image1=['20',0],prompt='')
    g['5']=node('VAEEncode',pixels=['20',0],vae=['3',0])
    if bf16:g['1']['inputs']['unet_name']='FireRed/FireRed-Image-Edit-1.0-transformer.safetensors'
    g['11']=node('ModelSamplingAuraFlow',model=['1',0],shift=3.1)
    g['12']=node('CFGNorm',model=['11',0],strength=1.0)
    g['6']['inputs']['model']=['12',0]
    return g


def ltx_two_stage(prompt):
    g=ltx(prompt)
    g['4']['inputs']['text']=('A realistic cinematic shot of exactly one matte blue ceramic teapot with a single '
        'curved handle on its right side and a single short spout on its left side. Exactly one red apple '
        'rests beside it on an oak table near a sunlit window. Thin steam rises from the spout. The camera '
        'moves gently closer. Consistent solid ceramic shapes, no extra spouts, soft daylight, quiet ambience, no text.')
    g['5']['inputs'].update(width=640,height=384)
    g['27']=node('LatentUpscaleModelLoader',model_name='ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors')
    g['26']=node('LTXVLatentUpsampler',samples=['24',0],upscale_model=['27',0],vae=['3',0])
    g['28']=node('LTXVConcatAVLatent',video_latent=['26',0],audio_latent=['24',1])
    g['31']=node('RandomNoise',noise_seed=42)
    g['32']=node('ManualSigmas',sigmas='0.85, 0.7250, 0.4219, 0.0')
    g['30']=node('SamplerCustomAdvanced',noise=['31',0],guider=['16',0],sampler=['17',0],sigmas=['32',0],latent_image=['28',0])
    g['34']=node('LTXVSeparateAVLatent',av_latent=['30',0])
    g['7']['inputs']['samples']=['34',0]
    g['25']['inputs']['samples']=['34',1]
    return g


def cascade(prompt):
    return {'1':node('CheckpointLoaderSimple',ckpt_name='Stable-Cascade/stable_cascade_stage_c.safetensors'),
       '2':node('CheckpointLoaderSimple',ckpt_name='Stable-Cascade/stable_cascade_stage_b.safetensors'),
       '3':node('ModelSamplingStableCascade',model=['1',0],shift=2),
       '4':node('CLIPTextEncode',clip=['1',1],text=prompt),
       '5':node('StableCascade_EmptyLatentImage',width=1024,height=1024,compression=42,batch_size=1),
       '6':node('KSampler',model=['3',0],positive=['4',0],negative=['10',0],latent_image=['5',0],
                seed=SEED,steps=20,cfg=4,sampler_name='euler_ancestral',scheduler='simple',denoise=1),
       '7':node('StableCascade_StageB_Conditioning',conditioning=['4',0],stage_c=['6',0]),
       '8':node('StableCascade_StageB_Conditioning',conditioning=['10',0],stage_c=['6',0]),
       '9':node('KSampler',model=['2',0],positive=['7',0],negative=['8',0],latent_image=['5',1],
                seed=SEED,steps=10,cfg=1.1,sampler_name='euler_ancestral',scheduler='simple',denoise=1),
       '10':node('ConditioningZeroOut',conditioning=['4',0]),
       '11':node('VAEDecode',samples=['9',0],vae=['2',2]),
       '12':node('SaveImage',images=['11',0],filename_prefix='Youyun360')}


def rife_fps():
    import time
    import urllib.request
    request=urllib.request.Request('http://127.0.0.1:6006/free',data=b'{"unload_models":true,"free_memory":true}',headers={'Content-Type':'application/json'})
    urllib.request.urlopen(request).close()
    time.sleep(10)
    target=Path('/root/ComfyUI/input/youyun360-rife-reference.mp4')
    shutil.copy2('/root/ComfyUI/output/Youyun360/h3-sage20_00001_.mp4',target)
    return {'1':node('LoadVideo',file=target.name),
       '2':node('GetVideoComponents',video=['1',0]),
       '3':node('ImageScale',image=['2',0],upscale_method='lanczos',width=1920,height=1088,crop='disabled'),
       '4':node('RIFE VFI',ckpt_name='rife49.pth',frames=['3',0],clear_cache_after_n_frames=10,multiplier=2,
                fast_mode=True,ensemble=True,scale_factor=1.0,dtype='float32',torch_compile=False,batch_size=1),
       '5':node('CreateVideo',images=['4',0],audio=['2',1],fps=48),
       '6':node('SaveVideo',video=['5',0],filename_prefix='Youyun360',format='mp4',codec='h264')}


def longcat_video(prompt):
    info=json.loads((Path(__file__).resolve().parents[3]/'outputs/youyun360/object_info.json').read_text())
    def native(kind,**inputs):
        for key,spec in info[kind]['input']['required'].items():
            if key in inputs:continue
            if len(spec)>1 and isinstance(spec[1],dict) and 'default' in spec[1]:inputs[key]=spec[1]['default']
            elif isinstance(spec[0],list):inputs[key]=spec[0][0]
        return node(kind,**inputs)
    model='longcat/LongCat_TI2V_comfy_fp8_e4m3fn_scaled_KJ.safetensors'
    g={'1':native('WanVideoModelLoader',model=model,base_precision='bf16',quantization='fp8_e4m3fn_scaled',
                 load_device='offload_device',attention_mode='sdpa',lora=['8',0],block_swap_args=['9',0]),
       '2':native('WanVideoVAELoader',model_name='Wan2_1_VAE_bf16.safetensors',precision='bf16'),
       '3':native('WanVideoTextEncodeCached',model_name='umt5-xxl-enc-bf16.safetensors',precision='bf16',
                 positive_prompt=prompt,negative_prompt='blurry, low quality, distorted, extra objects, subtitles',
                 quantization='disabled',use_disk_cache=True,device='gpu'),
       '4':native('WanVideoEmptyEmbeds',width=832,height=480,num_frames=93),
       '5':native('WanVideoSampler',model=['1',0],image_embeds=['4',0],text_embeds=['3',0],
                 steps=10,cfg=1,shift=12,seed=SEED,force_offload=True,scheduler='longcat_distill_euler',riflex_freq_index=0,
                 rope_function='comfy'),
       '6':native('WanVideoDecode',vae=['2',0],samples=['5',0],enable_vae_tiling=False),
       '7':node('CreateVideo',images=['6',0],fps=15),
       '8':native('WanVideoLoraSelect',lora='Wan/LongCat_distill_lora_alpha64_bf16.safetensors',strength=1,merge_loras=False),
       '9':native('WanVideoBlockSwap',blocks_to_swap=20,offload_img_emb=False,offload_txt_emb=False,
                 use_non_blocking=True,vace_blocks_to_swap=0,prefetch_blocks=1,block_swap_debug=False),
       '10':node('SaveVideo',video=['7',0],filename_prefix='Youyun360',format='mp4',codec='h264')}
    return g


def builders(still,video):
    return {'minimax-image':lambda:minimax(still),'flux1-schnell':lambda:flux1(still),
        'flux2-klein':lambda:flux2(still),'sdxl':lambda:checkpoint('SDXL/sd_xl_base_1.0.safetensors',still),
        'sd15':lambda:checkpoint('DreamShaper_8_pruned.safetensors',still,768),
        'wan21':lambda:wan(video,'2.1'),'wan22':lambda:wan(video),'ltx25':lambda:ltx(video),
        'ideogram4':lambda:ideogram(still),'chroma':lambda:chroma(still),'anima':lambda:anima(still),
        'boogu':lambda:boogu(still),'longcat':lambda:longcat(still),'pixeldit':lambda:pixeldit(still),
        'lens':lambda:lens(still),'flux3-klein':lambda:flux3(still),'hunyuan15':lambda:hunyuan(video),
        'kandinsky5':lambda:kandinsky(video),'mochi':lambda:mochi(video),'svd-xt':svd,
        'wan22-14b-i2v':lambda:wan22_i2v(video),
        'sd21':lambda:checkpoint('v2-1_768-ema-pruned.safetensors',still,768),
        'sd3':lambda:sd3(still),'hidream-o1':lambda:hidream(still),'firered-edit':firered,
        'ltx25-2stage':lambda:ltx_two_stage(video),
        'mochi-native':lambda:mochi(video),'kandinsky5-native':lambda:kandinsky(video),
        'stable-cascade':lambda:cascade(still),'moody-fps-native':rife_fps,
        'longcat-video':lambda:longcat_video(video),'firered-bf16-edit':lambda:firered(bf16=True),
        'ideogram4-fp8-landscape':lambda:ideogram('A watercolor landscape of mountains reflected in a tranquil lake at sunrise, pine trees, soft mist, no people, no writing.',fp8=True),
        'firered-native-edit':firered,'ideogram4-native':ideogram_native}
