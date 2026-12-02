"""Persistent, versioned shooting drafts for the local Teppan composer."""
import copy
import json
import math
import re
import threading
import uuid

from film_v2 import teppan_agent as agent

LOCK = threading.RLock()
RUNNING = set()
TABLE = re.compile(r'[a-z0-9]{6,40}\Z')


def _path(root, table):
    if not isinstance(table, str) or not TABLE.fullmatch(table):
        raise ValueError('桌號不正確。')
    return root / (table + '.json')


def _read(root, table):
    path = _path(root, table)
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None


def _write(root, table, data):
    path = _path(root, table)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    temp.replace(path)


def status(root, table):
    with LOCK:
        data = _read(root, table)
        if data and data['state'] == 'writing' and table not in RUNNING:
            data['state'] = 'interrupted'
        return data


def timeline(total, cap):
    if type(total) is not int or not 6 <= total <= 300 or cap not in (6, 10, 15):
        raise ValueError('全片需為 6–300 整秒，每段上限為 6、10 或 15 秒。')
    count = math.ceil(total / cap)
    if total < count * 6:
        raise ValueError('這個片長和分段上限會產生不足 6 秒的片段。')
    windows = []
    start = 0
    for left in range(count, 0, -1):
        end = start + min(cap, total - start - 6 * (left - 1))
        windows.append({'start': start, 'end': end})
        start = end
    return windows


def _ask(system, context):
    messages = [{'role': 'system', 'content': system},
                {'role': 'user', 'content': json.dumps(context, ensure_ascii=False)}]
    if agent._token_count(messages) + 4096 > agent.CONTEXT_SOFT_LIMIT:
        raise ValueError('分鏡輸入超出上下文預算。')
    response = agent._json_request('/v1/chat/completions', {
        'model': 'bonsai27b', 'messages': messages, 'max_tokens': 4096,
        'temperature': .45, 'response_format': {'type': 'json_object'},
        'chat_template_kwargs': {'enable_thinking': False},
    })
    choice = response['choices'][0]
    if choice.get('finish_reason') == 'length':
        raise ValueError('分鏡回覆截斷。')
    return json.loads(choice['message']['content'])


def _shot(shot):
    if not isinstance(shot, dict):
        raise ValueError('鏡頭格式不正確。')
    return {key: _text(shot.get(key), 125) for key in ('action', 'camera', 'cut')}


def _text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError('分鏡欄位空白或過長。')
    value = ' '.join(value.split())
    return value


def _act(value):
    shots = value.get('shots')
    if not isinstance(shots, list) or not 1 <= len(shots) <= 5:
        raise ValueError('每段須有 1–5 鏡。')
    return {'title': _text(value.get('title'), 40), 'shots': [_shot(row) for row in shots],
            'ending': _text(value.get('ending'), 220)}


def _retry(write):
    for attempt in range(2):
        try:
            return write()
        except (ValueError, TypeError, KeyError, AttributeError, IndexError):
            if attempt:
                raise


def _save(root, table, data):
    with LOCK:
        _write(root, table, data)


def _run(root, table, data, gpu_lock, outline_only):
    try:
        agent.ensure_bonsai_warm()
        plan = data['current']
        if plan.get('revision'):
            rev = plan['revision']
            index = rev['act']
            old = plan['acts'][index]
            incoming = plan['acts'][index - 1]['ending'] if index else ''
            next_act = plan['acts'][index + 1] if index + 1 < len(plan['acts']) else None
            context = {'instruction': rev['instruction'], 'act': old, 'shot_index_zero_based': rev['shot'],
                       'window': plan['windows'][index], 'incoming': incoming, 'next_act': next_act,
                       'outline': plan['outline'], 'shared': plan['settings']['kitchen_shared_setup']}
            if rev['shot'] is None:
                updated = _retry(lambda: _act(_ask(
                    '修訂指定 ACT。保留時間窗、接續與角色綁定。JSON：title, shots[{action,camera,cut}], ending。', context)))
            else:
                updated = copy.deepcopy(old)
                replacement = _retry(lambda: _shot(_ask(
                    '只重寫指定鏡頭。保留其時間點與前後鏡銜接。JSON：action, camera, cut。', context)))
                replacement['cut'] = old['shots'][rev['shot']]['cut']
                updated['shots'][rev['shot']] = replacement
            if next_act and updated['ending'] != old['ending']:
                # Keep the following act's own ending so later acts stay valid.
                next_context = dict(context, incoming=updated['ending'], act=next_act)
                opening = _retry(lambda: _shot(_ask(
                    '只改下一段的第一鏡，接起新的上段結尾並保留原切點。JSON：action, camera, cut。', next_context)))
                opening['cut'] = next_act['shots'][0]['cut']
                plan['acts'][index + 1]['shots'][0] = opening
            plan['acts'][index] = updated
            del plan['revision']
            _save(root, table, data)
        if not plan['outline']:
            def outline():
                result = _ask(
                    '寫全片大綱與逐段事件。時間窗由程式固定。只回 JSON：outline（字串），beats（每個時間窗一個事件字串）。',
                    {'story': plan['story'], 'settings': plan['settings'], 'windows': plan['windows']})
                beats = result['beats']
                if not isinstance(beats, list) or len(beats) != len(plan['windows']):
                    raise ValueError('大綱的事件數量與時間窗不同。')
                return _text(result['outline'], 1600), [_text(beat, 220) for beat in beats]
            plan['outline'], plan['beats'] = _retry(outline)
            _save(root, table, data)
        if outline_only:
            data['state'] = 'outlined'
            return
        for i in range(len(plan['acts']), len(plan['windows'])):
            context = {'outline': plan['outline'], 'beat': plan['beats'][i],
                       'window': plan['windows'][i], 'shared': plan['settings']['kitchen_shared_setup'],
                       'slots': plan['settings']['image_slots'],
                       'incoming': plan['acts'][-1]['ending'] if plan['acts'] else '',
                       'final_act': i == len(plan['windows']) - 1}
            plan['acts'].append(_retry(lambda: _act(_ask(
                '只寫本段。跨鏡延續同一動作，中段保留段尾動作給下一段，不加片尾。'
                '回 JSON：title, shots[{action,camera,cut}], ending。每個 cut 寫段內秒數與切點。', context))))
            _save(root, table, data)
        build_request(plan)
        data['state'] = 'ready'
    except Exception as exc:
        data.update(state='failed', error=str(exc))
    finally:
        try:
            agent.stop_bonsai()
        except Exception as exc:
            data.update(state='failed', error=str(exc))
        finally:
            with LOCK:
                try:
                    _write(root, table, data)
                finally:
                    RUNNING.discard(table)
                    gpu_lock.release()


def begin(root, body, gpu_lock):
    table = body.get('table')
    action = body.get('action')
    with LOCK:
        existing = _read(root, table)
        if table in RUNNING:
            raise ValueError('正在寫這桌的分鏡。')
        if action == 'stale':
            if existing and existing['state'] in ('outlined', 'ready'):
                existing['state'] = 'stale'
                _write(root, table, existing)
            return existing
        if action in ('resume', 'prepare'):
            if action == 'prepare' and (not existing or existing['state'] != 'outlined' or body.get('version') != existing['current']['version']):
                raise ValueError('請先確認這版大綱。')
            if action == 'resume' and (not existing or existing['state'] not in ('writing', 'failed', 'interrupted')):
                raise ValueError('這桌沒有待續的分鏡。')
            data = existing
        else:
            history = existing['history'] if existing else []
            if existing:
                history.append(existing['current'])
            if action == 'revise':
                if not existing or existing['state'] != 'ready' or body.get('version') != existing['current']['version']:
                    raise ValueError('請先打開目前完整的分鏡版本。')
                plan = copy.deepcopy(existing['current'])
                act, shot = body.get('act'), body.get('shot')
                if type(act) is not int or not 0 <= act < len(plan['acts']):
                    raise ValueError('請選一段要修改的 ACT。')
                if shot is not None and (type(shot) is not int or not 0 <= shot < len(plan['acts'][act]['shots'])):
                    raise ValueError('鏡次不正確。')
                plan['revision'] = {'act': act, 'shot': shot, 'instruction': _text(body.get('instruction'), 2000)}
                plan.pop('job_id', None)
            elif action == 'start':
                settings = dict(body['settings'])
                settings.pop('prompt', None)
                settings.pop('kitchen_menu', None)
                plan = {'story': _text(body.get('story'), 12000), 'outline': '', 'acts': [],
                        'settings': settings, 'windows': timeline(settings['max_seconds'], settings['segment_seconds'])}
            else:
                raise ValueError('未知的分鏡操作。')
            plan['version'] = uuid.uuid4().hex
            data = {'state': 'writing', 'current': plan, 'history': history}
        if not gpu_lock.acquire(blocking=False):
            raise ValueError('GPU 正忙，請等目前的工作完畢。')
        try:
            outline_only = action == 'start' or (action == 'resume' and data.get('outline_only', False))
            data.update(state='writing', error='', outline_only=outline_only)
            _write(root, table, data)
            RUNNING.add(table)
            worker = threading.Thread(target=_run, args=(root, table, data, gpu_lock, outline_only), daemon=True)
            worker.start()
        except Exception:
            RUNNING.discard(table)
            gpu_lock.release()
            raise
        return status(root, table)


def build_request(plan):
    def clock(s):
        return f'{s // 60}:{s % 60:02d}'
    if len(plan['acts']) != len(plan['windows']):
        raise ValueError('分鏡尚未完成。')
    parts = []
    for window, act in zip(plan['windows'], plan['acts']):
        lines = [f"【{clock(window['start'])} - {clock(window['end'])}】 — {act['title']}"]
        for number, shot in enumerate(act['shots'], 1):
            lines.append(f"鏡頭 {number}｜動作：{shot['action']}｜運鏡：{shot['camera']}｜切點：{shot['cut']}")
        lines.append('段尾接續：' + act['ending'])
        parts.append('\n'.join(lines))
    menu = '\n\n'.join(parts)
    request = dict(plan['settings'], kitchen_mode=True, kitchen_menu=menu, storyboard_version=plan['version'])
    request['prompt'] = '\n\n'.join(filter(None, (request['kitchen_shared_setup'], menu)))
    if len(request['prompt']) > 30000:
        raise ValueError('拍攝稿與共同設定超過 30000 字。')
    return request


def cook(root, body, start):
    table = body.get('table')
    with LOCK:
        data = _read(root, table)
        if not data or data['state'] != 'ready' or body.get('version') != data['current']['version']:
            raise ValueError('請確認目前已完成的分鏡版本。')
        plan = data['current']
        if plan.get('job_id'):
            return {'id': plan['job_id']}
        job = start(build_request(plan))
        plan['job_id'] = job['id']
        _write(root, table, data)
        return job
