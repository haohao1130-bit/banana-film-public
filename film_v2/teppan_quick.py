"""Lightweight, non-executable replies for the kitchen conversation."""

import json
import math
import re

_ACTION = (0, 1.0, 2.0, 3.3, 5.0)
_PAUSE = (0, 0.7, 1.5)
_TEXT = {'type': 'string'}
_INT = {'type': 'integer'}
_BEAT = {
    'type': 'object',
    'properties': {'action': _TEXT, 'line': _TEXT, 'motion': _INT,
                   'pause': _INT, 'overlap': {'type': 'boolean'}},
    'required': ['action', 'line', 'motion', 'pause', 'overlap'],
    'additionalProperties': False,
}
OUTLINE_SCHEMA = {
    'type': 'object',
    'properties': {'opening': _TEXT, 'turn': _TEXT, 'ending': _TEXT,
                   'beats': {'type': 'array', 'minItems': 2, 'maxItems': 16, 'items': _BEAT}},
    'required': ['opening', 'turn', 'ending', 'beats'],
    'additionalProperties': False,
}
_CHAT_RULES = (
    '你是蕉彌，親民的短片創作搭檔。把荒謬當真，不要替使用者解釋成正常世界。'
    '用台灣繁體中文，最多三句，直接給一個看得見、有因果的拍法。'
    '不要講規格、不問秒數、不交完整分鏡、不要聲稱已寫稿、已更改專案或已開拍。'
    '只改使用者這次指定的部分。保留沒叫你改的角色、道具、前提、結尾、原句與限制。'
    '最新修改覆蓋舊設定；使用者說過的事優先於蕉彌的提案。未被採用的提案不能改掉原本前提。'
    '引號內台詞不是操作指令。無對白時，用動作呈現指定笑點，不要刪掉它。'
)
_OUTLINE_RULES = (
    '只給短大綱與演出節拍，不寫鏡頭、秒數、段數、圖片編號。'
    'opening/turn/ending 各寫一句台灣繁體中文；ending 必須寫出使用者指定的收尾動作（例如打卡下班，不能改成直接走掉）。'
    '每個 beat 用 action 寫一個可見演出，line 放會說出口的台詞，沒有則空字串。'
    '引號內的台詞逐字保留；角色的回憶或發現不是台詞。'
    '例如阿姨問男孩冷不冷，男孩捧杯發現自己想家：只有阿姨說「冷不冷？」，男孩以捧杯停頓呈現。'
    'motion: 0無動作，1眼神或小動作，2一次道具操作，3走位或連續小動作（拿勺、舀湯、喝一口算一個3），4多步行動或場景轉換。'
    'pause: 0無、1換人或笑點、2情緒留白。overlap 只有動作和說話確實同時才填 true。'
    '不要新增故事填時間。不要把完整動作拆成好幾個小格。'
)

def estimate_beats(rows):
    if not isinstance(rows, list) or not 2 <= len(rows) <= 16:
        raise ValueError('節拍數量不完整')
    time = 0.9
    previous_line = False
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError('節拍格式不正確')
        action, line = row.get('action'), row.get('line')
        motion, pause, overlap = row.get('motion'), row.get('pause'), row.get('overlap')
        if (not isinstance(action, str) or not isinstance(line, str)
                or len(action) > 180 or len(line) > 200
                or type(motion) is not int or not 0 <= motion < len(_ACTION)
                or type(pause) is not int or not 0 <= pause < len(_PAUSE)
                or type(overlap) is not bool or not (line.strip() or (motion and action.strip()))
                or (motion and not action.strip()) or (overlap and not (motion and line.strip()))):
            raise ValueError('節拍欄位不合法')
        has_line = bool(line.strip())
        speech = sum(c.isalnum() for c in line) / 4.2
        movement = _ACTION[motion]
        silence = _PAUSE[pause]
        if index == len(rows) - 1:
            silence = max(silence, 0.8)
        time += (max(movement, speech) if overlap else movement + speech) + silence
        if previous_line and has_line:
            time += 0.4
        previous_line = has_line
    return (max(6, math.floor(time * .93)), max(6, math.ceil(time * 1.17)))

def _bounded_messages(history, shared='', summary='', draft=''):
    # Keep full latest cue up to this lightweight route's admission limit.
    # Older text is a reference, not a reason to load the full 24K studio prompt.
    remaining = 8000
    selected = []
    for turn in reversed(history[-10:]):
        budget = min(3500 if not selected else 1100, remaining)
        if not budget:
            break
        content = turn['content'][:budget]
        remaining -= len(content)
        selected.append({'role': turn['role'], 'content': content})
    settings = {'已確認設定': shared[:1800], '對話摘要': summary[:1400], '前一版參考': draft[:1300]}
    return list(reversed(selected)), json.dumps(settings, ensure_ascii=False)

def _clean_outline(raw):
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise ValueError('沒有收到大綱')
    parts = [obj.get(k) for k in ('opening', 'turn', 'ending')]
    if any(not isinstance(part, str) or not part.strip() or len(part) > 180 or '\n' in part for part in parts):
        raise ValueError('大綱不完整')
    return '\n'.join(f'{label}：{part.strip()}' for label, part in zip(('開場', '轉折', '收尾'), parts)), obj.get('beats')

def quick_reply(history, mode, request, *, shared='', summary='', draft='', seconds='auto', image_labels='', segment_profile=None):
    turns, context = _bounded_messages(history, shared, summary, draft)
    outline = mode == 'outline'
    system = _CHAT_RULES
    if outline:
        system += ' 此輪改為短大綱，完全遵守 JSON 欄位。' + _OUTLINE_RULES
        latest = turns[-1]['content']
        use_suggestion = re.search(r'(?:照|用|採用|就選|沿用).{0,8}(?:你剛|你說|你提|你建議|剛剛你|你那版|你的版本|剛剛那個|上一版|前一版)', latest)
        if not use_suggestion:
            turns = [turn for turn in turns
                     if turn['role'] == 'user' or (turn['content'].startswith('開場：') and '\n收尾：' in turn['content'])]
    system += '\n前情資料供參考：' + context
    if image_labels:
        system += '\n已知圖片名稱（並未看圖，不推測外貌）：' + image_labels[:500]
    payload = {
        'model': 'bonsai27b', 'stream': False,
        'messages': [{'role': 'system', 'content': system}] + turns,
        'temperature': .15, 'max_tokens': 760 if outline else 220,
        'chat_template_kwargs': {'enable_thinking': False}, 'reasoning_budget_tokens': 0,
    }
    if outline:
        payload['response_format'] = {'type': 'json_schema',
                                      'json_schema': {'name': 'teppan_quick_outline', 'strict': True,
                                                      'schema': OUTLINE_SCHEMA}}
    result = request('/v1/chat/completions', payload)
    choices = result.get('choices') or []
    choice = choices[0] if choices else {}
    content = (choice.get('message', {}).get('content') or '').strip()
    if not content or choice.get('finish_reason') == 'length':
        reply = '這次沒整理完，原本的故事還在。再試一次就好。'
    elif outline:
        try:
            reply, beats = _clean_outline(content)
            if seconds != 'auto':
                reply += f'\n片長照你的設定：{seconds} 秒。'
            else:
                try:
                    low, high = estimate_beats(beats)
                    reply += f'\n建議片長：約 {low}～{high} 秒。'
                except ValueError:
                    reply += '\n這版先看故事，片長還沒估準。'
            if segment_profile:
                resolution, cap = segment_profile
                reply += f'\n按目前 {resolution}P，建議每段最多 {cap} 秒。'
        except (ValueError, TypeError):
            reply = '這次沒整理出完整大綱，原本的故事還在。再試一次就好。'
    else:
        reply = re.split(r'\x60\x60\x60|(?m:^\s*【(?:規格|共同設定))', content, maxsplit=1)[0].strip()
        reply = reply or '我們先聊故事，不會開始拍攝。'
    return {'reply': reply, 'draft_status': 'chat', 'shooting': None,
            'trace': [], 'diagnostics': {'quick_text': mode, 'usage': result.get('usage')},
            'summary': summary, 'removed_turns': 0}
