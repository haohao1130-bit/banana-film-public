"""Bounded, per-ACT costume and prop state independent of chat history."""
import json
import re

MARKER = '場記交接：'
KEY = re.compile(r'[A-Za-z][A-Za-z0-9 _.-]{0,47}\Z')
PRINTABLE = re.compile(r'[ -~]{1,150}\Z')
MAX_ITEMS = 16
NOTEBOOK_RULE = (
    '場記獨立於劇情摘要。用簡潔英文記可見服裝／道具（最多16件，只記已確定、對後續有影響的物件）。'
    '每筆只記一件，使用不隨持有人或位置改變的短英文物件鍵名（如 Red coat、Black sleeveless top、Silver glove）；'
    '每個 value 是獨立的物件快照，只描述自己的穿戴者／手別或位置，不引用另一個物件做疊穿或附屬狀態。'
    '正例：Hisoka wears the black sleeveless top. / Hisoka wears the red coat. / The chair stands at stage left. '
    '錯例：黑上衣在紅外套底下、椅背上掛著紅外套（這兩句會讓同一件外套有兩處狀態）。'
    '外套一律只在 Red coat 那一筆記錄：The red coat hangs on the stage-left chair back. '
    '物件換位置、轉手、脫下或拿走只改同一 key 的 value；明寫人物、穿戴處／左或右手、所在位置，'
    '絕不以空值表示物件消失。後續未變一律沿用；只輸出本段實際完成的變更，不重演已完成動作，'
    '也不把試拍、備選點子或下一段動作存成事實。'
)


def normalize(value):
    if not isinstance(value, dict) or len(value) > MAX_ITEMS:
        raise ValueError('場記欄位需為有限的物件狀態表。')
    result = {}
    for key, state in value.items():
        if not isinstance(key, str) or not isinstance(state, str):
            raise ValueError('場記的物件與狀態須為英文文字。')
        key, state = ' '.join(key.lower().split()), ' '.join(state.split())
        if not KEY.fullmatch(key) or not PRINTABLE.fullmatch(state) or any(c in state for c in '<>[]'):
            raise ValueError('場記請用短英文物件名稱與狀態，不可含提示詞標記。')
        result[key] = state
    return result


def entry(incoming, changes):
    start, changes = normalize(incoming), normalize(changes)
    changes = {key: value for key, value in changes.items() if start.get(key) != value}
    return {'start': start, 'changes': changes, 'end': normalize({**start, **changes})}


def payload(event):
    rows = [line[len(MARKER):].strip() for line in event.splitlines() if line.startswith(MARKER)]
    if not rows:
        return None
    if len(rows) != 1:
        raise ValueError('分鏡內有多筆場記交接。')
    state = json.loads(rows[0])
    return entry(state['start'], state['changes'])


def assign_segments(segments, rows):
    if not isinstance(rows, list) or len(rows) != len(segments):
        raise ValueError('場記頁數與分鏡段數不同。')
    for seg, raw in zip(segments, rows):
        if raw is not None:
            if not isinstance(raw, dict):
                raise ValueError('場記頁格式不正確。')
            seg['physical_continuity'] = entry(raw.get('start'), raw.get('changes'))


def opening_text(note):
    return 'Opening continuity: ' + ' '.join(note['start'].values())


def ending_text(note):
    return 'Changed by the ending: ' + ' '.join(note['changes'].values())


def imprint(prompt, note):
    """Keep the approved facts even if the H3 translator drops an off-focus item."""
    if not note or not (note['start'] or note['changes']):
        return prompt
    header = re.search(r'^[ \t]*detailed_description[ \t]*:[ \t]*$', prompt, re.M | re.I)
    if not header:
        return prompt   # Let the native format validator reject it.
    # Prevent native reference boilerplate from undoing a checked wardrobe change.
    head = re.sub(r'\bappearance and costume exactly as in\b', 'identity matches',
                  prompt[:header.start()], flags=re.I)
    lines = [opening_text(note)] if note['start'] else []
    if note['changes']:
        lines.append(ending_text(note))
    return head + prompt[header.start():header.end()] + '\n' + '\n'.join(lines) + prompt[header.end():]
