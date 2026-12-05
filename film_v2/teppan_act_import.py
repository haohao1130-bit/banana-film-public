"""Import a user-authored ACT/SHOT script without a planning-model round trip."""
import math
import re

CLOCK = r'(?:(?:\d{1,2}:)?\d{1,2}:[0-5]\d(?:\.\d{1,3})?|\d{1,3}(?:\.\d{1,3})?)'
END = rf'(?:{CLOCK}|[?？])'
DASH = r'[-–—－~～至]'
RANGE = re.compile(rf'^[ \t]*({CLOCK})[ \t]*(?:s|秒)?[ \t]*{DASH}[ \t]*({END})[ \t]*(?:s|秒)?[ \t]*$', re.I)
ACT = re.compile(r'^[ \t]*(?:#{1,6}[ \t]+)?(?:【[ \t]*)?ACT[ \t]*0*(\d+)[ \t]*(?:[｜|:：][ \t]*)?([^\r\n】]*?)[ \t]*】?[ \t]*$', re.I | re.M)
SHOT = re.compile(r'^[ \t]*(?:#{1,6}[ \t]+)?(?:【[ \t]*)?(?:SHOT|鏡頭|镜头)[ \t]*0*(\d+)[ \t]*(?:[｜|:：][ \t]*)?([^\r\n】]*?)[ \t]*】?[ \t]*$', re.I | re.M)
# Story drafts also commonly use a Chinese scene hierarchy: six named
# chapters containing consecutively numbered filming segments.
PART = re.compile(rf'^[ \t]*(?:#{{1,6}}[ \t]+)?(?:【[ \t]*)?(?:片段|分段|第)[ \t]*0*(\d+)[ \t]*(?:段[ \t]*)?(?:[（(｜|:：][ \t]*)({CLOCK}[ \t]*(?:s|秒)?[ \t]*{DASH}[ \t]*{CLOCK}[ \t]*(?:s|秒)?)[ \t]*[）)】]*[ \t]*(?:[：:｜|][ \t]*([^\r\n]+))?[ \t]*$', re.I | re.M)
# Alternate GPT layout: 【ACT01｜title】, followed by a standalone
# clock row (or the clock after the closing bracket on the same line).
TITLED_ACT = re.compile(
    rf'^[ \t]*(?:#{{1,6}}[ \t]+)?(?:【[ \t]*)?ACT[ \t]*(\d+)[ \t]*[｜|:：][ \t]*([^\r\n】]+)'
    rf'(?:】[ \t]*(?:\r?\n[ \t]*)?|[ \t]*\r?\n[ \t]*)'
    rf'({CLOCK}[ \t]*(?:s|秒)?[ \t]*{DASH}[ \t]*{CLOCK}[ \t]*(?:s|秒)?)[ \t]*\r?$',
    re.I | re.M,
)
BARE_SHOT = re.compile(rf'^[ \t]*(?:【[ \t]*)?({CLOCK}[ \t]*(?:s|秒)?[ \t]*{DASH}[ \t]*{END}[ \t]*(?:s|秒)?)[ \t]*】?[ \t]*\r?$', re.I | re.M)
SCRIPT_TAIL = re.compile(r'^[ \t]*【(?:全片\s*(?:AI\s*)?(?:影片)?生成(?:限制|規則)|本集核心精神)】[ \t]*$', re.I | re.M)
DIVIDER = re.compile(r'^[ \t]*(?:[━─═—-]{3,}|\*{3,})[ \t]*$', re.M)
CHAPTER = re.compile(r'^[ \t]*(?:#{1,6}[ \t]+)?第[一二三四五六七八九十百\d]+幕[^\r\n]*$', re.M)

def script_rows(story):
    titled = {row.start(): row for row in TITLED_ACT.finditer(story)}
    return [titled.get(row.start(), row) for row in ACT.finditer(story)] or list(PART.finditer(story))

def _part_body(text):
    chapter = CHAPTER.search(text)
    if chapter:
        text = text[:chapter.start()]
    return re.sub(r'\n[ \t]*(?:-{3,}|\*{3,})[ \t]*$', '', text.strip()).strip()

SPEAKER = re.compile(r'^[ \t]*(S[1-8])(?=\W|$)', re.I)
SPOKEN = re.compile(r'(?:說|問|詢問|開口|答)[ \t]*[：:][ \t]*$')
QUOTE = re.compile(r'^「([^」]+)」[。！!？?]?$')

_PERSON = r'[\u3400-\u9fff・·]{2,12}'
_NAMED_CUE = re.compile(
    rf'^(?:[-*•]\s*)?(?P<name>{_PERSON})\s*(?:[（(](?P<delivery>[^）)\n]{{1,32}})[）)])?'
    r'\s*[：:]\s*(?:「(?P<line>[^」]+)」[。！!？?]?|(?P<plain>[^「」]+))?$')
_METADATA = re.compile(r'畫面|場景|音效|音樂|配樂|環境音|運鏡|鏡頭|動作|銜接|旁白|說明|對白|台詞|字幕|時間|轉場|特效')
_DELIVERY = re.compile(r'聲|語氣|說|問|喊|哭|笑|呢喃|哽咽|口吻|耳語|低語')
_FIXED_CAST = re.compile(r'(?m)^[ \t]*【固定角色設定】[ \t]*[：:]?')


def import_setup(intro):
    """Keep fixed cast after title/runtime and before the first scene heading."""
    first_chapter = CHAPTER.search(intro)
    intro = intro[:first_chapter.start()] if first_chapter else intro
    intro = intro.strip()
    if re.match(r'^【(?:共同設定|共用設定)】', intro):
        return intro
    match = _FIXED_CAST.search(intro)
    return intro[match.start():].strip() if match else ''


def _cast_names(shared):
    # Collect exact labels only. A slash-separated alias remains a separate
    # source label and is never silently linked to another picture or role.
    return set(re.findall(
        rf'(?m)^[ \t]*(?:[-*•]|\d+[.、）)]|[①-⑳])?[ \t]*(?:S[1-8]\s*[=＝：:]?\s*)?'
        rf'(?:【)?({_PERSON})(?:】|[ \t]*[：:（(=＝]|[ \t]*$)', shared))


def _spoken(part, names=()):
    role = None
    waiting = None
    dialogue_block = False
    locked = []
    audio = re.compile(r'^\s*Audio\s*[：:]\s*\[\s*((?:S[1-8]|NPC\d+))\s*[｜|][^\]]*\]\s*「([^」]+)」', re.I | re.M)
    for match in audio.finditer(part):
        entry = dict(role=match[1].upper(), line=match[2])
        if entry not in locked:
            locked.append(entry)
    for line in (line.strip() for line in part.splitlines() if line.strip()):
        if waiting and (quote := QUOTE.fullmatch(line)):
            locked.append(dict(waiting, line=quote[1]))
        waiting = None
        explicit = SPEAKER.match(line)
        if explicit:
            role = {'role': explicit[1].upper()}
        if direct := re.fullmatch(r'(S[1-8]|NPC\d+)(?:\s*[（(][^）)\n]+[）)])?\s*[：:]\s*「([^」]+)」', line, re.I):
            locked.append(dict(role=direct[1].upper(), line=direct[2]))
            continue
        if re.fullmatch(r'(?:台詞|對白)[：:]', line):
            dialogue_block = True
            continue
        named = _NAMED_CUE.fullmatch(line)
        delivery_cue = named and _DELIVERY.search(named['delivery'] or '')
        if (named and not _METADATA.search(named['name']) and (named['name'] in names or delivery_cue)
                and (not named['plain'] or delivery_cue or dialogue_block)):
            role = {'name': named['name'], 'delivery': named['delivery'] or ''}
            spoken = named['line'] or (named['plain'] or '').strip()
            if spoken:
                locked.append(dict(role, line=spoken))
            else:
                waiting = role
            continue
        dialogue_block = False
        if SPOKEN.search(line):
            # Prefer a unique, explicitly named speaker in the local speech
            # clause. Pronoun-only cues can reuse the immediately known actor.
            local = re.split(r'[，,。；;]', line)[-1]
            nearby = [name for name in names if local.startswith(name)]
            if len(nearby) == 1:
                role = {'name': nearby[0], 'delivery': local[len(nearby[0]):].rstrip('：:')}
            elif nearby or not (explicit or re.match(r'^(?:他|她|它)(?!們)', local)):
                if not explicit:
                    role = None
            waiting = role
        elif not QUOTE.fullmatch(line) and not explicit:
            role = None
    return locked


def _sec(value):
    if value in ('?', '？'):
        return None
    if ':' in value:
        from banana_mv.timed_slots import _seconds
        return _seconds(value)
    return float(value)

def _shot_label(label):
    label = label.strip()
    if label.startswith(('(', '（')) and label.endswith((')', '）')):
        return label[1:-1].strip()
    return label


def _range(label):
    match = RANGE.fullmatch(label)
    if not match:
        raise ValueError('時間碼無法辨識：' + label[:80])
    return tuple(_sec(token) for token in match.groups())

def _stamp(value):
    mins, secs = divmod(round(value * 1000), 60000)
    whole, frac = divmod(secs, 1000)
    return f'{mins:02d}:{whole:02d}' + (f'.{frac:03d}'.rstrip('0') if frac else '')

def parse(story, cap, previous=(), default_length=None, shared_setup=''):
    if trailer := SCRIPT_TAIL.search(story):
        story = story[:trailer.start()]
    rows = script_rows(story)
    if not rows and any(RANGE.fullmatch(_shot_label(shot[2])) for shot in SHOT.finditer(story)):
        # Standalone timed shots form one ACT. Its window comes from their original clock.
        story = 'ACT01\n' + story
        rows = script_rows(story)
    names = _cast_names(shared_setup)
    chinese = bool(rows and rows[0].re is PART)
    if not rows:
        raise ValueError('請從 ACT01 開始貼逐鏡稿。')
    if len(rows) + len(previous) > 60:
        raise ValueError('一桌最多 60 段、全片最多 5 分鐘。')
    cursor = previous[-1]['end'] if previous else 0
    windows, acts = [], []
    for index, row in enumerate(rows):
        no = len(previous) + index + 1
        if int(row[1]) != no:
            raise ValueError(f'這桌下一段應是 ACT{no:02d}；請從該段貼起，或把完整稿從 ACT01 貼上。')
        start, trailer = row.end(), (rows[index + 1].start() if index + 1 < len(rows) else len(story))
        body = DIVIDER.sub('', story[start:trailer]).strip()
        if chinese:
            body = _part_body(body)
        headings = list(SHOT.finditer(body))
        numbered = bool(headings)
        if not numbered:
            headings = list(BARE_SHOT.finditer(body))
        if not body or len(headings) > 12:
            raise ValueError(f'ACT{no:02d} 缺少劇情，或超過 12 個鏡頭。')
        payloads = [body[h.end():headings[i + 1].start() if i+1 < len(headings) else len(body)].strip()
                    for i, h in enumerate(headings)]
        if any(not part for part in payloads) or (numbered and [int(h[1]) for h in headings] != list(range(1, len(headings)+1))):
            raise ValueError(f'ACT{no:02d} 的 SHOT 缺內容或編號未連續。')
        if headings:
            intro = body[:headings[0].start()].strip()
            if intro:
                payloads[0] = intro + '\n\n' + payloads[0]
        else:
            payloads = [body]
        time_group = 2 if numbered else 1
        ranges = [_range(_shot_label(h[time_group])) if h[time_group] else None for h in headings] or [None]
        known = [r for r in ranges if r]
        first = known[0][0] if known else 0
        offset = cursor if cursor and first == cursor else 0
        valid_ends = [end-offset for _,end in known if end is not None]
        label = row[3] if row.re is TITLED_ACT else row[2]
        title = row[2] if row.re is TITLED_ACT else row[3] if chinese else None
        if label and row.re is ACT and not RANGE.fullmatch(label) and not re.match(r'\d', label.strip()):
            title, label = label, None
        act_range = _range(label) if label else (cursor, None)
        a, b = act_range
        if a != cursor and (chinese or a != 0):
            raise ValueError(f'ACT{no:02d} 與上一段不連續。')
        length = (b-a) if b is not None else (max(valid_ends) if valid_ends and ranges[-1] and ranges[-1][1] is not None else None)
        if length is None:
            weights = [max(1.35, 0.9 + sum(len(q) for q in re.findall(r'「([^」\n]+)」', text))/4.3)
                       for text in payloads]
            length = default_length or min(cap, max(5, math.ceil(sum(weights))))
        if not float(length).is_integer() or not (5 <= length <= cap):
            raise ValueError(f'ACT{no:02d} 是 {length:g} 秒；目前解析度每段最多 {cap} 秒，請保留完整 ACT 再調整設定。')
        length = int(length)
        fixed = [None if r is None else (r[0]-offset, None if r[1] is None else r[1]-offset) for r in ranges]
        shots, prior = [], 0
        for i, (r, part) in enumerate(zip(fixed, payloads)):
            next_anchor = next(((j, f[0]) for j,f in enumerate(fixed[i+1:], i+1) if f is not None), (len(fixed), length))
            j, bound = next_anchor
            left = r[0] if r else prior
            right = r[1] if r and r[1] is not None else round(left+(bound-left)/(j-i), 3)
            if not prior <= left < right <= length or right > bound or (r is None and bound <= left):
                raise ValueError(f'ACT{no:02d} SHOT {i+1:02d} 時間重疊、倒退或超出段尾。')
            spoken = _spoken(part, names)
            shots.append({'action':part, 'camera':'依原稿的景別與運鏡，不另加鏡頭。',
                          'cut':f'{_stamp(left)}–{_stamp(right)}（段內）', 'spoken':spoken})
            prior = right
        end = cursor+length
        if end > 300:
            raise ValueError('全片最多 5 分鐘。')
        windows.append({'start':cursor,'end':end})
        ending_hint = re.search(r'^[ \t]*(?:段尾接續|銜接)[：:]\s*([^\r\n]+(?:\r?\n[^\r\n]+)*)', payloads[-1], re.M)
        ending = (' '.join(ending_hint[1].split()) if ending_hint else
                  next((line.strip() for line in reversed(payloads[-1].splitlines()) if line.strip()), ''))
        acts.append({'title':title.strip() if title else f'原稿 ACT{no:02d}', 'shots':shots, 'ending':ending[:360],
                     **({'script_only': True} if not headings else {})})
        cursor = end
    return windows, acts
