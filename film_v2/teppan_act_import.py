"""Import a user-authored ACT/SHOT script without a planning-model round trip."""
import math
import re

CLOCK = r'(?:(?:\d{1,2}:)?\d{1,2}:[0-5]\d(?:\.\d{1,3})?|\d{1,3}(?:\.\d{1,3})?)'
END = rf'(?:{CLOCK}|[?？])'
DASH = r'[-–—－~～至]'
RANGE = re.compile(rf'^[ \t]*({CLOCK})[ \t]*(?:s|秒)?[ \t]*{DASH}[ \t]*({END})[ \t]*(?:s|秒)?[ \t]*$', re.I)
ACT = re.compile(r'^[ \t]*(?:#{1,6}[ \t]+)?(?:【[ \t]*)?ACT[ \t]*0*(\d+)[ \t]*(?:[｜|:：][ \t]*)?([^\r\n】]*?)[ \t]*】?[ \t]*$', re.I | re.M)
SHOT = re.compile(r'^[ \t]*(?:#{1,6}[ \t]+)?(?:【[ \t]*)?SHOT[ \t]*0*(\d+)[ \t]*(?:[｜|:：][ \t]*)?([^\r\n】]*?)[ \t]*】?[ \t]*$', re.I | re.M)
SPEAKER = re.compile(r'^[ \t]*(S[1-8])(?=\W|$)', re.I)
SPOKEN = re.compile(r'(?:說|問|詢問|開口|答)[ \t]*[：:][ \t]*$')
QUOTE = re.compile(r'^「([^」]+)」[。！!？?]?$')

def _spoken(part):
    role = None
    waiting = None
    locked = []
    for line in (line.strip() for line in part.splitlines() if line.strip()):
        if waiting and (quote := QUOTE.fullmatch(line)):
            locked.append(dict(role=waiting, line=quote[1]))
        waiting = None
        explicit = SPEAKER.match(line)
        if explicit:
            role = explicit[1].upper()
        if direct := re.fullmatch(r'(S[1-8])[ \t]*[：:][ \t]*「([^」]+)」', line, re.I):
            locked.append(dict(role=direct[1].upper(), line=direct[2]))
        elif role and SPOKEN.search(line):
            waiting = role
    return locked


def _sec(value):
    if value in ('?', '？'):
        return None
    if ':' in value:
        from banana_mv.timed_slots import _seconds
        return _seconds(value)
    return float(value)

def _range(label):
    match = RANGE.fullmatch(label)
    if not match:
        raise ValueError('時間碼無法辨識：' + label[:80])
    return tuple(_sec(token) for token in match.groups())

def _stamp(value):
    mins, secs = divmod(round(value * 1000), 60000)
    whole, frac = divmod(secs, 1000)
    return f'{mins:02d}:{whole:02d}' + (f'.{frac:03d}'.rstrip('0') if frac else '')

def parse(story, cap, previous=()):
    rows = list(ACT.finditer(story))
    if not rows:
        raise ValueError('請從 ACT01 開始貼逐鏡稿。')
    if len(rows) + len(previous) > 34:
        raise ValueError('一桌最多 34 段。')
    cursor = previous[-1]['end'] if previous else 0
    windows, acts = [], []
    for index, row in enumerate(rows):
        no = len(previous) + index + 1
        if int(row[1]) != no:
            raise ValueError(f'這桌下一段應是 ACT{no:02d}；請從該段貼起，或把完整稿從 ACT01 貼上。')
        start, trailer = row.end(), (rows[index + 1].start() if index + 1 < len(rows) else len(story))
        body = story[start:trailer].strip()
        headings = list(SHOT.finditer(body))
        if not headings or len(headings) > 12:
            raise ValueError(f'ACT{no:02d} 請提供 1–12 個逐鏡 SHOT 標題。')
        payloads = [body[h.end():headings[i + 1].start() if i+1 < len(headings) else len(body)].strip()
                    for i, h in enumerate(headings)]
        if any(not part for part in payloads) or [int(h[1]) for h in headings] != list(range(1, len(headings)+1)):
            raise ValueError(f'ACT{no:02d} 的 SHOT 缺內容或編號未連續。')
        ranges = [_range(h[2]) if h[2] else None for h in headings]
        known = [r for r in ranges if r]
        first = known[0][0] if known else 0
        offset = cursor if cursor and first == cursor else 0
        valid_ends = [end-offset for _,end in known if end is not None]
        act_range = _range(row[2]) if row[2] else (cursor, None)
        a, b = act_range
        if a != cursor and a != 0:
            raise ValueError(f'ACT{no:02d} 與上一段不連續。')
        length = (b-a) if b is not None else (max(valid_ends) if valid_ends and ranges[-1] and ranges[-1][1] is not None else None)
        if length is None:
            weights = [max(1.35, 0.9 + sum(len(q) for q in re.findall(r'「([^」\n]+)」', text))/4.3)
                       for text in payloads]
            length = min(cap, max(5, math.ceil(sum(weights))))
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
            spoken = _spoken(part)
            shots.append({'action':part, 'camera':'依原稿的景別與運鏡，不另加鏡頭。',
                          'cut':f'{_stamp(left)}–{_stamp(right)}（段內）', 'spoken':spoken})
            prior = right
        end = cursor+length
        if end > 300:
            raise ValueError('全片最多 5 分鐘。')
        windows.append({'start':cursor,'end':end})
        ending = next((line.strip() for line in reversed(payloads[-1].splitlines()) if line.strip()), '')
        acts.append({'title':f'原稿 ACT{no:02d}', 'shots':shots, 'ending':ending[:360]})
        cursor = end
    return windows, acts
