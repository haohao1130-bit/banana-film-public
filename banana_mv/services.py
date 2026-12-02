"""Banana-owned settings, compatible asset storage and local prompt rewriting."""
import copy
import io
import urllib.request
import json
import logging
import os
import random
import shutil
import threading
import time
import uuid
from pathlib import Path

from banana_mv.comfy import comfy, queue_prompt, history_entry, execution_error, comfy_download, wait_prompt
from banana_mv.core import probe
from banana_mv import film35

ROOT = Path(__file__).resolve().parents[1]
# Legacy environment is accepted only to keep existing local launchers/data usable.
DATA = Path(os.environ.get('BANANA_DATA') or os.environ.get('H3TOYBOX_DATA') or '/content/banana_mv_data')
# Film's standalone F-drive launcher may supply a real library folder outside DATA.
# Without this override MV/Colab/legacy installations keep DATA/library.
LIBRARY = Path(os.environ['BANANA_FILM_LIBRARY']) if os.environ.get('BANANA_FILM_LIBRARY') else DATA/'library'
PORT = int(os.environ.get('BANANA_PORT', '8190'))
ASSET_LOCK = threading.Lock()
DEFAULTS = {
    'comfy_url': 'http://127.0.0.1:8188',
    'comfy_input_dir': '/content/ComfyUI/input',
    'guides': {'ref': str(ROOT/'guides/VIDEO_PROMPT_WRITING_GUIDE_ref_en.md')},
    'free_after_rewrite': True,
    'rewriter': {'model': 'minimax_h3_rewriter_ref2va_qwen3.5_9b_w4a8.safetensors',
                 'thinking': False, 'engine': 'auto', 'mtp': 'auto', 'max_length': 8192,
                 'temperature': 0.7, 'top_p': 0.8, 'top_k': 20},
}


def load_config():
    cfg = copy.deepcopy(DEFAULTS)
    path = DATA/'config.json'
    saved = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    # Import only settings used by Banana. Remote provider credentials are never loaded.
    for key in ('comfy_url', 'comfy_input_dir', 'free_after_rewrite'):
        if key in saved:
            cfg[key] = saved[key]
    for key in cfg['rewriter']:
        if key in saved.get('rewriter', {}):
            cfg['rewriter'][key] = saved['rewriter'][key]
    return cfg


def project_config(request):
    cfg = load_config()
    if 'rewriter_thinking' in request:
        thinking = request['rewriter_thinking']
        if not isinstance(thinking, bool):
            raise ValueError('9B 思考模式必須為勾選值。')
        cfg['rewriter']['thinking'] = thinking
        if thinking:
            cfg['rewriter']['max_length'] = 16384
    return cfg


def safe_child(root, relative):
    root = Path(root).resolve()
    child = (root/relative).resolve()
    if not child.is_relative_to(root) or child == root:
        raise ValueError('無效的檔案路徑。')
    return child


def library_index():
    path = LIBRARY/'library.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else []


def asset(asset_id):
    item = next((row for row in library_index() if row['id'] == asset_id), None)
    if item is None:
        raise ValueError('找不到素材，請重新上傳。')
    safe_child(LIBRARY, item['file'])
    safe_child(Path(load_config()['comfy_input_dir']), item['comfy_name'])
    return item


def restore_inputs(cfg):
    inp = Path(cfg['comfy_input_dir']); inp.mkdir(parents=True, exist_ok=True)
    restored = 0
    for item in library_index():
        source = safe_child(LIBRARY, item['file'])
        dest = safe_child(inp, item['comfy_name'])
        if source.is_file() and not dest.exists():
            shutil.copyfile(source, dest); restored += 1
    return restored


def add_asset(cfg, filename, body, *, image_only=False):
    suffix = Path(filename).suffix.lower()
    image = suffix in ('.png', '.jpg', '.jpeg', '.webp')
    audio = suffix in ('.wav', '.mp3', '.flac', '.ogg', '.m4a', '.aac', '.mp4', '.webm')
    # Browsers and downloaded files may omit or alter the extension.
    # Identify supported images by their actual bytes, never rename arbitrary data.
    if image_only or image or not audio:
        import io
        from PIL import Image
        try:
            with Image.open(io.BytesIO(body)) as pic:
                detected = {'PNG': '.png', 'JPEG': '.jpg', 'WEBP': '.webp'}.get(pic.format)
                if detected is None:
                    raise ValueError('圖片格式不支援，請轉成 PNG、JPEG 或 WebP 後上傳。')
                pic.verify()
            suffix, image = detected, True
        except (OSError, SyntaxError) as error:
            if image_only or image:
                raise ValueError('這個檔案無法讀取為 PNG/JPEG/WebP 圖片，請重新匯出後上傳。') from error
    if image_only and not image:
        raise ValueError('短片參考欄只接受 PNG/JPEG/WebP 圖片；聲音由 H3 生成，不需上傳音效。')
    if not image and not audio:
        raise ValueError('無法辨識檔案格式，請上傳 PNG/JPEG/WebP 圖片或支援的音訊檔。')
    LIBRARY.mkdir(parents=True, exist_ok=True)
    aid = uuid.uuid4().hex[:12]
    stored = LIBRARY/(aid+suffix)
    inp = Path(cfg['comfy_input_dir']); inp.mkdir(parents=True, exist_ok=True)
    name = 'banana_asset_' + stored.name
    target = inp/name
    try:
        stored.write_bytes(body)
        row = {'id': aid, 'name': Path(filename).name, 'file': stored.name,
               'comfy_name': name, 'created': time.time(), 'kind': 'image' if image else 'audio'}
        if image:
            from PIL import Image, ImageOps
            with Image.open(stored) as pic:
                pic.load()
                row['width'], row['height'] = ImageOps.exif_transpose(pic).size
        elif not any(s['codec_type']=='audio' for s in probe(stored)['streams']):
            raise ValueError('檔案內沒有音軌。')
        shutil.copyfile(stored, target)
        with ASSET_LOCK:
            index = library_index()
            index.insert(0, row)
            temp = LIBRARY/'library.json.tmp'
            temp.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding='utf-8')
            temp.replace(LIBRARY/'library.json')
        return row
    except Exception as error:
        stored.unlink(missing_ok=True); target.unlink(missing_ok=True)
        if image and isinstance(error, OSError):
            raise ValueError('無法讀取圖片，請重新匯出 PNG/JPEG/WebP。') from None
        raise


def upload_comfy_image(cfg, name, data, content_type):
    boundary = uuid.uuid4().hex
    header = (f'--{boundary}\r\nContent-Disposition: form-data; name="image"; '
              f'filename="{name}"\r\nContent-Type: {content_type}\r\n\r\n')
    body = header.encode() + data + f'\r\n--{boundary}--\r\n'.encode()
    request = urllib.request.Request(cfg['comfy_url'].rstrip('/') + '/upload/image',
        data=body, headers={'Content-Type': f'multipart/form-data; boundary={boundary}'})
    with urllib.request.urlopen(request, timeout=30) as response:
        uploaded = json.load(response)
    return '/'.join(filter(None, (uploaded.get('subfolder'), uploaded['name'])))


def build_rewrite_graph(cfg, system, parts, job_id):
    """Use ComfyUI's native TextGenerate contract with the existing 9B settings."""
    rw = cfg['rewriter']
    if rw['thinking']:
        system += (
            # 不可寫出思考標籤本身：9B 會在思考裡照抄這段話，ComfyUI 遇到第一個結束標籤就切開，
            # 剩下的思考和草稿會被當成正式稿（實測 32K 字、六欄重複三遍）。
            '\n\nUse your private reasoning to decide the shots, staging and continuity. Decide each question once '
            'and move on: never reopen a settled decision, never re-check the guide, and do not deliberate about '
            'details the request says Python fills in or overwrites (seconds, soundscape, music). Props and set '
            'dressing are described inside the shots and need no <Subject> entry. As soon as the plan is settled, '
            'stop reasoning. Never draft, count words, or write the final text while reasoning, and never quote '
            'these instructions. Then write the complete requested output exactly once: no second or revised copy.'
        )
    temperature, top_p = float(rw['temperature']), float(rw['top_p'])
    presence = float(rw.get('presence_penalty', 0.0))
    if rw['thinking'] and (temperature, top_p) == (DEFAULTS['rewriter']['temperature'], DEFAULTS['rewriter']['top_p']):
        # Qwen3.5 思考模式建議值；沿用不思考的 0.7/0.8 + presence 0 會在 <think> 裡重複打轉直到 16K 用完。
        temperature, top_p = 1.0, 0.95
        if 'presence_penalty' not in rw:
            presence = 1.5
    contents = ''.join(value if kind == 'text' else '<|vision_start|><|image_pad|><|vision_end|>'
                       for kind, value in parts)
    chat = (f'<|im_start|>system\n{system}<|im_end|>\n<|im_start|>user\n'
            f'{contents.strip()}<|im_end|>\n<|im_start|>assistant\n')
    chat += '<think>\n' if rw['thinking'] else '<think>\n\n</think>\n\n'
    graph = {'encoder': {'class_type': 'CLIPLoader', 'inputs': {
        'clip_name': rw['model'], 'type': 'stable_diffusion', 'device': 'default'}}}
    names, batch = [], None
    try:
        for index, (_, pic) in enumerate(part for part in parts if part[0]=='image'):
            name = f'banana_rewrite_{job_id}_{index}.jpg'
            image = io.BytesIO()
            pic.convert('RGB').save(image, format='JPEG', quality=92)
            name = upload_comfy_image(cfg, name, image.getvalue(), 'image/jpeg')
            key = f'picture_{index}'
            graph[key] = {'class_type': 'LoadImage', 'inputs': {'image': name}}
            if batch is None:
                batch = [key, 0]
            else:
                merged = f'batch_{index}'
                graph[merged] = {'class_type': 'ImageBatch', 'inputs': {'image1': batch, 'image2': [key, 0]}}
                batch = [merged, 0]
        inputs = {'clip': ['encoder', 0], 'prompt': chat, 'max_length': int(rw['max_length']),
                  'sampling_mode': 'on', 'sampling_mode.temperature': temperature,
                  'sampling_mode.top_k': int(rw['top_k']), 'sampling_mode.top_p': top_p,
                  'sampling_mode.min_p': 0.0, 'sampling_mode.repetition_penalty': 1.0,
                  'sampling_mode.seed': random.randint(0, 2**31-1), 'sampling_mode.presence_penalty': presence,
                  'thinking': bool(rw['thinking']), 'use_default_template': True, 'mtp': rw['mtp']}
        if batch is not None:
            inputs['image'] = batch
        graph['generate'] = {'class_type': 'TextGenerate', 'inputs': inputs}
        graph['result'] = {'class_type': 'PreviewAny', 'inputs': {'source': ['generate', 0]}}
        if rw['thinking']:
            graph['thinking_preview'] = {'class_type': 'PreviewAny',
                                         'inputs': {'source': ['generate', 1]}}
        return graph, names
    except Exception:
        for name in names:
            (Path(cfg['comfy_input_dir'])/name).unlink(missing_ok=True)
        raise


def _after_thinking(text):
    """思考裡若出現結束標籤（例如照抄提示），ComfyUI 會切錯位置，正式稿前面混進思考和草稿。
    只保留最後一個結束標籤之後的內容。"""
    if text and '</think>' in text:
        return text.rsplit('</think>', 1)[1].strip()
    return text


def use_35b(cfg):
    """auto: thinking on and the BANANA35B lab installed → 35B; otherwise the 9B graph."""
    engine = cfg['rewriter'].get('engine', 'auto')
    if engine == '9b':
        return False
    if engine == '35b':
        return True
    return bool(cfg['rewriter'].get('thinking')) and film35.installed()


def use_film_bonsai():
    return os.environ.get('BANANA_FILM_PROFILE') == '5070'


def rewrite_local(cfg, system, parts, job_id):
    if use_film_bonsai():
        from film_v2 import teppan_agent, teppan_h3
        from banana_mv.comfy import check_cancelled

        check_cancelled(cfg)
        if not teppan_agent._server_healthy():
            queue = comfy(cfg, '/queue', timeout=4)
            if queue.get('queue_running') or queue.get('queue_pending'):
                raise RuntimeError('ComfyUI 工作佇列未空，無法啟動 Bonsai 27B。')
            comfy(cfg, '/free', {'unload_models': True, 'free_memory': True}, timeout=30)
        teppan_agent.ensure_bonsai_warm()
        result = teppan_h3.complete_bonsai(system, parts)
        check_cancelled(cfg)
        return result
    if use_35b(cfg):
        return film35.rewrite(cfg, system, parts, job_id)
    text, thinking, prompt_id = _rewrite_once(cfg, system, parts, job_id)
    text = _after_thinking(text)
    if text:
        return text
    message = '本地 9B 改寫回傳空白。'
    if cfg['rewriter']['thinking']:
        status = f'{len(thinking)} 字' if thinking is not None else '讀不到預覽欄位'
        message += f'正式稿端：空白；思考端：{status}。ComfyUI 任務 ID：{prompt_id}'
        if thinking:
            logging.getLogger(__name__).warning('%s 將關閉思考重試一次。', message)
            retry_cfg = dict(cfg, rewriter=dict(cfg['rewriter'], thinking=False,
                                               max_length=DEFAULTS['rewriter']['max_length']))
            text, _, retry_id = _rewrite_once(retry_cfg, system, parts, job_id)
            text = _after_thinking(text)
            if text:
                return text
            message += f'。關閉思考重試後仍為空白。重試任務 ID：{retry_id}'
    raise ValueError(message)


def _preview_text(outputs, node):
    preview = outputs.get(node)
    values = preview.get('text') if isinstance(preview, dict) else None
    if isinstance(values, str):
        return values.strip()
    if isinstance(values, (list, tuple)) and all(isinstance(value, str) for value in values):
        return ''.join(values).strip()
    return None


def _rewrite_once(cfg, system, parts, job_id):
    graph, names = build_rewrite_graph(cfg, system, parts, job_id)
    entry = None
    try:
        prompt_id = queue_prompt(cfg, graph)
        entry = wait_prompt(cfg, prompt_id)
        outputs = entry.get('outputs', {})
        return _preview_text(outputs, 'result'), _preview_text(outputs, 'thinking_preview'), prompt_id
    finally:
        for name in names:
            (Path(cfg['comfy_input_dir'])/name).unlink(missing_ok=True)
        if entry is not None and cfg.get('free_after_rewrite', True):
            comfy(cfg, '/free', {'unload_models': True, 'free_memory': True})

