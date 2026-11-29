"""Optional 5070-only text rewriter backed by the isolated BANANA35B lab.

Used by services.rewrite_local when the 9B rewriter runs with thinking on. The lab is
loaded in-process from F:\\BANANA35B (the same installed lab the MV app uses); its
llama-server is started for one rewrite and stopped afterwards so ComfyUI gets the
VRAM back. There is no silent fallback once 35B was chosen: failures raise.
"""
import base64
import importlib.util
import io
import json
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(r'F:\BANANA35B')
RUNS = Path(r'F:\BANANA35B\runs\film')
LOCK = threading.Lock()

# llama.cpp injects this when the thinking budget runs out, so the model closes its own
# reasoning and answers in the same request.
BUDGET_MESSAGE = ('\n\nI am out of thinking budget. I will stop analysing now '
                  'and write the complete final answer in the requested format.\n')
THINKING_RULE = ('THINKING: keep your reasoning short and decision-focused. Do not restate or '
                 'summarise the input, and do not draft the answer prose inside your reasoning. '
                 'Decide only what is not already given, then write the final answer directly.')


def installed():
    return (ROOT / 'installed.json').is_file() and (ROOT / 'banana35.py').is_file()


def load():
    if not installed():
        raise ValueError('請先安裝 BANANA35B V2 及模型（F:\\BANANA35B）。')
    spec = importlib.util.spec_from_file_location('_banana35b_film', ROOT / 'banana35.py')
    lab = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lab)
    if getattr(lab, 'BRIDGE_VERSION', 0) != 2:
        raise ValueError('請先套用 BANANA35B V2 8193 更新包。')
    return lab


def options(cfg):
    """Defaults mirror the MV 35B settings; cfg['film35'] may override them."""
    thinking = bool(cfg['rewriter'].get('thinking'))
    o = {'ctx': 32768 if thinking else 16384, 'moe': 32, 'kv': 'q8_0', 'mtp': True,
         'max_tokens': 16384 if thinking else 4096,
         'reasoning_budget': 4096 if thinking else -1}
    o.update(cfg.get('film35', {}))
    if (o['ctx'] not in (8192, 16384, 32768) or not 24 <= o['moe'] <= 40
            or o['kv'] not in ('q8_0', 'q4_0', 'f16') or o['max_tokens'] + 64 >= o['ctx']
            or o['reasoning_budget'] not in (-1, 4096, 8192, 12288)
            or (o['reasoning_budget'] != -1 and o['reasoning_budget'] + 4096 > o['max_tokens'])):
        raise ValueError('35B 設定無效：Context 須大於總生成額度；有限思考額度須至少保留 4096 Tokens 給正式稿。')
    return o


def messages(system, parts):
    content = []
    for kind, value in parts:
        if kind == 'text':
            content.append({'type': 'text', 'text': value})
        elif kind == 'image':
            buf = io.BytesIO()
            value.convert('RGB').save(buf, format='JPEG', quality=92)
            content.append({'type': 'image_url', 'image_url': {
                'url': 'data:image/jpeg;base64,' + base64.b64encode(buf.getvalue()).decode('ascii')}})
        else:
            raise ValueError('35B 不支援的素材：' + str(kind))
    if not any(item['type'] == 'image_url' for item in content):
        content = '\n'.join(item['text'] for item in content)
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': content}]


def _chat(lab, msg, o, thinking, seed, sampling):
    payload = {'model': 'banana35b', 'messages': msg, 'stream': False,
               'max_tokens': o['max_tokens'],
               'temperature': float(sampling.get('temperature', 0.7)),
               'top_p': float(sampling.get('top_p', 0.8)), 'top_k': int(sampling.get('top_k', 20)),
               'seed': seed, 'chat_template_kwargs': {'enable_thinking': thinking},
               'cache_prompt': True,
               'reasoning_budget_tokens': o['reasoning_budget'] if thinking else 0}
    if thinking and o['reasoning_budget'] > 0:
        payload['reasoning_budget_message'] = BUDGET_MESSAGE
    from urllib.request import Request
    request = Request(lab.BASE + '/v1/chat/completions',
                      data=json.dumps(payload, ensure_ascii=False).encode(),
                      headers={'Content-Type': 'application/json'})
    with lab.OPENER.open(request, timeout=600) as response:
        body = json.loads(response.read().decode('utf-8'))
    choice = (body.get('choices') or [{}])[0]
    text = ((choice.get('message') or {}).get('content') or '').strip()
    finish = choice.get('finish_reason')
    return text, finish


def rewrite(cfg, system, parts, job_id):
    """Run one 35B rewrite and return the formal text. Stops the llama-server afterwards."""
    from banana_mv.comfy import comfy
    lab = load()
    o = options(cfg)
    thinking = bool(cfg['rewriter'].get('thinking'))
    system_text = system + ('\n\n' + THINKING_RULE if thinking else '')
    msg = messages(system_text, parts)
    vision = isinstance(msg[1]['content'], list)
    if not LOCK.acquire(blocking=False):
        raise RuntimeError('35B 忙碌中，請稍後再試。')
    try:
        run = RUNS / (time.strftime('%Y%m%d_%H%M%S') + '_' + job_id + '_' + secrets.token_hex(3))
        run.mkdir(parents=True, exist_ok=True)
        target = urlparse(cfg['comfy_url'])
        if sys.platform != 'win32' or target.hostname not in ('127.0.0.1', 'localhost') or target.port != 8000:
            raise ValueError('35B 僅支援 Windows 5070 本機版。')
        if lab.port_in_use(8091) or lab.port_in_use(8092):
            raise RuntimeError('請先關閉獨立35B實驗室；不接管既有程序。')
        q = comfy(cfg, '/queue', timeout=4)
        if q.get('queue_running') or q.get('queue_pending'):
            raise RuntimeError('ComfyUI 工作佇列未空，無法切到35B。')
        comfy(cfg, '/free', {'unload_models': True, 'free_memory': True}, timeout=30)
        until = time.monotonic() + 30
        while lab.gpu()['free_mib'] < 10500:
            if time.monotonic() > until:
                raise RuntimeError('顯存未回收至10500 MiB；停止35B。')
            time.sleep(1)
        executable = lab.executable()
        argv = lab.args_for(dict(o, vision=False), executable)
        if vision:
            mm = lab.ROOT / 'models' / lab.MM
            lab.check_gguf(mm)
            argv = [v for v in argv if v != '--no-mmproj'] + ['--mmproj', str(mm)]
        lab.save(run / 'settings.json', dict(o, argv=argv, vision=vision, thinking=thinking))
        lab.save(run / 'messages.json', msg)
        try:
            with (run / 'llama_server.log').open('wb') as log:
                lab.PROC = subprocess.Popen(argv, cwd=executable.parent, env=lab.runtime_env(executable),
                                            stdout=log, stderr=subprocess.STDOUT)
                until = time.monotonic() + 600
                while time.monotonic() < until:
                    if lab.PROC.poll() is not None:
                        raise RuntimeError('35B 啟動失敗，請檢查 ' + str(run / 'llama_server.log'))
                    try:
                        if lab.local_json('/health', timeout=2).get('status') == 'ok':
                            break
                    except Exception:
                        pass
                    time.sleep(0.5)
                else:
                    raise TimeoutError('35B 載入逾時。')
                seed = secrets.randbelow(2 ** 31)
                text, finish = _chat(lab, msg, o, thinking, seed, cfg['rewriter'])
                if text:
                    (run / 'formal.txt').write_text(text, encoding='utf-8')
                    return text
                if not thinking:
                    raise ValueError('35B 正式稿空白。紀錄：' + str(run))
                # Same one-shot rule as the MV director: retry once without thinking.
                (run / 'retry_reason.txt').write_text(
                    ('思考後交稿遭截斷' if finish == 'length' else '思考後正式稿空白') + '；關閉思考重試一次',
                    encoding='utf-8')
                text, finish = _chat(lab, msg, o, False, seed, cfg['rewriter'])
                if text:
                    (run / 'formal.txt').write_text(text, encoding='utf-8')
                    return text
                raise ValueError('35B 正式稿空白（保底重試後仍失敗）。紀錄：' + str(run))
        except Exception as error:
            (run / 'error.txt').write_text(str(error), encoding='utf-8')
            raise
        finally:
            lab.stop_process()
            try:
                lab.save(run / 'gpu_after.json', lab.gpu())
            except Exception:
                pass
    finally:
        LOCK.release()
