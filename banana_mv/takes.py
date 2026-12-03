"""Per-clip audition and bounded batch retakes; never replan the story ledger."""
import copy
import hashlib
import json
import random
import re
import shutil
import threading
import tempfile
import time
import urllib.parse
import uuid
from pathlib import Path

from banana_mv import server as app
from banana_mv import masters

PREVIEW_LOCK=threading.Lock()
TERMINAL=('done','error','cancelled','interrupted')


def segment(job, index):
    if isinstance(index,bool) or not isinstance(index,int) or not 0<=index<len(job['segments']):
        raise ValueError('無效的丹藥段落編號。')
    return job['segments'][index]


def take_dir(job,index,take_id):
    if take_id!='original' and (not isinstance(take_id,str) or len(take_id)!=12 or
                                any(c not in '0123456789abcdef' for c in take_id)):
        raise ValueError('無效的丹藥版本。')
    return app.job_dir(job['id'])/'takes'/f'{index:02d}'/take_id


def take_version(job,index,take_id):
    rows=segment(job,index).get('takes',[])
    for n,row in enumerate(rows,1):
        if row['id']==take_id:return row.get('version',n)
    if take_id=='original':return 1
    raise ValueError('找不到此丹藥版本。')


def take_file(job,index,take_id,name):
    version=take_version(job,index,take_id)
    stem,ext=name.rsplit('.',1)
    return app.job_dir(job['id'])/f'{index:02d}_{stem}_v{version}.{ext}'


def existing_file(job,index,take_id,name):
    path=take_file(job,index,take_id,name)
    if path.is_file():return path
    legacy=take_dir(job,index,take_id)/name
    if legacy.is_file():return legacy
    # Old root RAW belongs to the original render, never to an adopted retake.
    if take_id=='original' and (name=='raw.mp4' or not segment(job,index).get('takes')):
        root=app.job_dir(job['id'])/f'{index:02d}_{"workflow_api.json" if name=="workflow.json" else name}'
        if root.is_file():return root
    return path


def take_source(job,index,take_id='current'):
    seg=segment(job,index)
    if take_id=='current':
        if seg.get('status')!='done':raise ValueError('此段尚未煉製完成。')
        take_id=seg.get('selected_take','original')
    take=next((t for t in seg.get('takes',[]) if t['id']==take_id),None)
    if take_id!='original' and (not take or take['status']!='ready'):
        raise ValueError('此版本尚未完成，不能預覽或採用。')
    if take and take['status']!='ready':raise ValueError('此版本尚未完成。')
    path=existing_file(job,index,take_id,'part.mp4')
    if not path.is_file():raise ValueError('此段毛片遺失。')
    return path


def archive_original(job,index):
    """Copy known legacy versions into flat immutable files; never pair a retake with root RAW."""
    seg=segment(job,index);work=app.job_dir(job['id'])
    if not seg.get('takes'):
        seg['takes']=[{'id':'original','version':1,'status':'ready',
            'seed':seg.get('render_seed',(job['seed']+index)%(2**48)),
            'created':job.get('created',0),'prompt_id':seg.get('prompt_id')}]
        seg.setdefault('selected_take','original')
        # Root PART/prompt are original only before any archived takes exist.
        for name in ('part.mp4','raw.mp4','prompt.txt','workflow.json'):
            old=work/f'{index:02d}_{"workflow_api.json" if name=="workflow.json" else name}'
            target=take_file(job,index,'original',name)
            if old.is_file() and not target.exists():shutil.copyfile(old,target)
    for n,row in enumerate(seg['takes'],1):
        row.setdefault('version',n)
        for name in ('raw.mp4','part.mp4','prompt.txt','workflow.json','repair_request.json','repair_raw.txt','opening.png'):
            source=existing_file(job,index,row['id'],name);target=take_file(job,index,row['id'],name)
            if source.is_file() and source!=target and not target.exists():shutil.copyfile(source,target)
    dest=take_file(job,index,'original','prompt.txt')
    if not dest.exists() and seg.get('selected_take')=='original' and seg.get('prompt'):
        dest.write_text(seg['prompt'],encoding='utf-8')


def clip_url(job,index,take_id):
    return '/api/mv/clip?'+urllib.parse.urlencode({'id':job['id'],'index':index,'take':take_id})


def describe(job):
    """Cheap read-only status enrichment; preview muxing is lazy, on playback."""
    result=copy.deepcopy(job)
    work=app.job_dir(job['id'])
    if job.get('video') and (work/'final.mp4').is_file():result['final_video']=str(work/'final.mp4')
    for master in result.get('final_versions',[]):
        master['download']='/api/mv/file?'+urllib.parse.urlencode({'id':job['id'],'version':master['version']})
    for i,seg in enumerate(result['segments']):
        try:
            source=take_source(job,i)
            seg['preview']=clip_url(job,i,'current')+'&v='+str(source.stat().st_mtime_ns)
        except ValueError:
            continue
        if not seg.get('takes'):
            seg['takes']=[{'id':'original','status':'ready','seed':(job['seed']+i)%(2**48),'created':job.get('created',0)}]
        seg.setdefault('selected_take','original')
        seg['pending_take']=job.get('pending_takes',{}).get(str(i),seg['selected_take'])
        for take in seg['takes']:
            if take['status']=='ready':
                take.update(version=take_version(job,i,take['id']), filename=take_file(job,i,take['id'],'part.mp4').name, preview=clip_url(job,i,take['id']))
                if take.get('upscaled_2k'):
                    take['download_2k']='/api/mv/clip-2k?'+urllib.parse.urlencode(
                        {'id':job['id'],'index':i,'take':take['id']})
                if job['request'].get('production')=='film':
                    filming = existing_file(job,i,take['id'],'prompt.txt')
                    if filming.is_file():
                        take['prompt'] = filming.read_text(encoding='utf-8')
                    elif take['id']==seg.get('selected_take','original'):
                        take['prompt'] = seg.get('prompt','')
    if job.get('kitchen') and job['status'] in ('error','cancelled','interrupted'):
        # 卡住沒炒成的段：把 9B 最後一版草稿給試菜頁，讓使用者手動補或叫 9B 開思考重寫。
        for i,seg in enumerate(result['segments']):
            if seg.get('status')=='done':continue
            drafts=sorted(work.glob(f'{i:02d}_rewrite_raw_*.txt'),key=lambda p:p.stat().st_mtime)
            saved=work/f'{i:02d}_prompt_v1.txt'
            source=saved if saved.is_file() and not seg.get('refresh_prompt') else (drafts[-1] if drafts else None)
            if source:seg['draft']=source.read_text(encoding='utf-8')
    return result


def preview(job,index,take_id='current'):
    """Silent trimmed H3 frames; only final assembly mixes the original song."""
    with PREVIEW_LOCK:
        return take_source(job,index,take_id)



def require_idle(job,cfg,check_queue=True):
    if job['status'] not in TERMINAL+(('kitchen_ready',) if job.get('kitchen') else ()):raise ValueError('請先等這爐完成，或停止後再回爐／選丹。')
    if check_queue:
        queue=app.backend.comfy(cfg,'/queue')
        if queue.get('queue_running') or queue.get('queue_pending'):
            raise ValueError('ComfyUI 還有工作，請等佇列清空再回爐。')


def corrections(indices,instructions,limit=3000):
    if instructions is None:return {}
    if not isinstance(instructions,dict):raise ValueError('局部修改建議需按段落提供。')
    result={}
    for key,text in instructions.items():
        if key not in {str(i) for i in indices} or not isinstance(text,str):
            raise ValueError('局部修改建議只能指定已勾選的段落，內容需為文字。')
        if len(text)>limit:raise ValueError(f'每段局部修改最多 {limit} 字。')
        if text.strip():result[int(key)]=text.strip()
    return result


def repair_prompt(cfg,job,seg,prompt,note,originals,tail,dest,prefix=""):
    """One bounded edit of the chosen clip prompt; never sees the full story."""
    if job['request'].get('production')=='film':
        if job['request'].get('manual_h3'):
            # Absolute manual authority: a retake correction is a complete H3
            # replacement, never a hidden call to the 9B screenplay model.
            from banana_mv.film import normalize_prompt,validate_manual_sound
            corrected=normalize_prompt(note,len(originals)+int(bool(tail)))
            validate_manual_sound(corrected,seg['seconds'],job['request']['sound_mode'])
            return corrected
        from banana_mv.film import write_prompt
        return write_prompt(cfg,job,seg,originals,tail,correction=note,base=prompt,dest=dest,artifact_prefix=prefix)
    from banana_mv.shoot_plan import NATIVE_ENHANCER_SYSTEM,REFERENCE_PERFORMANCE,_pictures,_text
    from banana_mv.core import normalize_mv_prompt
    from banana_mv.lyrics_reference import excerpt, vocal_cast_policy
    guide=Path(cfg['guides']['ref']).read_text(encoding='utf-8')
    system=NATIVE_ENHANCER_SYSTEM+guide+'\n'+REFERENCE_PERFORMANCE
    text=('Revise ONE existing H3 clip prompt using only the requested local corrections. '
          'Preserve everything not targeted by the correction, including identity bindings, '
          'vocal roles, scene separation, action continuity and the local ending. '
          'Keep the target duration and native output format. Return the complete revised prompt, not a diff. '
          'The source audio is supplied to H3, not heard by you; retain <Audio 1>: fully_copy. '
          'Add no speech, lyrics, replacement soundtrack or subtitles. '
          'References identify actors, not frozen expressions or required cast attendance.\n'
          f'Target duration: {seg["seconds"]} seconds.\nOriginal clip prompt:\n'+prompt+
          '\nRequested local corrections:\n'+note+
          '\n'+vocal_cast_policy(job['request'])+
          '\nLocal SRT timing reference:\n'+json.dumps(excerpt(job['request'],seg,picture_offset=int(bool(tail))),ensure_ascii=False))
    refs=([tail] if tail else [])+list(originals)
    if tail:text+='\n<Picture 1> is the actual preceding last frame; other picture numbers already include this slot.'
    request={'system':system,'user':text,'references':[{'slot':i+1,'sha256':hashlib.sha256(Path(p).read_bytes()).hexdigest()} for i,p in enumerate(refs)]}
    (dest/(prefix+'repair_request.json')).write_text(json.dumps(request,ensure_ascii=False,indent=2),encoding='utf-8')
    raw=app.backend.rewrite_local(cfg,system,[('text',text)]+_pictures(refs),uuid.uuid4().hex[:8])
    (dest/(prefix+'repair_raw.txt')).write_text(raw,encoding='utf-8')
    from banana_mv.shoot_plan import validate_native_mv_format
    return validate_native_mv_format(normalize_mv_prompt(_text(raw),len(refs)),seg['seconds'],
        require_native=job['request'].get('h3_validation_version')==1)


def clip_storyboard(text):
    if not isinstance(text, str) or not text.strip() or len(text) > 12000:
        raise ValueError('請填入這一段的中文分鏡（最多 12000 字）。')
    text = text.strip()
    if not re.search(r'[\u3400-\u9fff]', text) or re.match(r'(?i)subject_definitions\s*:', text):
        raise ValueError('請貼中文逐鏡分鏡；英文 H3 提示詞請用進階欄位。')
    if len(re.findall(r'(?m)^\s*【\s*\d+:\d+\s*[-–—~～]\s*\d+:\d+[^】]*】', text)) > 1:
        raise ValueError('一次只能重配一段，請勿貼整片菜單。')
    return text


def prepare_clip_prompt(job_id, index, storyboard, take_id='original'):
    """Recompile one authored scene without modifying job state or dispatching H3."""
    storyboard = clip_storyboard(storyboard)
    if type(index) is not int:
        raise ValueError('請選擇要補拍的片段。')
    if not app.GPU_LOCK.acquire(blocking=False):
        raise ValueError('鐵板忙碌中，請等目前工作結束再配詞。')
    try:
        from banana_mv import film
        from banana_mv.film_continuity import motion_prefix, opening_render_frames, opens_with_cut, previous_clip_index
        from banana_mv.film_manual import protect_chain5_opening, protect_render_tail
        job = app.read_state(job_id)
        if not job.get('kitchen') or job.get('prompt_test') or job['request'].get('production') != 'film':
            raise ValueError('請選擇已拍過的鐵板燒片段。')
        cfg = app.backend.project_config(job['request'])
        require_idle(job, cfg)
        seg = copy.deepcopy(segment(job, index))
        if seg.get('status') != 'done':
            raise ValueError('這段還沒有可補拍的毛片。')
        take_source(job, index, take_id)
        directory = app.job_dir(job_id)
        originals = [app.backend.safe_child(directory, rel) for rel in job['sources']['images']]
        originals = film.segment_originals(job, seg, originals)
        if not all(path.is_file() for path in originals):
            raise ValueError('原片段的參考圖已遺失。')
        cut = opens_with_cut(job, seg)
        deferred = job['request'].get('mode') == 'chain' and previous_clip_index(seg) is not None and not cut
        seg.setdefault('director_plan', {})['event'] = storyboard
        seg['authored_clip_commission'] = True
        if cut:
            seg['opening_transition'] = 'cut'
        seg.pop('physical_continuity', None)
        with tempfile.TemporaryDirectory(prefix='banana-clip-prompt-') as tmp:
            if job['request'].get('teppan_h3_27b'):
                from film_v2 import teppan_h3
                try:
                    teppan_h3.agent.ensure_bonsai_warm()
                    prompt = film.write_prompt(cfg,job,seg,originals,dest=tmp,
                                               model_writer=teppan_h3.rewrite_bonsai,deferred_tail=deferred)
                finally:
                    teppan_h3._unload_verified()
            else:
                prompt = film.write_prompt(cfg,job,seg,originals,dest=tmp,deferred_tail=deferred)
        prefix = motion_prefix(job, seg)
        if prefix:
            prompt = protect_chain5_opening(prompt)
        prompt = protect_render_tail(prompt, seg['frames'], opening_render_frames(job, seg), prefix)
        return {'index':index,'base':take_id,'prompt':prompt}
    finally:
        app.GPU_LOCK.release()


def cascade_indices(job, index, revision):
    """Scope to the selected movie, never unrelated attempts or already superseded rows."""
    if not job.get('kitchen') or job.get('prompt_test') or job['request'].get('production') != 'film' or job['request'].get('mode') not in ('chain','chain5'):
        raise ValueError('此操作只用在有接續畫面的鐵板燒短片。')
    if revision is None or revision != job.get('selection_revision'):
        raise ValueError('選版已變更，請重新查看目前的毛片。')
    order = served_indices(job)
    if type(index) is not int or index not in order or str(index) not in job.get('pending_takes', {}):
        raise ValueError('請先選擇要當作起點的新版毛片。')
    later = order[order.index(index)+1:]
    if not later:
        raise ValueError('這是最後一段，後面沒有片段需要重拍。')
    if any(job['segments'][i].get('status') != 'done' for i in order):
        raise ValueError('先等採用的所有片段拍完。')
    return later


def bridge_neighbors(job,index):
    if not job.get('kitchen') or job.get('prompt_test') or job['request'].get('production') != 'film':
        raise ValueError('FL2VA 補拍僅支援鐵板燒短片。')
    order = served_indices(job)
    if index not in order or not 0 < order.index(index) < len(order)-1:
        raise ValueError('FL2VA 需要先採用帶有前、後兩段的完整版本。')
    position = order.index(index)
    bounds = (order[position-1], order[position+1])
    for i in bounds:
        if job['segments'][i].get('status') != 'done':
            raise ValueError('FL2VA 的前後兩段都要有完成的毛片。')
        take_source(job,i,job['segments'][i].get('selected_take','original'))
    return bounds


def build_bridge_workflow(graph, head, tail, prompt, width, height, rendered, delivered):
    """Switch native AV generation from Ref2VA to local FL2VA on this take only."""
    # FL2VA Picture tags identify the two boundary stills, not the original reference sheet.
    text = re.sub(r'<Picture\s+\d+>', 'the established character in the keyframe images', prompt)
    text = ('Continue between the supplied first and last keyframes. Match both composition and character identity. '
            'The keyframes are anchors, not extra scenes. Use only the commissioned dialogue and no subtitles.\n\n' + text)
    graph['bridge_head'] = {'class_type':'LoadImage','inputs':{'image':head}}
    graph['bridge_tail'] = {'class_type':'LoadImage','inputs':{'image':tail}}
    graph['7'] = {'class_type':'MiniMaxH3ImageToVideo','inputs':{
        'clip':['2',0],'vae':['3',0],'prompt':text,'width':width,'height':height,'length':rendered,
        'first_frame':['bridge_head',0],'last_frame':['bridge_tail',0]}}
    if rendered != delivered:
        # The official node anchors its last frame at the model grid endpoint. Also anchor
        # the same still at delivered-1 so the trim never discards the only ending guide.
        graph['bridge_delivery_tail'] = {'class_type':'MiniMaxH3AddGuide','inputs':{
            'positive':['7',0],'latent':['7',1],'vae':['3',0],'image':['bridge_tail',0],'frame_idx':delivered-1}}
        graph['9']['inputs']['conditioning'] = ['bridge_delivery_tail',0]
    return graph


def retake(job_id,indices,instructions=None,prompts=None,bases=None,storyboards=None,*,cascade=None,bridge=False):
    if cascade is None and (not isinstance(indices,list) or not indices):
        raise ValueError('請勾選至少一顆需要回爐的丹藥。')
    if not app.GPU_LOCK.acquire(blocking=False):raise ValueError('已有 MV 工作執行中，請先等它完成。')
    try:
        job=app.read_state(job_id);cfg=app.backend.project_config(job['request']);require_idle(job,cfg)
        if cascade is not None:
            start_index, revision = cascade
            indices = cascade_indices(job,start_index,revision)
        for i in indices:segment(job,i)
        if cascade is None:
            indices=sorted(set(indices))
        if type(bridge) is not bool or (bridge and (len(indices) != 1 or cascade is not None)):
            raise ValueError('FL2VA 一次只能鎖住一個中間片段。')
        bridge_bounds = bridge_neighbors(job,indices[0]) if bridge else None
        is_manual=bool(job['request'].get('manual_h3'))
        native=job['request'].get('production')=='film'
        notes=corrections(indices,instructions,30000 if is_manual else 3000)
        if prompts is not None and not native:
            raise ValueError('完整攝影咒覆寫僅供短片製作使用。')
        direct=corrections(indices,prompts,30000) if native else {}
        source_stories = corrections(indices, storyboards, 12000)
        if any(i not in direct for i in source_stories):
            raise ValueError('中文分鏡必須與審閱過的單段 H3 提示詞同時提交。')
        source_stories = {i: clip_storyboard(text) for i, text in source_stories.items()}
        if any(i in notes for i in direct):
            raise ValueError('同一段不能同時使用 AI 修改意見與完整攝影咒覆寫。')
        if bases is not None and (not native or not isinstance(bases,dict)
                                  or any(k not in {str(i) for i in indices} or not isinstance(v,str)
                                         for k,v in bases.items())):
            raise ValueError('攝影底稿版本僅能指定已勾選的短片片段。')
        base_choices={int(i):t for i,t in (bases or {}).items()}
        if native and direct:
            from banana_mv.film import normalize_prompt,validate_film_format
            for i,filming in direct.items():
                segment_data=segment(job,i)
                offset=int(job['request'].get('mode')=='chain' and i>0)
                normalized=normalize_prompt(filming,len(job.get('images_comfy',[]))+offset)
                direct[i]=validate_film_format(normalized,segment_data['seconds'],job['request']['sound_mode'])
        if notes and not is_manual:
            if not Path(cfg.get('guides',{}).get('ref','')).is_file():
                raise ValueError('局部修改需要本地 9B 與原生指南，請先完成 Colab 模型下載。')
            app.preflight(cfg,{'encoder':{'class_type':'CLIPLoader','inputs':{'clip_name':cfg['rewriter']['model']}},
                               'generate':{'class_type':'TextGenerate','inputs':{}}})
        for i in indices:
            seg=segment(job,i)
            if not app.valid_part(take_source(job,i),seg,job['size']):raise ValueError('選取段落缺少有效毛片，請先續跑完成。')
            saved=app.job_dir(job_id)/f'{i:02d}_prompt.txt'
            if not (seg.get('prompt') or saved.is_file()):raise ValueError('缺少原段落提示詞，無法保留劇本重拍。')
            if job['request']['mode'] in ('chain','chain5') and i>0:take_source(job,i-1)
            if i in base_choices:take_source(job,i,base_choices[i])
        originals,song,drive=app.project_inputs(job,cfg)
        app.restore_render_settings(job)
        first=segment(job,indices[0])
        graph=app.build_workflow(job['images_comfy'],'preflight.wav',*job['size'],first['model_frames'],'',
                                 job['seed'],**app.graph_options(job['request'],first['seconds'],first))
        app.preflight(cfg,graph)
        old_status=job['status'];batch=[]
        for i in indices:
            archive_original(job,i);seg=segment(job,i)
            seeds={t['seed'] for t in seg['takes']};seed=random.randrange(2**48)
            while seed in seeds:seed=random.randrange(2**48)
            disk_versions=[int(m[1]) for p in app.job_dir(job_id).glob(f'{i:02d}_*_v*.*')
                           if (m:=re.search(r'_v(\d+)\.',p.name))]
            version=max(disk_versions+[t.get('version',n) for n,t in enumerate(seg['takes'],1)])+1
            take={'id':uuid.uuid4().hex[:12],'version':version,'seed':seed,'created':time.time(),'status':'waiting'}
            take['base_take']=base_choices.get(i,job.get('pending_takes',{}).get(str(i),seg.get('selected_take','original')))
            take_source(job,i,take['base_take'])
            if i in notes:take['correction']=notes[i]
            if i in direct:take['prompt_override']=direct[i]
            if i in source_stories:take['storyboard']=source_stories[i]
            elif base_record := next((t for t in seg['takes'] if t['id'] == take['base_take']), None):
                if base_record.get('storyboard'):take['storyboard']=base_record['storyboard']
            if bridge_bounds is not None:
                take['bridge_bounds'] = [{'index':n,'take':job['segments'][n].get('selected_take','original')} for n in bridge_bounds]
            seg['takes'].append(take);batch.append((i,take))
        job.update(status='retaking',resumed=time.time(),retake={'indices':indices,'status':'running','completed':0,
                   'takes':{str(i):t['id'] for i,t in batch}})
        if cascade is not None:
            job['retake'].update(operation='cascade', from_index=start_index)
        app.CANCEL.discard(job_id);app.write_state(job)
        threading.Thread(target=retake_worker,args=(job,cfg,song,drive,batch,old_status,originals),daemon=True).start()
        return describe(job)
    except Exception:
        app.GPU_LOCK.release();raise


def served_indices(job):
    """鐵板燒整部片只由採用的那幾版組成；沒採用的試炒不進成片。"""
    if job.get('kitchen'):
        from banana_mv.film_kitchen import adopted
        return adopted(job)
    return list(range(len(job['segments'])))


def apply_takes(job,choices,song):
    """Build the new master before replacing any adopted clip; retain all old takes."""
    work=app.job_dir(job['id']);parts=[];prompts={};token=uuid.uuid4().hex[:12]
    for i in range(len(job['segments'])):
        if segment(job,i).get('status')=='done':archive_original(job,i)
    final=work/f'final_{token}_pending.mp4'
    order=served_indices(job)
    complete=bool(order) and all(job['segments'][i].get('status')=='done' for i in order)
    try:
        for i in order:
            seg=job['segments'][i]
            source=take_source(job,i,choices.get(i,'current'))
            if not app.valid_part(source,seg,job['size']):raise ValueError('毛片驗證失敗，保留原版。')
            chosen=choices.get(i,seg.get('selected_take','original'))
            saved=existing_file(job,i,chosen,'prompt.txt')
            if saved.is_file():prompts[i]=saved.read_text(encoding='utf-8')
            parts.append(source)
        master=None
        if complete:
            masters.preserve_current(job,work)
            app.assemble(parts,song,final,job['duration'],job['output_size'])
            master=masters.archive(job,work,final,'selection' if job.get('retake',{}).get('status')=='selecting' else 'retake',choices)
        with PREVIEW_LOCK:
            for i,take_id in choices.items():
                seg=segment(job,i);take=next(t for t in seg['takes'] if t['id']==take_id)
                seg.update(selected_take=take_id,render_seed=take['seed'])
                if i in prompts:seg['prompt']=prompts[i]
                # Missing-media recovery must refer to the selected render, not the old queue entry.
                seg.pop('prompt_id',None)
                if take.get('prompt_id'):seg['prompt_id']=take['prompt_id']
            if complete:
                final.replace(work/'final.mp4')
                job['current_master']=master['version']
                job['video']=f'/api/mv/file?id={job["id"]}&v={token}'
                job.pop('final_stale',None)
                job.pop('error',None);job.pop('error_stage',None)
                job.pop('resuming',None)
            else:
                job.pop('video',None);job['final_stale']=True
        if complete:
            try:app.export_finished_video(job,work/'final.mp4')
            except OSError as e:job['export_error']=f'成品已合成，但另存失敗：{e}；仍可下載。'
        return complete
    finally:
        final.unlink(missing_ok=True);final.with_suffix('.ffconcat').unlink(missing_ok=True)


def retake_worker(job,cfg,song,drive,batch,old_status,originals=None):
    from banana_mv.comfy import check_cancelled

    cfg = app.emergency_config(cfg, job['id'])
    work=app.job_dir(job['id']);choices={};temporary=[];current=None
    try:
        for i,take in batch:
            if job['id'] in app.CANCEL:raise RuntimeError('已停止回爐；完成的新版本已保留，尚未替換原版。')
            current=take;seg=segment(job,i);dest=work
            def output(name):return take_file(job,i,take['id'],name)
            base=take.get('base_take',seg.get('selected_take','original'))
            saved=existing_file(job,i,base,'prompt.txt')
            prompt=saved.read_text(encoding='utf-8') if saved.is_file() else (seg.get('prompt') or (work/f'{i:02d}_prompt.txt').read_text(encoding='utf-8'))
            take['status']='generating';job['retake']['current']=i;app.write_state(job)
            seg_originals=originals
            if originals is not None and job['request'].get('production')=='film':
                from banana_mv.film import segment_originals
                seg_originals=segment_originals(job,seg,originals)
            name=f'banana_retake_{job["id"]}_{take["id"]}.wav';inp=Path(cfg['comfy_input_dir'])
            native=job['request'].get('production')=='film'
            if not native:
                temporary.append(inp/name);app.audio_window(drive,inp/name,seg['start'],seg['model_frames']/app.FPS)
            first = None
            context_names = []
            prefix = 0
            cut = False
            model_frames = seg['model_frames']
            previous_index = i - 1 if i else None
            if native:
                from banana_mv.film_continuity import (
                    add_motion_guide, motion_prefix, opening_render_frames,
                    opens_with_cut, previous_clip_index, upload_motion_tail,
                )
                cut = opens_with_cut(job, seg)
                prefix = motion_prefix(job, seg)
                model_frames = opening_render_frames(job, seg)
                previous_index = previous_clip_index(seg)
            bridge_bounds = take.get('bridge_bounds')
            if bridge_bounds:
                from banana_mv.film_continuity import render_frames
                prefix = 0
                model_frames = render_frames(seg['frames'],prefix_frames=0)
            single_tail = not bridge_bounds and not cut and job['request']['mode'] == 'chain' and previous_index is not None
            if prefix or single_tail:
                previous = choices.get(previous_index, job.get('pending_takes', {}).get(str(previous_index), 'current'))
                source = take_source(job, previous_index, previous)
                take['previous_take'] = previous if previous != 'current' else segment(job,previous_index).get('selected_take','original')
            if prefix:
                context_names, receipt = upload_motion_tail(cfg,source,work/'motion_context',f'banana_motion_{job["id"]}_{take["id"]}')
                take['motion_context'] = receipt
            if single_tail:
                frame = output('opening.png')
                app.last_frame(source, frame)
                filename=f'banana_retake_{take["id"]}.png'
                if native:
                    first=app.backend.upload_comfy_image(cfg,filename,frame.read_bytes(),'image/png')
                else:
                    first=filename;temporary.append(inp/first);shutil.copyfile(frame,inp/first)
            base_record = next((row for row in seg.get('takes', []) if row['id'] == base), {})
            stale_opening = cut and (base_record.get('opening_transition') != 'cut' if base != 'original'
                                     else seg.get('opening_transition') != 'cut')
            if take.get('prompt_override'):
                take['base_prompt_sha256']=hashlib.sha256(prompt.encode()).hexdigest()
                prompt=take['prompt_override']
            elif stale_opening:
                from banana_mv.film import write_prompt
                take['status'] = 'rewriting'
                app.write_state(job)
                prompt = write_prompt(cfg, job, seg, seg_originals,
                                      correction=take.get('correction'), dest=dest,
                                      artifact_prefix=f'{i:02d}_v{take["version"]}_')
            elif take.get('correction'):
                take['status']='rewriting';app.write_state(job)
                take['base_prompt_sha256']=hashlib.sha256(prompt.encode()).hexdigest()
                prompt=repair_prompt(cfg,job,seg,prompt,take['correction'],seg_originals,frame if first else None,dest,prefix=f'{i:02d}_v{take["version"]}_')
            if bridge_bounds:
                # A Ref2VA base may have a prepended CHAIN5 note; FL2VA uses exact image endpoints instead.
                prompt = re.sub(r' CHAIN5_VISUAL_ONLY_LEAD_IN: For the first 0\.35 seconds,.*?mouth motion begin\.\n?', '', prompt, count=1)
            if native and prefix:
                from banana_mv.film_manual import protect_chain5_opening
                prompt=protect_chain5_opening(prompt)
            if native:
                from banana_mv.film_manual import protect_render_tail
                prompt=protect_render_tail(prompt,seg['frames'],model_frames,prefix or 0)
            if cut:
                take['opening_transition'] = 'cut'
            (output('prompt.txt')).write_text(prompt,encoding='utf-8')
            take['status']='generating';app.write_state(job)
            images, graph_prompt = job['images_comfy'], prompt
            if native and job.get('kitchen'):
                from banana_mv.film import kitchen_workflow_refs
                images, graph_prompt = kitchen_workflow_refs(job, seg, prompt, first, cfg)
            graph=app.build_workflow(images,None if native else name,*job['size'],model_frames,graph_prompt,take['seed'],first,
                                     **app.graph_options(job['request'],seg['seconds'],seg))
            if bridge_bounds:
                from banana_mv.core import command
                anchors = []
                for side, boundary in enumerate(bridge_bounds):
                    source = take_source(job,boundary['index'],boundary['take'])
                    still = work/f'{i:02d}_bridge_{take["id"]}_{side}.png'
                    if side == 0:
                        app.last_frame(source,still)
                    else:
                        command(['ffmpeg','-y','-v','error','-i',source,'-frames:v','1','-update','1',still])
                    data = still.read_bytes()
                    anchors.append(app.backend.upload_comfy_image(cfg,still.name,data,'image/png'))
                build_bridge_workflow(graph,*anchors,prompt,*job['size'],model_frames,seg['frames'])
            if context_names:add_motion_guide(graph,context_names,seg['frames'])
            graph['16']['inputs']['filename_prefix']=f'BananaMV/{job["id"]}/{i:02d}_v{take["version"]}'
            app.preflight(cfg,graph);(output('workflow.json')).write_text(json.dumps(graph,ensure_ascii=False,indent=2))
            take['prompt_id']=app.backend.queue_prompt(cfg,graph);app.write_state(job)
            entry=app.wait_generation(cfg,take['prompt_id'],job)
            # 生成已完成：就算這時剛好按了停爐，也先把算好的毛片存下來，迴圈開頭再停。
            app.backend.comfy_download(cfg,app.video_info(entry),output('raw.mp4'))
            if native:
                from banana_mv.film_media import trim_native
                if prefix:trim_native(output('raw.mp4'),output('part.mp4'),seg['frames'],prefix_frames=prefix)
                else:trim_native(output('raw.mp4'),output('part.mp4'),seg['frames'])
            else:app.trim_video(output('raw.mp4'),output('part.mp4'),seg['frames'])
            if not app.valid_part(output('part.mp4'),seg,job['size']):raise ValueError('回爐毛片影格或尺寸不符。')
            take['status']='ready';choices[i]=take['id'];job['retake']['completed']=len(choices);app.write_state(job)
        if job['id'] in app.CANCEL:raise RuntimeError('已停止回爐；完成的新版本已保留，尚未替換原版。')
        # Cascade candidates are selected for review only after every successor finished.
        # Do not replace the adopted videos or assemble the master here.
        if job['retake'].get('operation') == 'cascade':
            job.setdefault('pending_takes', {}).update({str(i):t for i,t in choices.items()})
            job['selection_revision'] = uuid.uuid4().hex
        job['status']=old_status
        job['retake']['status']='done'
    except Exception as e:
        status = 'cancelled' if isinstance(e, InterruptedError) or job['id'] in app.CANCEL else 'error'
        if current and current['status']!='ready':current.update(status=status,error=str(e))
        job['status']=old_status;job['retake'].update(status=status,error=str(e))
    finally:
        for _,take in batch:
            if take['status']=='waiting':take['status']='cancelled'
        for p in temporary:p.unlink(missing_ok=True)
        app.CANCEL.discard(job['id'])
        try:app.write_state(job)
        finally:app.GPU_LOCK.release()



def select_take(job_id,index,take_id):
    """Persist an audition choice only; never replace media or assemble here."""
    if not app.GPU_LOCK.acquire(blocking=False):raise ValueError('已有 MV 工作執行中，請先等它完成。')
    try:
        job=app.read_state(job_id);cfg=copy.deepcopy(app.backend.load_config());require_idle(job,cfg,False)
        seg=segment(job,index);source=take_source(job,index,take_id)
        if take_id=='current':raise ValueError('請選擇明確的丹藥版本。')
        if not app.valid_part(source,seg,job['size']):raise ValueError('此版本毛片無效，保留原版。')
        archive_original(job,index)
        pending=job.setdefault('pending_takes',{})
        if take_id==seg.get('selected_take','original'):pending.pop(str(index),None)
        else:pending[str(index)]=take_id
        job['selection_revision']=uuid.uuid4().hex
        app.write_state(job);return describe(job)
    finally:app.GPU_LOCK.release()


def condense(job_id,revision=None):
    """Explicitly commit all pending choices into one new complete MV."""
    if not app.GPU_LOCK.acquire(blocking=False):raise ValueError('已有 MV 工作執行中，請稍後凝丹。')
    try:
        job=app.read_state(job_id);cfg=copy.deepcopy(app.backend.load_config());require_idle(job,cfg,False)
        if revision is not None and revision!=job.get('selection_revision'):
            raise ValueError('選丹已有更新，請重新開啟專案核對後凝丹。')
        choices={int(i):t for i,t in job.get('pending_takes',{}).items()}
        if not choices:raise ValueError('請先選擇要採用的丹藥版本，再確認凝丹。')
        for i,t in choices.items():
            seg=segment(job,i)
            if not app.valid_part(take_source(job,i,t),seg,job['size']):raise ValueError('待採用毛片無效，請重新選丹。')
        if not all(job['segments'][i].get('status')=='done' and app.valid_part(take_source(job,i),job['segments'][i],job['size']) for i in served_indices(job)):
            raise ValueError('尚有未完成片段，請先續跑完成，再確認凝丹。')
        _,song,_=app.project_inputs(job,cfg);old_status=job['status']
        job.update(status='assembling',retake={'indices':sorted(choices),'status':'selecting','operation':'condense'},resumed=time.time())
        app.write_state(job)
        try:threading.Thread(target=selection_worker,args=(job,choices,song,old_status),daemon=True).start()
        except Exception:
            job['status']=old_status;app.write_state(job);raise
        return describe(job)
    except Exception:app.GPU_LOCK.release();raise


def selection_worker(job,choices,song,old_status):
    try:
        complete=apply_takes(job,choices,song)
        if not complete:raise ValueError('片段尚未齊全，保留待採用選擇。')
        job['pending_takes']={};job['selection_revision']=uuid.uuid4().hex
        job['status']='done';job['retake']['status']='done'
    except Exception as e:
        job['status']=old_status;job['retake'].update(status='error',error=str(e))
    finally:
        try:app.write_state(job)
        finally:app.GPU_LOCK.release()
