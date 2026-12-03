"""Validated shooting settings for the live chat composer (no render side effects)."""
import re

ASPECTS = ('16:9', '9:16', '4:5', '1:1')
RESOLUTIONS = (480, 576, 720)
STEPS = (6, 8)
CAPS = (5, 6, 10, 15)  # 6 retained for older saved drafts
SOUND = ('auto', 'ambient', 'dialogue')
MODES = ('chain', 'chain5')
_CHAT_ONLY = re.compile(r'(?:先聊聊?(?=[，、。！；,\s]|$)|只(?:想)?聊|只討論|(?:不要|不用|不必|先不|別)(?:急著)?(?:寫稿|出稿|交稿|交分鏡|產生分鏡|寫分鏡))')
_DISMISS = re.compile(r'^(?:先|暫時)?(?:不要|不用|別|不必)[^，。；,;]{0,15}$')
_CLOCK = re.compile(r'^[ \t]*【(\d{1,2}):([0-5]\d)[ \t]*[-–—－~～至][ \t]*(\d{1,2}):([0-5]\d)】', re.M)
_HEADER = re.compile(r'^[ \t]*【[規规]格】[ \t]*[:：].*(?:\r?\n|$)', re.M)
_BLOCK = re.compile(r'^[ \t]*\x60{3}draft[ \t]*\r?\n([\s\S]*?)^[ \t]*\x60{3}[ \t]*(?=\r?$)', re.M | re.I)

def _int_field(value, allowed, label):
    if type(value) is not int or value not in allowed:
        raise ValueError(f'{label}只支援 ' + '／'.join(map(str, allowed)) + '。')
    return value

def _total(value):
    if value == 'auto':
        return value
    if type(value) is not int or not 5 <= value <= 300:
        raise ValueError('全片秒數需為 5–300 整秒。')
    return value

def _max_cap(resolution):
    return 10 if resolution == 720 else 15


def cap_for_width(aspect, width):
    from banana_mv.core import output_dimensions
    return _max_cap(min(output_dimensions(aspect, width)))

def _one(values, label):
    distinct = list(dict.fromkeys(values))
    if len(distinct) > 1:
        raise ValueError(f'這次同時提到多個{label}（' + '、'.join(map(str, distinct)) + '），你想選哪個？')
    return distinct[0] if distinct else None

def _timeline(total, cap):
    from film_v2.teppan_storyboard import timeline
    return [(row['start'], row['end']) for row in timeline(total, cap)]

def shooting_settings(selected, text, *, discussion=False):
    if not isinstance(selected, dict):
        raise ValueError('拍攝設定格式不正確。')
    resolution = _int_field(selected.get('resolution'), RESOLUTIONS, '解析度')
    steps = _int_field(selected.get('sampling_steps'), STEPS, '採樣步數')
    aspect, sound, mode = (selected.get(k) for k in ('aspect','sound_mode','mode'))
    if aspect not in ASPECTS or sound not in SOUND or mode not in MODES:
        raise ValueError('請確認拍攝設定裡的比例、聲音和接續方式。')
    total = _total(selected.get('seconds'))
    if 'segment_seconds' in selected:
        cap = _int_field(selected['segment_seconds'], CAPS, '每段上限')
    else:
        cap = _max_cap(resolution)
    current = dict(resolution=resolution, sampling_steps=steps, aspect=aspect, sound_mode=sound,
                   mode=mode, seconds=total, segment_seconds=cap)
    if selected.get('fixed_segment_seconds') == cap and cap in (5, 10, 15):
        current['fixed_segment_seconds'] = cap
    # Pasted scripts use the existing manual/KEEP path. Do not scrape prior
    # messages, dialogue, examples, comparisons or negated settings.
    prose = re.sub(r'「[^」]*」|『[^』]*』|“[^”]*”|"[^"]*"', ' ',text)
    chat_only = discussion or bool(_CHAT_ONLY.search(prose))
    if cap > _max_cap(resolution) and chat_only:
        cap = current['segment_seconds'] = _max_cap(resolution)
        current.pop('fixed_segment_seconds', None)
    if _CLOCK.search(text) or len(text) > 800 or chat_only:
        return current, chat_only
    fragments = [part.strip() for part in re.split(r'[，。；、,;\n]', text) if part.strip()]
    directive = not (text.rstrip().endswith(('?', '？')) or re.search(r'^(?:如果|假設|我在想|你覺得|想問|請問)', text))
    if not directive:
        return current, chat_only
    useful = '，'.join(part for part in fragments if not _DISMISS.match(part))
    caps = []
    cap_re = r'(?:每段(?:最多|上限|改成|改為)?\s*(\d+(?:\.\d+)?)\s*秒|(\d+(?:\.\d+)?)\s*秒\s*(?:一段|／段|/段))'
    caps = [float(a or b) for a,b in re.findall(cap_re, useful)]
    cap_candidate = _one(caps,'每段秒數')
    clip_text = re.sub(cap_re, '', useful)
    totals = re.findall(r'(?:全片|總共|總長|片長(?:為|要|改成)?|做成|改成|改為|拍)\s*(\d+(?:\.\d+)?)\s*秒',clip_text)
    total_candidate = _one([float(x) for x in totals],'全片秒數')
    res_candidate = _one([int(x) for x in re.findall(r'(?<![\w.])(\d{3,4})\s*[pP](?![A-Za-z0-9])',useful)],'解析度')
    aspect_values = re.findall(r'(?<!\d)(\d{1,2}):(\d{1,2})(?!\d)', useful)
    ratio = _one([a+':'+b for a,b in aspect_values if int(a)>0 and int(b)>0] + (['9:16'] if re.search(r'拍直的|直式|直屏',useful) else [])
                 + (['16:9'] if re.search(r'拍橫的|橫式|橫屏',useful) else []),'畫面比例')
    step_pattern = r'^(?:(?:請|幫我)\s*)?(?:(?:採樣步數|步數|採樣|設定為|用|改成|改為|調成)\s*[:：=]?\s*)?(\d+)\s*步(?:數)?(?:\s*(?:採樣|就好|即可|來做|交稿))?[！!]*$'
    step_values = [part.strip() for part in re.split(r'[，、;；]', useful)]
    compact = re.match(
        r'^(?:用|設|拍|改成)?[ \t]*(?:480|576|720)[pP][ \t]*(?:\d+(?:\.\d+)?[ \t]*秒[ \t]*)?(\d+)[ \t]*步(?:\b|$)',
        useful)
    if compact:
        step_values.append(compact[1]+' 步')
    step_candidate = _one([int(m[1]) for part in step_values if (m:=re.match(step_pattern,part))],'步數')
    if re.search(r'[^無不]有對白|加入對白|要有台詞',useful):
        current['sound_mode'] = 'dialogue'
    if re.search(r'只(?:留|要)環境音|無對白|沒有對白|不要對白|不要台詞|不加台詞',text):
        current['sound_mode'] = 'ambient'
    if '末五幀' in useful or '末5幀' in useful:
        current['mode'] = 'chain5'
    elif '首尾幀' in useful:
        current['mode'] = 'chain'
    if res_candidate is not None:
        current['resolution'] = _int_field(res_candidate,RESOLUTIONS,'解析度')
    if step_candidate is not None:
        current['sampling_steps'] = _int_field(step_candidate,STEPS,'採樣步數')
    if ratio is not None:
        if ratio not in ASPECTS:
            raise ValueError('畫面比例只支援 ' + '／'.join(ASPECTS) + '。')
        current['aspect'] = ratio
    if total_candidate is not None:
        current['seconds'] = _total(int(total_candidate) if total_candidate.is_integer() else total_candidate)
    if cap_candidate is not None:
        current['segment_seconds'] = _int_field(int(cap_candidate) if cap_candidate.is_integer() else cap_candidate,CAPS,'每段上限')
    elif 'segment_seconds' not in selected or current['resolution'] != resolution:
        current['segment_seconds'] = _max_cap(current['resolution'])
    if current['segment_seconds'] > _max_cap(current['resolution']):
        raise ValueError(f"{current['resolution']}P 每段最多 {_max_cap(current['resolution'])} 秒；要改分段上限，還是改解析度？")
    if selected.get('locked') and any(current[k] != selected[k] for k in ('resolution','sampling_steps','aspect','sound_mode','mode')):
        raise ValueError('這桌已開拍，比例、解析度、步數、聲音和接續方式不能改；要換規格請新開一桌。')
    if current['seconds'] != 'auto':
        _timeline(current['seconds'],current['segment_seconds'])
    if current.get('fixed_segment_seconds') and current['segment_seconds'] in (5, 10, 15):
        current['fixed_segment_seconds'] = current['segment_seconds']
        if current['seconds'] != 'auto' and current['seconds'] % current['segment_seconds']:
            raise ValueError(f"固定每段 {current['segment_seconds']} 秒時，全片需是它的倍數；不指定全長就依分鏡段數相乘。")
    return current, chat_only

def shooting_context(spec, chat_only, slots):
    total=spec['seconds']
    windows=_timeline(total,spec['segment_seconds']) if total!='auto' else []
    def clock(n): return f'{n//60:02d}:{n%60:02d}'
    return {
        '本輪類型': '只討論，禁止出稿區塊' if chat_only else '可依請求交稿，但不能自行開拍',
        '經驗證的拍攝規格': spec,
        '從程式取得的分段時間表': [f'【{clock(a)} - {clock(b)}】' for a,b in windows],
        '可引用圖片槽': ['@圖片'+str(i) for i,slot in enumerate(slots[:8],1) if slot],
        '可選比例': ASPECTS,'可選解析度':RESOLUTIONS,'可選採樣步數':STEPS,
        '分段上限選項': [v for v in CAPS if v <= _max_cap(spec['resolution'])],
        '規則': ('分段按故事或 ACT 表決定段數 N，每個 ACT 固定 ' + str(spec['fixed_segment_seconds']) +
                 ' 秒；全片是 N 乘以單段秒數，不可把每段秒數當成全片。ACT 標題用全片累計時間，不要重設為 00:00。'
                 if spec.get('fixed_segment_seconds') else
                 '不要另猜已選值、時間表、空圖槽。若總長為 auto，可提議片長；分段須連續且合乎上限。')
    }

def normalize_subshots(draft, expected):
    '''Keep the ACT boundaries. Treat bracketed timecodes inside ACTs as shots,
    not additional ACTs. Never discard or invent shot times.'''
    matches=list(_CLOCK.finditer(draft))
    passed=[]
    result=[]
    for match in matches:
        w=(int(match[1])*60+int(match[2]),int(match[3])*60+int(match[4]))
        if len(passed)<len(expected) and w==expected[len(passed)]:
            passed.append(w)
        elif passed and w!=passed[-1] and passed[-1][0] <= w[0] < w[1] <= passed[-1][1]:
            result.append(match.span())
        else:
            return draft
    if passed==expected:
        for start,end in reversed(result):
            part=draft[start:end]
            draft=draft[:start]+part.replace('【','[',1).replace('】',']',1)+draft[end:]
    return draft


def finalize_chat(reply,spec,chat_only,slots,source=''):
    """Never expose a model-invented render setting as executable state."""
    block=_BLOCK.search(reply)
    if chat_only:
        prose=reply[:block.start()].strip() if block else reply.split('\x60\x60\x60draft',1)[0].strip()
        return ('先聊，不出稿。你可以繼續問我鏡頭或故事。' if block or not prose or reply.strip()=='@KEEP_PROMPT' else prose), 'chat', None
    if not block:
        if '\x60\x60\x60draft' in reply or re.search(r'(?m)^\s*【(?:[規规]格|共同[設设]定|\d+:\d+)',reply):
            return '這次稿件沒有完整交付。原稿保留，請再試一次。', 'clarify', None
        if reply.strip()=='@KEEP_PROMPT':
            valid_paste = _CLOCK.search(source) or all(k+':' in source for k in (
                'subject_definitions','summary','retention_analysis','detailed_description','overall_soundscape','non_diegetic_music'))
            if not valid_paste:
                return '這次沒有收到完整可拍稿，原稿保留。','clarify',None
            return reply,'legacy_keep',None
        return reply,'chat',None
    draft=block[1].strip()
    draft=re.sub(r'^([ \t]*)【(共同|共用)[設设]定】',r'\1【\2設定】',draft,flags=re.M)
    if spec['seconds'] != 'auto':
        draft=normalize_subshots(draft,_timeline(spec['seconds'],spec['segment_seconds']))
    else:
        stamps = list(_CLOCK.finditer(draft))
        if stamps:
            total_hint = max(int(m[3])*60+int(m[4]) for m in stamps)
            try:
                draft=normalize_subshots(draft,_timeline(total_hint,spec['segment_seconds']))
            except ValueError:
                pass
    windows=[(int(a)*60+int(b),int(c)*60+int(d)) for a,b,c,d in _CLOCK.findall(draft)]
    total=windows[-1][1] if windows else 0
    selected=spec['seconds']
    cap=spec['segment_seconds']
    if not windows or (selected!='auto' and total!=selected) or not 5<=total<=300:
        return '這次分鏡時間沒有對上已選片長，原稿保留，請再試一次。', 'clarify', None
    try:
        if _timeline(total,cap)!=windows or (spec.get('fixed_segment_seconds') and total % cap):
            raise ValueError()
    except ValueError:
        return '這次分鏡的每段時間沒有對上分段設定，原稿保留，請再試一次。','clarify',None
    from film_v2.teppan_storyboard import _parse_authored_draft
    try:
        if not _parse_authored_draft(draft,[{'start':a,'end':b} for a,b in windows]):
            raise ValueError()
    except (ValueError, TypeError):
        return '這次分鏡缺少可拍的鏡頭內容，原稿保留。請再試一次。','clarify',None
    occupied={i for i,s in enumerate(slots[:8],1) if s}
    used={int(x) for x in re.findall(r'(?:[@＠]圖片\s*|<Picture\s+)(\d+)',draft,re.I)}
    if used-occupied:
        return '這次分鏡引用了尚未上傳的圖片，原稿保留。請先補圖或改用文字描述。','clarify',None
    canonical=f"【規格】：{spec['resolution']}p, {spec['aspect']}, {total}s ({cap}s/段), {spec['sampling_steps']} 步"
    draft=canonical+'\n'+_HEADER.sub('',draft).strip()
    safe_reply='這版分鏡已整理，可以先看稿。'+'\n\n\x60\x60\x60draft\n'+draft+'\n\x60\x60\x60'
    return safe_reply,'draft',{**spec, 'total_seconds':total}
