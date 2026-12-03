"""Conversational, vision-enabled Bonsai 2.5 27B Director Agent for BANANAFILM (蕉彌鐵板燒)."""
import base64
import io
import json
import re
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

from banana_mv.shooting_rules import MOTION_COVERAGE_ZH, TRADITIONAL_CHINESE

BONSAI_ROOT = Path(r'F:\AI\BANANABONSAI')
MODEL = 'Ternary-Bonsai-2.5-27B-PTQ1_0-mtp.gguf'
MMPROJ = 'Ternary-Bonsai-2.5-27B-mmproj-Q8_0.gguf'
PORT = 8297
BASE = f'http://127.0.0.1:{PORT}'
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

PRESETS_PATH = Path(r'F:\BANANAFILM\.studio\teppan_presets.json')
LIBRARY_PATH = Path(r'F:\BANANAFILM\library\library.json')

_PROC = None
_WARM_MODE = None

CAMERA_STYLES = {
    'wing_chun_wuxia': {
        'title': 'WING CHUN & WUXIA — 詠春中線實戰與風雲武俠攝影',
        'use_for': '詠春對練, 功夫, 中國武術, 聽橋黐手, 寸勁, 古剎武道場, 風起雲湧對決',
        'core_philosophy': (
            '拒絕套招體操與無效對拳！詠春核心在於「守中用中、聽橋化勁、連消帶打、短橋寸勁」。'
            '每鏡寫出具體手橋接觸（攤手、膀手、伏手、拍手、日字衝拳）、二字箝羊馬與轉馬卸力，'
            '並讓狂風、落葉、雲霧與角色寬袍袖口、流蘇、佛珠、髮絲產生真實物理慣性。'
        ),
        'weapons': [
            'Centerline bridge macro (50mm/85mm): 近拍雙手橋接觸瞬間（攤手卸力、膀手翻轉、拍手封門），袖口與腕珠震顫，切在變招半途',
            'Low-stance ground sweep (18–24mm): 貼地滑軌仰拍沉馬與轉馬移步，鞋底踏碎落葉激起漩渦塵霧，展現風雲湧動氣勢',
            'Chain-punch reactive track (28–35mm): 踏步切入中線連環日字衝拳，攝影機隨防守者高速後撤捕捉連消帶打的肘腕交錯',
            'One-inch punch shockwave (24mm -> 85mm cut): 寸勁發力前凝滯蓄力，擊發剎那短促震鏡，狂風與衣袍流蘇向後猛烈掀飛',
            'Over-shoulder parry whip: 從進攻者肩後貼近衝拳軌跡，對方側身轉馬膀手化開的同時快速甩鏡接反擊眼神特寫',
        ],
    },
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
    'teppan_culinary': {
        'title': 'TEPPAN & CULINARY — 料理熱氣與食材微距',
        'weapons': [
            'Sizzle macro push-in: 50mm/85mm 貼近油花、蒸氣與火焰，捕捉食材落鍋瞬間',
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


# Combine machine-local presets with the common framing rule at load time.
CAMERA_STYLES = {
    key: dict(style, motion_coverage=MOTION_COVERAGE_ZH)
    for key, style in CAMERA_STYLES.items() if isinstance(style, dict)
}


TOOLS = [
    {
        'type': 'function',
        'function': {
            'name': 'query_teppan_presets',
            'description': '翻查歷史預設（例如 異世界食堂預設、發亮西索），取得角色物種鐵律與畫風設定。',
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
            'description': '查詢專業攝影武器庫（wing_chun_wuxia / live_assault / concert_festival / teppan_culinary / comedy_timing / action_chase / dance_stage / quiet_drama / all）。',
            'parameters': {
                'type': 'object',
                'properties': {'style_name': {'type': 'string', 'enum': sorted(set(CAMERA_STYLES.keys()) | {'all'})}},
                'required': ['style_name'],
            },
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

THINKING_RULE = (
    'THINKING: 先在思考中簡短確認：(1) 提示圖角色的真實外貌、服裝細節與配件；'
    '(2) 契合主題與服裝的實景空間與天氣光影；(3) 每段起承轉合的具體動作力學、運鏡焦段與切點接棒。'
    '不要在思考裡預寫整篇草稿，想清楚後直接輸出精煉定稿。'
)
BUDGET_MESSAGE = '\n\nThinking budget reached. Stop analysing and output the complete response now.\n'


def _port_in_use(port=PORT):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(('127.0.0.1', port)) == 0


def _server_healthy():
    try:
        with OPENER.open(f'{BASE}/health', timeout=1.5) as r:
            return json.loads(r.read().decode('utf-8')).get('status') == 'ok'
    except Exception:
        return False


def ensure_bonsai_warm():
    """Start isolated PrismML Bonsai 27B server on 8297 with reasoning + vision enabled."""
    global _PROC, _WARM_MODE
    if _server_healthy():
        if _WARM_MODE == 'reasoning_on_v2':
            return True
        # An older --reasoning off server is still occupying 8297: replace it cleanly.
        stop_bonsai()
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
        '--jinja', '--reasoning', 'on', '--reasoning-budget', '2048',
        '--mmproj', str(BONSAI_ROOT / 'models' / MMPROJ),
        '--spec-type', 'draft-mtp', '--spec-draft-n-max', '1', '--spec-draft-p-min', '0.1',
    ]
    _PROC = subprocess.Popen(argv, cwd=exe.parent, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(80):
        if _server_healthy():
            _WARM_MODE = 'reasoning_on_v2'
            return True
        time.sleep(0.5)
    raise RuntimeError('Bonsai 27B 暖啟動逾時。')


def stop_bonsai():
    """Cleanly terminate Bonsai 27B and verify port 8297 is freed before ComfyUI/9B runs."""
    global _PROC, _WARM_MODE
    if _PROC is not None and _PROC.poll() is None:
        _PROC.terminate()
        try:
            _PROC.wait(timeout=5)
        except Exception:
            _PROC.kill()
            _PROC.wait(timeout=5)
    _PROC = None
    _WARM_MODE = None
    if _port_in_use(PORT):
        try:
            out = subprocess.check_output(['netstat', '-ano', '-p', 'TCP'], text=True, timeout=4)
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 5 and parts[1].endswith(f':{PORT}') and parts[3] == 'LISTENING':
                    pid = int(parts[4])
                    if pid > 0:
                        subprocess.run(['taskkill', '/PID', str(pid), '/F'],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        except Exception:
            pass
    deadline = time.monotonic() + 8
    while _port_in_use(PORT) and time.monotonic() < deadline:
        time.sleep(0.25)


def encode_image_data_url(path, max_side=768):
    """Resize reference image for mmproj vision inspection without wasting context tokens."""
    from PIL import Image
    with Image.open(path) as img:
        rgb = img.convert('RGB')
        w, h = rgb.size
        if max(w, h) > max_side:
            scale = max_side / float(max(w, h))
            rgb = rgb.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, format='JPEG', quality=88)
    return 'data:image/jpeg;base64,' + base64.b64encode(buf.getvalue()).decode('ascii')


def resolve_slot_images(image_slots=None, local_paths=None):
    """Return [(slot_number_1_based, data_url), ...] for connected reference images."""
    items = []
    if isinstance(local_paths, list):
        for idx, p in enumerate(local_paths[:8], 1):
            if p and Path(p).is_file():
                try:
                    items.append((idx, encode_image_data_url(Path(p))))
                except Exception:
                    pass
        if items:
            return items
    if not isinstance(image_slots, list):
        return items
    try:
        from banana_mv import teppan_presets
    except Exception:
        return items
    for idx, aid in enumerate(image_slots[:8], 1):
        if not aid or not isinstance(aid, str):
            continue
        try:
            _, path = teppan_presets.image_asset(aid)
            if Path(path).is_file():
                items.append((idx, encode_image_data_url(Path(path))))
        except Exception:
            continue
    return items


def auto_matched_style_guide(text):
    """Deterministically surface matching cinematography weapons so 27B never misses domain craft."""
    src = (text or '').lower()
    picked = []
    if any(k in src for k in ('詠春', '武打', '功夫', '對練', '過招', '拳', '武俠', 'wing chun', 'kung fu')):
        if 'wing_chun_wuxia' in CAMERA_STYLES:
            picked.append(CAMERA_STYLES['wing_chun_wuxia'])
    if any(k in src for k in ('搖滾', '金屬', '樂團', '鼓手', '吉他', '暴烈', 'live assault')):
        if 'live_assault' in CAMERA_STYLES:
            picked.append(CAMERA_STYLES['live_assault'])
    if any(k in src for k in ('演唱會', '舞台', '合唱', 'concert')):
        if 'concert_festival' in CAMERA_STYLES:
            picked.append(CAMERA_STYLES['concert_festival'])
    if any(k in src for k in ('舞', 'dance', 'waacking', 'hip hop', 'shuffle')):
        if 'dance_stage' in CAMERA_STYLES:
            picked.append(CAMERA_STYLES['dance_stage'])
    if any(k in src for k in ('料理', '美食', '鐵板', '居酒屋', '食堂', '炒', '烤')):
        if 'teppan_culinary' in CAMERA_STYLES:
            picked.append(CAMERA_STYLES['teppan_culinary'])
    if any(k in src for k in ('搞笑', '喜劇', '吐槽', '偷吃')):
        if 'comedy_timing' in CAMERA_STYLES:
            picked.append(CAMERA_STYLES['comedy_timing'])
    if not picked:
        return ''
    return '\n【自動掛載專業攝影武器庫】：\n' + json.dumps(picked[:2], ensure_ascii=False)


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
    lines = [line for line in lines if len(line) >= 12]
    if len(lines) - len(set(lines)) >= 3:
        return False, 'repetitive_lines'
    return True, ''


CONTEXT_SOFT_LIMIT = 24000
REPLY_TOKENS = 1536
KITCHEN_REPLY_TOKENS = 4096
THINKING_BUDGET = 1280


def _json_request(path, payload, timeout=180):
    req = urllib.request.Request(
        f'{BASE}{path}', data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
    )
    with OPENER.open(req, timeout=timeout) as response:
        return json.loads(response.read().decode('utf-8'))


def _strip_images_for_tokenize(messages):
    cleaned = []
    for m in messages:
        content = m.get('content')
        if isinstance(content, list):
            text_parts = [p.get('text', '') for p in content if isinstance(p, dict) and p.get('type') == 'text']
            img_count = sum(1 for p in content if isinstance(p, dict) and p.get('type') == 'image_url')
            cleaned.append({**m, 'content': '\n'.join(text_parts) + (' [IMAGE]' * (img_count * 180))})
        else:
            cleaned.append(m)
    return cleaned


def _token_count(messages, tools=()):
    payload = json.dumps({'messages': _strip_images_for_tokenize(messages), 'tools': tools}, ensure_ascii=False)
    return len(_json_request('/tokenize', {'content': payload}, timeout=30)['tokens']) + 256


def _summarize(history, summary):
    prompt = [{'role': 'system', 'content': (
        '請更新舊對話的繁體中文摘要。保留使用者的敘事意圖、角色圖片綁定、鎖定秒數規格、否定指示（尤其先不要開拍）、'
        '未完成的要求與已決定的事，忽略客套話。不要把工具結果複製進摘要。'
    )}, {'role': 'user', 'content': json.dumps(
        {'先前摘要': summary, '新補入舊對話': history}, ensure_ascii=False)}]
    result = _json_request('/v1/chat/completions', {
        'model': 'bonsai27b', 'messages': prompt, 'max_tokens': 640,
        'temperature': 0.2, 'chat_template_kwargs': {'enable_thinking': False},
        'reasoning_budget_tokens': 0,
    })
    note = (result['choices'][0]['message'].get('content') or '').strip()
    if not note:
        raise RuntimeError('蕉彌沒有交回舊對話摘要，請重試。')
    return note


def _attach_vision_to_messages(messages, slot_images):
    if not slot_images:
        return messages
    result = [dict(m) for m in messages]
    for idx in range(len(result) - 1, -1, -1):
        if result[idx].get('role') == 'user' and isinstance(result[idx].get('content'), str):
            parts = [{'type': 'text', 'text': '【桌上真實參考圖（請仔細觀察角色外貌、服裝刺繡、髮型配飾與神態，嚴禁憑名字瞎猜）】：'}]
            for slot_num, data_url in slot_images:
                parts.append({'type': 'text', 'text': f'@圖片{slot_num}：'})
                parts.append({'type': 'image_url', 'image_url': {'url': data_url}})
            parts.append({'type': 'text', 'text': result[idx]['content']})
            result[idx]['content'] = parts
            break
    return result


def chat(history, *, slots_summary='', seed=42, kitchen_setup=None, summary='',
         slot_images=None, progress=lambda phase: None):
    """Multi-turn vision + thinking film director with local KB tool calling."""
    reply_tokens = KITCHEN_REPLY_TOKENS if kitchen_setup is not None else REPLY_TOKENS
    progress('loading')
    ensure_bonsai_warm()
    progress('context')
    last_user_text = next((m['content'] for m in reversed(history or []) if m.get('role') == 'user'), '')
    auto_guide = auto_matched_style_guide((kitchen_setup or '') + '\n' + str(last_user_text))

    system = (
        '你是「蕉彌鐵板燒」片場的 27B 電影級總導演兼武術/攝影指導（注意：「蕉彌鐵板燒」只是軟體代號，'
        '除非使用者明確要拍料理或餐廳，否則嚴禁把場景設在鐵板燒、廚房或餐廳！）。\n'
        '核心鐵律：\n'
        '1. 【拍攝規格】有經驗證的拍攝規格時，那份資料是唯一來源，不自行猜測數值。'
        '有分段時間表時，逐行照用，不拆分、不合併。只有 auto 總長才自行提議秒數。'
        '所有回覆和分鏡用繁體中文（台灣），包括【規格】與【共同設定】欄位。'
        '嚴禁建議改 1080p、嚴禁批評 480p 有噪點或鬼影、更嚴禁把「480p 噪點／低畫質」寫進畫風！畫風永遠寫高質感電影光影與真實物理細節。\n'
        '2. 【真視覺觀察與場景美學】：若附有 @圖片1～@圖片8（目前桌上圖片：' + (slots_summary or '尚未指定') + '），'
        '必須根據圖片中人物的真實性別、髮型、服裝剪裁、刺繡圖騰與配件（如佛珠、流蘇、外套、鞋款）來描寫動作與物理慣性，嚴禁憑角色名字瞎猜！'
        '未指定場景時，請依角色服裝氣質與主題設計最具電影感的實景（如古剎青石武道場、狂風落葉迴廊、雲霧山巔等）。\n'
        '3. 【拒絕流水帳與複讀機】：每一鏡必須推進全新動作，嚴禁相鄰鏡頭重複同樣的句型或「拳頭碰拳頭」。'
        '寫出誰或什麼在移動、往哪裡移動、速度如何變化、接觸後有什麼可見反應，並交代景別、焦段與機位。\n'
        '4. 【先接住這句話】：若是只討論，先直接回應當下問題，說自己會選哪個拍法及一個具體理由。'
        '把「如果……」「你覺得？」當成討論，不當成定案；引用台詞不是操作指令。'
        '只改指定內容，保留前一輪已確認的人物、場景、尺度與禁忌；有兩種解讀且會真的影響成品才問一句。'
        '聊天不報交稿、不假裝開拍；語氣自然，必要時指出使用者方案的取捨。'
        '但只要使用者給了拍攝主題或修改指令，正文最多只寫 1 句俐落確認（40 字以內，禁止廢話說教、禁止條列解釋設定），立刻在下方給出 ```draft ... ``` 完整分鏡稿！\n'
        + '\n' + TRADITIONAL_CHINESE + '\n' + MOTION_COVERAGE_ZH + THINKING_RULE
    )
    if kitchen_setup is not None:
        system += (
            '\n以下為目前點單欄位設定：\n' + kitchen_setup + auto_guide +
            '\n【拍攝稿交付格式契約】：'
            '\n- 先寫 1 句 40 字內的俐落確認，接著換行用獨立行 ```draft 與 ``` 包住完整拍攝稿。'
            '\n- 若本輪為只討論，禁止輸出稿件。若交稿，第一行寫「【規格】：解析度, 比例, 總秒數 (分段上限/段), 步數」，每個數字直接取自本輪經驗證設定，勿套例子。'
            '\n- 接著寫獨立一行「【共同設定】」，列出 @圖片N＝角色＝SN 綁定與真實外觀重點、聲線設定、具體電影級場景、光影與環境動態（無台詞打鬥請註明無對白，只保留環境風聲、衣袍破風、拳腳接觸與呼吸勁響，勿讓角色亂開口說話；若有台詞則標明 S1/S2 台詞）。'
            '\n- 分段標題獨立成行，用全片絕對時間，例如「【0:00 - 0:10】 — 起勢：山風欲來」、「【0:10 - 0:20】 — 聽橋：連消帶打」、「【0:20 - 0:30】 — 破陣：寸勁定乾坤」。從 0:00 開始連續不重疊，最後等於全片總秒數。'
            '\n- 每段內安排 3～4 個精準鏡頭，每鏡寫明段內時間、焦段機位運動、角色或物件的具體位移與互動因果、服裝配件與風塵光影物理反應，並在動作進行中切鏡（Match-on-Action），中間段段尾停在未完成的動勢交棒給下一段第一鏡無縫接續！'
            '\n- 最新訊息若本身已是完整提示詞且未要求修改，只回 @KEEP_PROMPT。'
        )
    original = list(history or [])
    recent = original.copy()
    removed = 0

    def base_messages():
        context = system
        if summary:
            context += '\n舊對話摘要（拍攝欄位以目前設定為準）：\n' + summary
        return _attach_vision_to_messages([{'role': 'system', 'content': context}] + recent, slot_images)

    messages = base_messages()
    diagnostics = {
        'reply_tokens': reply_tokens,
        'context_soft_limit': CONTEXT_SOFT_LIMIT,
        'vision_images': len(slot_images or ()),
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
        use_thinking = not retried
        budget = THINKING_BUDGET if use_thinking else 0
        payload = {
            'model': 'bonsai27b',
            'messages': messages,
            'stream': False,
            'max_tokens': reply_tokens,
            'temperature': 0.85 if use_thinking else 0.55,
            'top_p': 0.95,
            'min_p': 0.05,
            'seed': seed + step,
            'cache_prompt': True,
            'tools': TOOLS,
            'tool_choice': 'auto',
            'chat_template_kwargs': {'enable_thinking': use_thinking},
            'reasoning_budget_tokens': budget,
        }
        if budget > 0:
            payload['reasoning_budget_message'] = BUDGET_MESSAGE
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
                    messages = [{'role': 'system', 'content': (
                        messages[0]['content'] + '\n請直接交付一份完整精簡成稿（務必以獨立行 ```draft 與 ``` 包住完整分鏡），不重述設定。'
                    )}] + messages[1:]
                    continue
            reply = (msg.get('content') or '').strip()
            break
        progress('tools')
        # Strip reasoning_content when appending assistant tool-call turn to avoid bloating history
        assistant_turn = {'role': 'assistant', 'content': msg.get('content') or '', 'tool_calls': tcs}
        messages.append(assistant_turn)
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
    slot_images = resolve_slot_images(body.get('image_slots'), body.get('_local_image_paths'))
    shot = None
    chat_only = False
    raw_slots = body.get('image_slots')
    slots = raw_slots if isinstance(raw_slots, list) else []
    context = {}
    if 'shooting' in body:
        from film_v2.teppan_specs import shooting_settings, shooting_context
        try:
            shot, chat_only = shooting_settings(body['shooting'], current[-1]['content'],
                                                discussion=body.get('turn_mode') == 'discussion')
            context = shooting_context(shot, chat_only, slots)
        except ValueError as error:
            return {'reply': str(error), 'draft_status': 'clarify', 'shooting': None,
                    'trace': [], 'diagnostics': {'setting_conflict': True}}
    mode = body.get('turn_mode')
    if mode in ('outline', 'quick_chat') and len(current[-1]['content']) <= 3500:
        from film_v2.teppan_quick import quick_reply
        progress('loading')
        ensure_bonsai_warm()
        progress('thinking')
        return quick_reply(current, mode, _json_request, shared=str(body.get('shared', '')),
                           summary=str(body.get('summary', '')), draft=str(body.get('draft', '')),
                           seconds=shot['seconds'] if shot else 'auto',
                           segment_profile=(shot['resolution'], shot['segment_seconds']) if shot else None,
                           image_labels=str(body.get('slots_summary', '')))
    setup = json.dumps({
        **context,
        '共同設定': str(body.get('shared', '')),
        '預載組合': str(body.get('preset', ''))[:200],
        '畫面比例': str(body.get('aspect', '')),
        '目前秒數': str(body.get('seconds', 'auto'))[:20],
        '當前待開炒稿': str(body.get('draft', '')),
    }, ensure_ascii=False)
    result = chat(current, slots_summary=str(body.get('slots_summary', ''))[:1200], kitchen_setup=setup,
                  summary=str(body.get('summary', ''))[:12000], slot_images=slot_images, progress=progress)
    if shot is not None:
        from film_v2.teppan_specs import finalize_chat
        reply, status, shooting = finalize_chat(result['reply'], shot, chat_only, slots, current[-1]['content'])
        if status == 'clarify' and reply.startswith(('這次分鏡時間沒有對上','這次分鏡的每段時間','這次分鏡缺少可拍')):
            # One constrained repair: retain the user's story, the previous
            # saved draft and settings; only repair the output structure.
            fix = ('修復你剛才的稿件格式。故事、人物、圖片綁定不變。'
                   '只在 ACT 標題用【mm:ss - mm:ss】，完全照拍攝設定的分段時間表；'
                   'ACT 內的鏡頭時間用 [mm:ss - mm:ss]，不要用【】。'
                   '每個 ACT 至少一條實際鏡頭，重交完整 draft 區塊，不要開拍。')
            if fixed := shot.get('fixed_segment_seconds'):
                fix += f'全片不是 {fixed} 秒；照劇情的 ACT 段數，每段固定 {fixed} 秒，標題用全片累計時間。'
            recovery_context = setup + '\n上一輪交稿修復要求：' + fix
            try:
                retry = chat(current, slots_summary=str(body.get('slots_summary',''))[:1200],
                             kitchen_setup=recovery_context, summary=str(body.get('summary',''))[:12000],
                             slot_images=slot_images, progress=progress)
                repaired, second_status, second_shooting = finalize_chat(
                    retry['reply'], shot, chat_only, slots, current[-1]['content'])
                if second_status == 'draft':
                    result, reply, status, shooting = retry, repaired, second_status, second_shooting
                result.setdefault('diagnostics', {})['draft_format_repair'] = second_status
            except (ValueError, RuntimeError, OSError):
                result.setdefault('diagnostics', {})['draft_format_repair'] = 'failed'
        result.update(reply=reply, draft_status=status, shooting=shooting)
    return result
