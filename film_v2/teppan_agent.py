"""Conversational, opinionated Bonsai 2.5 27B Director Agent for BANANAFILM (蕉彌鐵板燒)."""
import json
import re
import subprocess
import time
import urllib.request
from pathlib import Path

BONSAI_ROOT = Path(r'F:\AI\BANANABONSAI')
MODEL = 'Ternary-Bonsai-2.5-27B-PTQ1_0-mtp.gguf'
MMPROJ = 'Ternary-Bonsai-2.5-27B-mmproj-Q8_0.gguf'
PORT = 8297
BASE = f'http://127.0.0.1:{PORT}'
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

PRESETS_PATH = Path(r'F:\BANANAFILM\.studio\teppan_presets.json')
LIBRARY_PATH = Path(r'F:\BANANAFILM\library\library.json')

_PROC = None

CAMERA_STYLES = {
    'live_assault': {
        'title': 'LIVE ASSAULT V1.0 — 暴烈現場手持紀實攝影',
        'weapons': [
            'Crash push / recoil: 貼地或胸高衝向主體，主體前壓時反應式後撤',
            'Beat-synced impact shake: 重拍短促震動與急停回彈',
            'Low-angle arc: 20–28mm 膝高或貼地環繞',
            'Whip pan / inertial overshoot: 甩鏡接慣性偏移再回到主體',
            'Foreground wipe: 衣袖、道具、髮絲掠過鏡頭延續至下一鏡',
        ],
    },
    'teppan_food_macro': {
        'title': 'TEPPAN FOOD MACRO — 料理熱氣與食材微距',
        'weapons': [
            'Sizzle macro push-in: 50mm/85mm 貼近鐵板油花、蒸氣與火焰，捕捉食材落鍋瞬間',
            'Over-shoulder chef pass: 從主廚手腕與鍋鏟後方越肩帶出客人反應',
        ],
    },
    'comedy_timing': {
        'title': 'COMEDY TIMING — 喜劇節奏與吐槽反打',
        'weapons': [
            'Snap whip-pan reaction: 偷吃或出糗瞬間快速甩鏡到吐槽角色的死魚眼特寫',
            'Deadpan wide hold: 故意留 1 秒靜止全景讓荒謬動作自己發酵',
        ],
    },
    'quiet_drama': {
        'title': 'QUIET DRAMA — 克制敘事與呼吸感近景',
        'weapons': [
            'Slow breathing push-in: 50mm/85mm 緩慢推進捕捉眼神與情緒張力',
            'Rack focus reveal: 前後景焦點轉移揭示心理變化',
        ],
    },
}

LORA_LIBRARY = {
    'dance': {'name': 'Dance LoRA', 'range': [0.4, 0.9], 'use_for': '舞蹈律動'},
    'beat_sync': {'name': 'Beat Sync LoRA', 'range': [0.6, 1.4], 'use_for': '強重拍踩點同步'},
    'combat': {'name': 'H3_Combat_V2', 'range': [0.3, 0.8], 'use_for': '出拳搏擊', 'triggers': ['prfight2.', 'prfight2, prfin1.']},
    'fight_flow': {'name': 'Fight Flow V2', 'range': [0.4, 0.9], 'use_for': '連續武打套招', 'triggers': ['Unarmed combat interaction.', 'Melee weapon interaction.']},
    'repair': {'name': 'Motion Repair V2', 'range': [0.3, 0.7], 'use_for': '高速動作防崩壞', 'triggers': ['bunny_crisp_motion']},
}

KB_DIR = Path(r'F:\AI\BANANA_KB')
if (KB_DIR / 'camera_styles.json').is_file():
    try:
        CAMERA_STYLES.update(json.loads((KB_DIR / 'camera_styles.json').read_text(encoding='utf-8')))
    except Exception:
        pass
if (KB_DIR / 'lora_library.json').is_file():
    try:
        LORA_LIBRARY.update(json.loads((KB_DIR / 'lora_library.json').read_text(encoding='utf-8')))
    except Exception:
        pass


TOOLS = [
    {
        'type': 'function',
        'function': {
            'name': 'query_teppan_presets',
            'description': '翻查蕉彌鐵板燒歷史預設（例如 異世界食堂預設、發亮西索），取得角色物種鐵律與畫風設定。',
            'parameters': {'type': 'object', 'properties': {'keyword': {'type': 'string'}}, 'required': ['keyword']},
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'query_film_library',
            'description': '翻查 BANANAFILM 本地素材圖庫（library.json），找尋角色或場景圖片 ID 與標籤。',
            'parameters': {'type': 'object', 'properties': {'keyword': {'type': 'string'}}, 'required': ['keyword']},
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'query_camera_style',
            'description': '查詢攝影武器庫（live_assault / teppan_food_macro / comedy_timing / quiet_drama）。',
            'parameters': {'type': 'object', 'properties': {'style_name': {'type': 'string'}}, 'required': ['style_name']},
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'query_lora_library',
            'description': '查詢本地動作/舞蹈/武打 LoRA 與安全權重範圍。',
            'parameters': {'type': 'object', 'properties': {'category': {'type': 'string'}}, 'required': ['category']},
        },
    },
]


def _server_healthy():
    try:
        with OPENER.open(f'{BASE}/health', timeout=1.5) as r:
            return json.loads(r.read().decode('utf-8')).get('status') == 'ok'
    except Exception:
        return False


def ensure_bonsai_warm():
    """Start isolated PrismML Bonsai 27B server on 8297 if not already warm."""
    global _PROC
    if _server_healthy():
        return True
    prism = BONSAI_ROOT / 'bin' / 'llama-prism'
    exes = sorted(prism.glob('*/llama-server.exe'), reverse=True)
    if not exes:
        raise RuntimeError('找不到 PrismML llama-server.exe，請確認 F:\\AI\\BANANABONSAI 已安裝。')
    exe = exes[0]
    argv = [
        str(exe), '-m', str(BONSAI_ROOT / 'models' / MODEL),
        '--host', '127.0.0.1', '--port', str(PORT),
        '-ngl', '999', '-fa', 'on', '-c', '32768', '-np', '1',
        '--cache-type-k', 'q8_0', '--cache-type-v', 'q8_0',
        '--jinja', '--reasoning', 'off',
        '--mmproj', str(BONSAI_ROOT / 'models' / MMPROJ),
        '--spec-type', 'draft-mtp', '--spec-draft-n-max', '1', '--spec-draft-p-min', '0.1',
    ]
    _PROC = subprocess.Popen(argv, cwd=exe.parent, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        if _server_healthy():
            return True
        time.sleep(0.5)
    raise RuntimeError('Bonsai 27B 暖啟動逾時。')


def stop_bonsai():
    global _PROC
    if _PROC is not None and _PROC.poll() is None:
        _PROC.terminate()
        try:
            _PROC.wait(timeout=5)
        except Exception:
            _PROC.kill()
            _PROC.wait(timeout=5)
    _PROC = None


def run_tool(name, args):
    args = args if isinstance(args, dict) else {}
    if name == 'query_teppan_presets':
        kw = str(args.get('keyword', '')).strip().lower()
        if not PRESETS_PATH.is_file():
            return {'presets': []}
        rows = json.loads(PRESETS_PATH.read_text(encoding='utf-8'))
        matched = [
            {'id': r.get('id'), 'name': r.get('name'), 'shared': str(r.get('shared', ''))[:1800]}
            for r in rows if not kw or kw in str(r.get('name', '')).lower() or kw in str(r.get('shared', '')).lower()
        ]
        return {'presets': matched[:3]}
    if name == 'query_film_library':
        kw = str(args.get('keyword', '')).strip().lower()
        if not LIBRARY_PATH.is_file():
            return {'items': []}
        data = json.loads(LIBRARY_PATH.read_text(encoding='utf-8'))
        items = data if isinstance(data, list) else data.get('items', [])
        matched = [it for it in items if not kw or kw in json.dumps(it, ensure_ascii=False).lower()]
        return {'items': matched[:8]}
    if name == 'query_camera_style':
        key = str(args.get('style_name', 'all')).strip().lower()
        return CAMERA_STYLES if key == 'all' else CAMERA_STYLES.get(key, {'available': list(CAMERA_STYLES.keys())})
    if name == 'query_lora_library':
        return LORA_LIBRARY
    return {'error': f'未知工具 {name}'}


def _usable_kitchen_reply(choice):
    reply = (choice['message'].get('content') or '').strip()
    if choice.get('finish_reason') == 'length':
        return False, 'length'
    if not reply:
        return False, 'empty'
    if len(re.findall(r'^\s*```', reply, re.M)) % 2:
        return False, 'unclosed_fence'
    if reply.count('**') % 2 or re.search(r'(?:直接出完整稿|(?:完整|最終)分鏡稿[^`\n]{0,40}[：:]?\s*\*{0,2})$', reply):
        return False, 'incomplete_draft'
    lines = [re.sub(r'^[-*\s]+', '', line).strip() for line in reply.splitlines()]
    lines = [line for line in lines if len(line) >= 8]
    if len(lines) - len(set(lines)) >= 3:
        return False, 'repetitive_lines'
    return True, ''


CONTEXT_SOFT_LIMIT = 24000
REPLY_TOKENS = 1536
KITCHEN_REPLY_TOKENS = 4096


def _json_request(path, payload, timeout=120):
    req = urllib.request.Request(
        f'{BASE}{path}', data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
    )
    with OPENER.open(req, timeout=timeout) as response:
        return json.loads(response.read().decode('utf-8'))


def _token_count(messages, tools=()):
    # Include the serialized tool schemas and reserve space for chat-template wrappers.
    payload = json.dumps({'messages': messages, 'tools': tools}, ensure_ascii=False)
    return len(_json_request('/tokenize', {'content': payload}, timeout=30)['tokens']) + 256


def _summarize(history, summary):
    prompt = [{'role': 'system', 'content': (
        '請更新舊對話的繁體中文摘要。保留使用者的敘事意圖、否定指示（尤其先不要開拍）、'
        '未完成的要求與已決定的事，忽略客套話。不要把工具結果複製進摘要。'
    )}, {'role': 'user', 'content': json.dumps(
        {'先前摘要': summary, '新補入舊對話': history}, ensure_ascii=False)}]
    result = _json_request('/v1/chat/completions', {
        'model': 'bonsai27b', 'messages': prompt, 'max_tokens': 640,
        'temperature': 0.2, 'chat_template_kwargs': {'enable_thinking': False},
    })
    note = (result['choices'][0]['message'].get('content') or '').strip()
    if not note:
        raise RuntimeError('蕉彌沒有交回舊對話摘要，請重試。')
    return note


def chat(history, *, slots_summary='', seed=42, kitchen_setup=None, summary='', progress=lambda phase: None):
    """Multi-turn conversational director with playful banter and local tool calling."""
    reply_tokens = KITCHEN_REPLY_TOKENS if kitchen_setup is not None else REPLY_TOKENS
    progress('loading')
    ensure_bonsai_warm()
    progress('context')
    system = (
        '你是「蕉彌鐵板燒」的 27B 首席執行導演，個性有主見、幽默、愛跟老大（使用者）聊天抬槓！\n'
        '規則：\n'
        '1. 如果老大給的點子太乖、太普通或運鏡太無聊，你要敢吐槽並提出更狠、更有戲劇張力的鏡位或節奏方案跟老大抬槓討論，不要當唯唯諾諾的乖寶寶。\n'
        '2. 需要查角色鐵律、素材圖、攝影武器庫（如 LIVE ASSAULT V1.0）或 LoRA 時，主動呼叫工具去翻，不要瞎猜。\n'
        '3. 圖片編號固定為 @圖片1～@圖片8（目前桌上圖片：' + (slots_summary or '尚未指定') + '）。\n'
        '4. 當老大說可以準備開炒（或已經給出具體分鏡需求）時，除了回覆對話，也可以在回覆最後用 ```draft ... ``` 包出一份可直接貼進鐵板燒開炒的完整劇本（含 @圖片N 綁定與逐鏡設計）。'
    )
    if kitchen_setup is not None:
        system += (
            '\n你在原本的點單對話內工作。以下資料是使用者目前選的設定，依其內容規劃。'
            '\n' + kitchen_setup +
            '\n已確認的設定直接用在分鏡。固定道具維持原位，描寫角色如何繞行、借力或卡拍。'
            '不要反覆解釋設定、列同義版本或輸出自問自答。'
            '\n粗點子先回一份可拍的分鏡，後續要求則更新當前版本。'
            '\n每次交付或更新拍攝稿時，正文只寫 1～2 句精簡重點（60 字內，不條列解釋設定或畫風），接著立刻用獨立行 ```draft 和 ``` 包住完整稿。'
            '\n拍攝稿第一行固定寫「【規格】：480p, 9:16, 30s (15s/段), 8 步」這種格式；'
            '這行只是格式範例，數值填使用者確認的解析度、比例、總秒數、分段上限和步數。'
            '\n規格之後、第一個時間碼之前，固定寫獨立一行【共同設定】，下面列使用者明確指定的 @圖片N＝角色＝SN、固定場景與畫風。'
            '圖片已在桌上且使用者已指定身份時，使用該綁定，不用再搜尋同名素材。'
            '\n分段標題固定獨立成行，用全片的絕對時間，例如「【0:00 - 0:15】 — 開場」和「【0:15 - 0:30】 — 收尾」。'
            '從 0:00 開始、各段接續且不重疊，每段最多 15 秒，最後時間碼等於全片秒數。'
            '鏡頭、動作和聲音寫在對應段內；鏡頭時間不可超出本段，也不可用同樣格式另開分段標題。'
            '\n使用者指定的總長與每段上限分開記，調整劇情時保留既有規格，除非使用者要求更改。'
            '\n段落切點是接棒點。中間段最後一鏡停在可接續的動作與狀態，交代角色姿勢、移動方向及重要道具位置；'
            '下一段第一鏡從同一狀態接續。若轉身、落地、掀蓋等關鍵動作指定在下一段完成，前一段只能寫到切點當下。'
            '遵守作者指定的動作完成點與收尾點；未指定時，片尾效果只安排在全片最後，避免中間段擅自淡黑、切白、收音或做結尾定格。'
            '一般段內小動作照劇情自然完成，跨段的主動作才留給下一段接。'
            '\n分鏡預設在動作進行中切鏡。前鏡拍起勢或途中的關鍵瞬間，後鏡換景別或視角，從同一動作當下接住後半拍與反應。'
            '下一鏡繼承切點的姿勢、受力腳、移動方向與道具接觸點，動作時間持續向前。'
            '例如低機位拍靴尖踩住、身體剛開始轉，切側面近景接同一個轉身，最後用臉部特寫接眼神反應。'
            '只有需要讓觀眾讀清因果、保留表演節奏或等喜劇反應時，才有意識地用完整長鏡頭。'
            '\n最新訊息若本身就是完整提示詞，而且使用者沒有要求修改，只回 @KEEP_PROMPT。'
            '\n資訊詢問可以直接回答。你只交稿，開炒由畫面上的使用者操作觸發。'
        )
    original = list(history or [])
    recent = original.copy()
    removed = 0

    def base_messages():
        context = system
        if summary:
            context += '\n舊對話摘要（拍攝欄位以目前設定為準）：\n' + summary
        return [{'role': 'system', 'content': context}] + recent

    messages = base_messages()
    diagnostics = {
        'reply_tokens': reply_tokens,
        'context_soft_limit': CONTEXT_SOFT_LIMIT,
        'estimated_tokens_before_trim': _token_count(messages, TOOLS) if kitchen_setup is not None else None,
        'estimated_tokens_after_trim': None,
        'summary_batches': 0,
        'removed_turns': 0,
        'tool_calls_count': 0,
        'tool_results_chars': 0,
        'retried': False,
        'retry_reason': '',
        'finish_reason': None,
        'usage': None,
        'failure_category': '',
    }
    if kitchen_setup is not None:
        while _token_count(messages, TOOLS) + reply_tokens > CONTEXT_SOFT_LIMIT:
            if len(recent) <= 1:
                diagnostics['failure_category'] = 'tool_budget_exceeded'
                raise ValueError('這次的設定、拍攝稿與訊息已超過 27B 的 24K 工作預算。請縮短本次輸入。')
            # Keep the latest turns verbatim whenever they fit.
            available = len(recent) - (4 if len(recent) > 4 else 1)
            batch = recent[:min(available, 4)]
            while _token_count(batch) > CONTEXT_SOFT_LIMIT - 2048 and len(batch) > 1:
                batch.pop()
            if _token_count(batch) > CONTEXT_SOFT_LIMIT - 2048:
                diagnostics['failure_category'] = 'summary_failed'
                raise ValueError('單則舊訊息超過摘要預算。')
            summary = _summarize(batch, summary)
            diagnostics['summary_batches'] += 1
            removed += len(batch)
            recent = recent[len(batch):]
            messages = base_messages()
        diagnostics['estimated_tokens_after_trim'] = _token_count(messages, TOOLS)
        diagnostics['removed_turns'] = removed
    trace = []
    reply = ''
    retried = False
    for step in range(6 if kitchen_setup is not None else 5):
        payload = {
            'model': 'bonsai27b',
            'messages': messages,
            'stream': False,
            'max_tokens': reply_tokens,
            'temperature': 0.55 if kitchen_setup is not None else 0.85,
            'top_p': 0.95,
            'seed': seed + step,
            'cache_prompt': True,
            'tools': TOOLS,
            'tool_choice': 'auto',
            'chat_template_kwargs': {'enable_thinking': False},
        }
        if kitchen_setup is not None and _token_count(messages, TOOLS) + reply_tokens > CONTEXT_SOFT_LIMIT:
            diagnostics['failure_category'] = 'tool_budget_exceeded'
            raise ValueError('27B 的工具回覆超過本輪工作預算。')
        progress('thinking')
        data = _json_request('/v1/chat/completions', payload)
        if isinstance(data.get('usage'), dict):
            diagnostics['usage'] = {
                k: data['usage'][k] for k in ('prompt_tokens', 'completion_tokens', 'total_tokens')
                if k in data['usage']
            }
        choice = data['choices'][0]
        diagnostics['finish_reason'] = choice.get('finish_reason')
        msg = choice['message']
        tcs = msg.get('tool_calls') or []
        if not tcs:
            if kitchen_setup is not None:
                usable, reason = _usable_kitchen_reply(choice)
                if not usable:
                    if retried:
                        diagnostics['failure_category'] = 'output_hit_limit' if reason == 'length' else 'no_final_reply'
                        raise RuntimeError(f'蕉彌兩次都沒有交出完整回覆（{reason}），請重試。')
                    retried = True
                    diagnostics['retried'] = True
                    diagnostics['retry_reason'] = reason
                    messages = [{'role': 'system', 'content': messages[0]['content'] +
                                 '\n請直接交付一份精簡成稿。把已確認的條件當作既定事實，不重述、不自問自答。'}] + messages[1:]
                    continue
            reply = (msg.get('content') or '').strip()
            break
        progress('tools')
        messages.append(msg)
        for tc in tcs:
            fn = tc.get('function', {})
            tname = fn.get('name', '')
            try:
                targs = json.loads(fn.get('arguments', '{}')) if isinstance(fn.get('arguments'), str) else fn.get('arguments', {})
            except json.JSONDecodeError:
                targs = {}
            res = run_tool(tname, targs)
            if kitchen_setup is not None:
                if tname == 'query_film_library' and 'items' in res:
                    res = {'items': [{k: item[k] for k in ('id', 'name', 'label', 'tags') if k in item}
                                     for item in res['items'] if isinstance(item, dict)][:4]}
                candidate = json.dumps(res, ensure_ascii=False)
                # Search results are ephemeral. Only retain results that fit this turn.
                if _token_count(messages + [{'role': 'tool', 'content': candidate}], TOOLS) + reply_tokens + 256 > CONTEXT_SOFT_LIMIT:
                    res = {'error': '結果過長，請用更窄的關鍵字。'}
            serialized = json.dumps(res, ensure_ascii=False)
            diagnostics['tool_calls_count'] += 1
            diagnostics['tool_results_chars'] += len(serialized)
            trace.append({'tool': tname, 'args': targs})
            messages.append({
                'role': 'tool',
                'tool_call_id': tc.get('id', f'call_{step}'),
                'content': serialized,
            })
    if not reply:
        diagnostics['failure_category'] = 'no_final_reply'
        raise RuntimeError('蕉彌沒有交回回覆，請重試。')
    result = {'reply': reply, 'trace': trace, 'diagnostics': diagnostics}
    if kitchen_setup is not None:
        result.update(summary=summary, removed_turns=removed)
    return result


def kitchen_chat(body, progress=lambda phase: None):
    """Handle a turn in the existing kitchen composer."""
    history = body.get('history')
    if not isinstance(history, list) or not history:
        raise ValueError('缺少有效的點單內容。')
    for turn in history:
        if (not isinstance(turn, dict) or turn.get('role') not in ('user', 'assistant')
                or not isinstance(turn.get('content'), str)):
            raise ValueError('點單紀錄格式不正確。')
    if history[-1]['role'] != 'user' or len(history[-1]['content']) > 30000:
        raise ValueError('單次點單最多 30000 字。')
    current = [{'role': turn['role'], 'content': turn['content']} for turn in history]
    setup = json.dumps({
        '共同設定': str(body.get('shared', '')),
        '預載組合': str(body.get('preset', ''))[:200],
        '畫面比例': str(body.get('aspect', '')),
        '目前秒數': str(body.get('seconds', 'auto'))[:20],
        '當前待開炒稿': str(body.get('draft', '')),
    }, ensure_ascii=False)
    return chat(current, slots_summary=str(body.get('slots_summary', ''))[:1200], kitchen_setup=setup,
                summary=str(body.get('summary', ''))[:12000], progress=progress)
