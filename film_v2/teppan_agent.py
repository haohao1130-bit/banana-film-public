"""Conversational, opinionated Bonsai 2.5 27B Director Agent for BANANAFILM (蕉彌鐵板燒)."""
import json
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


def chat(history, *, slots_summary='', seed=42):
    """Multi-turn conversational director with playful banter and local tool calling."""
    ensure_bonsai_warm()
    system = (
        '你是「蕉彌鐵板燒」的 27B 首席執行導演，個性有主見、幽默、愛跟老大（使用者）聊天抬槓！\n'
        '規則：\n'
        '1. 如果老大給的點子太乖、太普通或運鏡太無聊，你要敢吐槽並提出更狠、更有戲劇張力的鏡位或節奏方案跟老大抬槓討論，不要當唯唯諾諾的乖寶寶。\n'
        '2. 需要查角色鐵律、素材圖、攝影武器庫（如 LIVE ASSAULT V1.0）或 LoRA 時，主動呼叫工具去翻，不要瞎猜。\n'
        '3. 圖片編號固定為 @圖片1～@圖片8（目前桌上圖片：' + (slots_summary or '尚未指定') + '）。\n'
        '4. 當老大說可以準備開炒（或已經給出具體分鏡需求）時，除了回覆對話，也可以在回覆最後用 ```draft ... ``` 包出一份可直接貼進鐵板燒開炒的完整劇本（含 @圖片N 綁定與逐鏡設計）。'
    )
    messages = [{'role': 'system', 'content': system}] + list(history or [])
    trace = []
    reply = ''
    for step in range(5):
        payload = {
            'model': 'bonsai27b',
            'messages': messages,
            'stream': False,
            'max_tokens': 1536,
            'temperature': 0.85,
            'top_p': 0.95,
            'seed': seed + step,
            'cache_prompt': True,
            'tools': TOOLS,
            'tool_choice': 'auto',
            'chat_template_kwargs': {'enable_thinking': False},
        }
        req = urllib.request.Request(
            f'{BASE}/v1/chat/completions',
            data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
            headers={'Content-Type': 'application/json'},
        )
        with OPENER.open(req, timeout=120) as resp:
            data = json.loads(resp.read().decode('utf-8'))
        msg = data['choices'][0]['message']
        tcs = msg.get('tool_calls') or []
        if not tcs:
            reply = (msg.get('content') or '').strip()
            break
        messages.append(msg)
        for tc in tcs:
            fn = tc.get('function', {})
            tname = fn.get('name', '')
            try:
                targs = json.loads(fn.get('arguments', '{}')) if isinstance(fn.get('arguments'), str) else fn.get('arguments', {})
            except json.JSONDecodeError:
                targs = {}
            res = run_tool(tname, targs)
            trace.append({'tool': tname, 'args': targs})
            messages.append({
                'role': 'tool',
                'tool_call_id': tc.get('id', f'call_{step}'),
                'content': json.dumps(res, ensure_ascii=False),
            })
    return {'reply': reply, 'trace': trace}
