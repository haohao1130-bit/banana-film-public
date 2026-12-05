"""Persistent, versioned shooting drafts for the local Teppan composer."""
import copy
import json
import math
import re
import threading
import uuid

from banana_mv.shooting_rules import MOTION_COVERAGE_ZH, TRADITIONAL_CHINESE
from film_v2 import teppan_agent as agent
from film_v2 import teppan_notebook as notebook, teppan_drama as drama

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
        if data and data['state'] == 'writing':
            previous = data.pop('previous', None)
            if table not in RUNNING:
                if previous:
                    return dict(previous, error='新版沒寫成，保留原稿。寫稿已中斷。')
                data['state'] = 'interrupted'
            elif previous:
                return dict(previous, state='writing', error='')
        if data and (data['current'].get('test_job_id') or data['current'].get('preview_job_id')):
            from banana_mv import server as app
            try:
                job = app.read_state(data['current'].get('test_job_id') or data['current']['preview_job_id'])
                if not job.get('prompt_test') or job['request'].get('storyboard_version') != data['current']['version']:
                    raise ValueError('模擬稿件版本不符。')
                state = job['status']
                if state in ('planning_story', 'preparing_h3', 'running', 'simulating_render') and not app.GPU_LOCK.locked():
                    state = 'interrupted'
                data['simulation'] = {'status': state, 'error': job.get('error'), 'prep': job.get('h3_prep', {}),
                                      'acts': [{'prompt': s.get('prompt'), 'render': s.get('simulated_render')}
                                               for s in job.get('segments', [])]}
            except (OSError, ValueError, KeyError):
                data['simulation'] = {'status': 'interrupted', 'error': '模擬工作資料無法讀取。', 'prep': {}, 'acts': []}
        return data


def timeline(total, cap):
    if type(total) is not int or not 5 <= total <= 300 or cap not in (5, 6, 10, 15):
        raise ValueError('全片需為 5–300 整秒，每段上限為 5、10 或 15 秒。')
    if total == 5:
        return [{'start': 0, 'end': 5}]
    if cap == 5:
        if total % 5:
            raise ValueError('每段 5 秒時，全片秒數需為 5 的倍數。')
        return [{'start': n, 'end': n + 5} for n in range(0, total, 5)]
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


STORYBOARD_CRAFT_RULES = (
    '【電影級分鏡鐵律】：\n'
    '1. 硬體規格服從：480p/576p/720p 只是渲染解析度，嚴禁把「480p低畫質、噪點、鬼影」寫進畫風！畫風一律寫高質感電影光影與真實物理細節。\n'
    '2. 禁止名稱幻覺：「蕉彌鐵板燒」只是軟體名，除非故事明確要求餐廳料理，否則嚴禁出現鐵板燒、廚房或食物；必須根據角色真實服裝（若附參考圖須仔細觀察髮型、刺繡長袍、佛珠、流蘇等）與主題設計契合的電影場景。\n'
    '3. 六維動作與運鏡展開：action 寫明動作主體、方向、節奏、接觸前後的變化及環境反應，camera 寫明景別、焦段、機位高度與運動路徑，cut 寫明段內時間區間與動作進行中切點（Match-on-Action）。'
)


def _extract_json(raw):
    text = re.sub(r'^```(?:json)?\s*|\s*```$', '', (raw or '').strip(), flags=re.I)
    start = text.find('{')
    end = text.rfind('}')
    if start < 0 or end <= start:
        raise ValueError('分鏡未回傳有效 JSON 物件。')
    return json.loads(text[start:end + 1])


def _parse_authored_draft(story, windows):
    """Losslessly parse an already-authored 【MM:SS - MM:SS】 multi-shot draft when windows match."""
    if not isinstance(story, str) or '【' not in story:
        return None
    header_re = re.compile(
        r'^[ \t]*【(\d{1,2}):([0-5]\d)[ \t]*[-–—－~～至][ \t]*(\d{1,2}):([0-5]\d)】[ \t]*(?:[-—｜|：:][ \t]*)?([^\r\n]*)',
        re.M,
    )
    matches = list(header_re.finditer(story))
    if len(matches) != len(windows):
        return None
    parsed_acts = []
    beats = []
    intro = story[:matches[0].start()].strip()
    setup_match = re.search(r'【(?:共同設定|共用設定)】[：:\s]*([\s\S]*)', intro)
    outline_head = setup_match.group(1).strip() if setup_match else intro
    for idx, (m, win) in enumerate(zip(matches, windows)):
        s_sec = int(m.group(1)) * 60 + int(m.group(2))
        e_sec = int(m.group(3)) * 60 + int(m.group(4))
        if s_sec != win['start'] or e_sec != win['end']:
            return None
        title = (m.group(5) or f'第 {idx + 1} 段').strip()[:60]
        body_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(story)
        body = story[m.end():body_end].strip()
        raw_lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
        shots = []
        ending_note = ''
        for ln in raw_lines:
            if re.match(r'^(?:段尾接續|接續|交棒)[：:]', ln):
                ending_note = re.sub(r'^(?:段尾接續|接續|交棒)[：:]\s*', '', ln).strip()
                continue
            clean = re.sub(r'^[-*•]\s*|^鏡頭\s*\d+\s*', '', ln).strip()
            voice = re.fullmatch(r'(S[1-8])\s*[：:]\s*(.{1,120})', clean, re.I)
            if voice and shots:
                line = voice[2].strip()
                if line.startswith(('「','『','“','"')) and line.endswith(('」','』','”','"')):
                    line = line[1:-1]
                spoken = f'{voice[1].upper()}：「{line}」'
                if len(shots[-1]['action']) + len(spoken) + 1 > 500:
                    return None
                shots[-1]['action'] = shots[-1]['action'].rstrip('。 ') + '。' + spoken
                continue
            parts = [p.strip() for p in re.split(r'[｜|]', clean) if p.strip()]
            if len(parts) >= 2 and re.search(r'\d+:\d+', parts[0]):
                cut_str = parts[0]
                rest = '｜'.join(parts[1:])
                cam_split = re.split(r'[：:]', rest, maxsplit=1)
                if len(cam_split) == 2 and len(cam_split[0]) <= 40:
                    camera_str, action_str = cam_split[0].strip(), cam_split[1].strip()
                else:
                    camera_str, action_str = '動態跟拍', rest
                shots.append({
                    'action': action_str[:500],
                    'camera': camera_str[:360],
                    'cut': cut_str[:200],
                })
            elif clean:
                shots.append({
                    'action': clean[:500],
                    'camera': '依動作路徑動態跟拍',
                    'cut': f'本段第 {len(shots) + 1} 鏡',
                })
        if not shots:
            return None
        shots = shots[:5]
        if not ending_note:
            ending_note = shots[-1]['action'][-180:]
        act_obj = _act({'title': title, 'shots': shots, 'ending': ending_note[:360]})
        parsed_acts.append(act_obj)
        beats.append(f"{title}：{shots[0]['action'][:160]}"[:400])
    summary_text = (outline_head[:1200] + '\n' if outline_head else '') + ' / '.join(a['title'] for a in parsed_acts)
    return _text(summary_text, 2000), beats, parsed_acts


def _ask(system, context, slot_images=None):
    guide = agent.auto_matched_style_guide(json.dumps(context, ensure_ascii=False))
    full_system = (
        system + '\n請只輸出單一合法 JSON 物件，不要加任何前後說明文字。\n'
        + TRADITIONAL_CHINESE + '\n' + STORYBOARD_CRAFT_RULES + '\n' + MOTION_COVERAGE_ZH + guide
    )
    user_msg = {'role': 'user', 'content': json.dumps(context, ensure_ascii=False)}
    messages = agent._attach_vision_to_messages(
        [{'role': 'system', 'content': full_system}, user_msg],
        slot_images,
    )
    if agent._token_count(messages) + 4096 > agent.CONTEXT_SOFT_LIMIT:
        raise ValueError('分鏡輸入超出上下文預算。')
    response = agent._json_request('/v1/chat/completions', {
        'model': 'bonsai27b', 'messages': messages, 'max_tokens': 4096,
        'temperature': .65, 'top_p': .95, 'min_p': .05,
        'cache_prompt': True,
        'chat_template_kwargs': {'enable_thinking': True},
        'reasoning_budget_tokens': 1024,
        'reasoning_budget_message': agent.BUDGET_MESSAGE,
    })
    choice = response['choices'][0]
    if choice.get('finish_reason') == 'length':
        raise ValueError('分鏡回覆截斷。')
    return _extract_json(choice['message'].get('content'))


def _shot(shot):
    if not isinstance(shot, dict):
        raise ValueError('鏡頭格式不正確。')
    return {
        'action': _text(shot.get('action'), 500),
        'camera': _text(shot.get('camera'), 360),
        'cut': _text(shot.get('cut'), 200),
    }


def _text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError('分鏡欄位空白或過長。')
    value = ' '.join(value.split())
    return value


def _act(value):
    shots = value.get('shots')
    if not isinstance(shots, list) or not 1 <= len(shots) <= 5:
        raise ValueError('每段須有 1–5 鏡。')
    act = {'title': _text(value.get('title'), 60), 'shots': [_shot(row) for row in shots],
           'ending': _text(value.get('ending'), 360)}
    if 'continuity_changes' in value:
        act['continuity_changes'] = notebook.normalize(value['continuity_changes'])
    return act


def _record(act, incoming, fallback=None):
    changes = act.pop('continuity_changes', fallback or {})
    note = notebook.entry(incoming, changes)
    if note['start'] or note['changes']:
        act['continuity'] = note
    else:
        act.pop('continuity', None)
    return act


def _next_state(act, phase):
    return (act or {}).get('continuity', {}).get(phase, {})


def _audit_handoff(act, incoming, previous_ending='', local_cue=''):
    # No reference images and no long chat/outline: audit the observable seam.
    # The draft's proposed deltas are not trusted as proof of what happened.
    note = act.get('continuity', {})
    if not note:
        return act
    result = _ask(
        '你是場記稽核員，不是編劇。只核對本段第一鏡與前段段尾/入段場記是否接得上，再從已寫的鏡頭核對段尾。'
        '物件的持有人、左右手、接觸位置、正在進行的動作與進度（拿起、夾著、已沾墨、未蓋章；食材生熟、是否翻面/刷醬/上桌）'
        '都須交接。即使原草稿沒寫進變更表，只要鏡頭已發生就要補進；物件沒放回就不可記已歸位。'
        '用同一 key 記物件本身的最終狀態，一件一筆，不得補畫面沒發生的事。明確指定時空轉場不算矛盾。'
        '只回 JSON：opening_conflict（無矛盾回空字串；有時寫清楚哪一件物品或動作在哪裡衝突），'
        'continuity_changes（本段完整且已核對的變更表，沿用 incoming 的穩定 key）。' + notebook.NOTEBOOK_RULE,
        {'incoming_continuity': incoming, 'previous_ending': previous_ending, 'local_cue': local_cue,
         'shots': [s['action'] for s in act['shots']], 'ending': act['ending'],
         'proposed_changes': note['changes']},
    )
    conflict = result['opening_conflict']
    if not isinstance(conflict, str):
        raise ValueError('場記稽核未回傳開場檢查。')
    if conflict.strip():
        raise ValueError('跨段接縫不一致：' + _text(conflict, 360))
    act['continuity_changes'] = notebook.normalize(result['continuity_changes'])
    return _record(act, incoming)


def _retry_handoff(make):
    correction = ''
    for trial in range(2):
        try:
            return make(correction)
        except (ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
            if trial:
                raise
            correction = str(exc)[:450]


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


def _authored_segment_hints(story, count):
    # Accept only a complete consecutive set of explicit segment cues.
    # Unlabelled rough briefs still use the director's generated outline and beats.
    markers = list(re.finditer(r'(?m)(?:^|(?<=[。；;]))[ \t]*第\s*([一二三四五六七八九十]|\d{1,2})\s*段[：: \t]?', story))
    numbers = dict(zip('一二三四五六七八九十', range(1,11)))
    for start in range(len(markers)-count, -1, -1):
        group = markers[start:start+count]
        if [int(m[1]) if m[1].isdigit() else numbers[m[1]] for m in group] != list(range(1,count+1)):
            continue
        hints = [story[m.end():markers[start+i+1].start() if start+i+1 < len(markers) else len(story)].strip()
                 for i,m in enumerate(group)]
        if all(hints):
            return [h[:1600] for h in hints]
    return []


def _run(root, table, data, gpu_lock, outline_only):
    try:
        agent.ensure_bonsai_warm()
        plan = data['current']
        dramaturgy = drama.enabled(plan)
        slot_images = agent.resolve_slot_images(plan['settings'].get('image_slots'))
        ask = (lambda sys_p, ctx: _ask(sys_p, ctx, slot_images)) if slot_images else _ask
        if plan.get('revision'):
            rev = plan['revision']
            index = rev['act']
            old = plan['acts'][index]
            incoming = plan['acts'][index - 1]['ending'] if index else ''
            next_act = plan['acts'][index + 1] if index + 1 < len(plan['acts']) else None
            current_state = (_next_state(plan['acts'][index-1], 'end') if index
                             else plan.get('continuity_start', {}))
            context = {'instruction': rev['instruction'], 'act': old, 'shot_index_zero_based': rev['shot'],
                       'incoming_continuity': current_state,
                       'window': plan['windows'][index], 'incoming': incoming, 'next_act': next_act,
                       **({'stage_anchor': plan.get('stage_anchor', '')} if dramaturgy else {}),
                       'outline': plan['outline'], 'shared': plan['settings']['kitchen_shared_setup']}
            raw_revision_fields = set()
            if rev['shot'] is None:
                updated = _retry(lambda: _act(ask(
                    '修訂指定 ACT。保留時間窗、接續與角色綁定。JSON：title, shots[{action,camera,cut}], ending, '
                    'continuity_changes（修訂後本段完整的物件變更表，不保留已取消的變更）。' + notebook.NOTEBOOK_RULE
                    + (drama.ACT if dramaturgy else ''),
                    context)))
            else:
                updated = copy.deepcopy(old)
                def replace_shot():
                    raw = ask('只重寫指定鏡頭。保留其時間點與前後鏡銜接。JSON：action, camera, cut。'
                              '若此鏡改變原本段尾物件結果，另回 continuity_changes（本段完整的變更表）'
                              '與 ending（新版段尾）。單改運鏡不得提供這兩個欄位。' + notebook.NOTEBOOK_RULE, context)
                    replacement = _shot(raw)
                    if 'continuity_changes' in raw:
                        changes = notebook.normalize(raw['continuity_changes'])
                        ending = _text(raw.get('ending'), 360)
                        updated.update(continuity_changes=changes, ending=ending)
                        raw_revision_fields.add('ending')
                    return replacement
                replacement = _retry(replace_shot)
                replacement['cut'] = old['shots'][rev['shot']]['cut']
                updated['shots'][rev['shot']] = replacement
            _record(updated, current_state, _next_state(old, 'changes'))
            if rev['shot'] is None or 'ending' in raw_revision_fields:
                _audit_handoff(updated, current_state, incoming, rev['instruction'])
            changed_state = _next_state(updated, 'end') != _next_state(old, 'end')
            if next_act and changed_state:
                # Propagate only across the affected boundary; stop as soon as the old end-state is restored.
                previous = updated
                for j in range(index + 1, len(plan['acts'])):
                    previous_act = plan['acts'][j]
                    next_context = {'act': previous_act, 'incoming': previous['ending'],
                                    'incoming_continuity': _next_state(previous, 'end'),
                                    'old_incoming_continuity': _next_state(previous_act, 'start'),
                                    'window': plan['windows'][j], 'outline': plan['outline']}
                    def repair_state():
                        raw = ask('只修訂與新場記衝突的內容。保留未受影響的動作、台詞、鏡頭數、運鏡及時間，'
                                  '不得重演上一段。權威：incoming_continuity；舊大綱或舊稿不覆蓋它。'
                                  'JSON：title, shots[{action,camera,cut}], ending, continuity_changes。'
                                  + notebook.NOTEBOOK_RULE, next_context)
                        act = _act(raw)
                        if len(act['shots']) != len(previous_act['shots']):
                            raise ValueError('場記重接不得更動鏡數。')
                        act = _record(act, next_context['incoming_continuity'], _next_state(previous_act, 'changes'))
                        return _audit_handoff(act, next_context['incoming_continuity'], next_context['incoming'])
                    previous = plan['acts'][j] = _retry(repair_state)
                    if _next_state(previous, 'end') == _next_state(previous_act, 'end'):
                        break
            elif next_act and updated['ending'] != old['ending']:
                # Keep the following act's own ending so later acts stay valid.
                next_context = dict(context, incoming=updated['ending'], act=next_act)
                opening = _retry(lambda: _shot(ask(
                    '只改下一段的第一鏡，接起新的上段結尾並保留原切點。JSON：action, camera, cut。', next_context)))
                opening['cut'] = next_act['shots'][0]['cut']
                plan['acts'][index + 1]['shots'][0] = opening
            plan['acts'][index] = updated
            del plan['revision']
            _save(root, table, data)
        authored = _parse_authored_draft(plan['story'], plan['windows']) if not plan.get('revision') else None
        if not plan['outline']:
            if authored is not None:
                plan['outline'], plan['beats'], _ = authored
            else:
                def outline():
                    result = ask(
                        '寫全片大綱與逐段事件。若 story 已包含具體分鏡與招式運鏡，完整吸收保留其精華與場景設定，勿退化成空泛摘要。'
                        '時間窗由程式固定。只回 JSON：outline（字串），beats（每個時間窗一個具體事件與視覺亮點字串），'
                        'continuity_start（第一段開場服裝道具表，無確定物件就回 {}，不要提前填段尾狀態）。'
                        + notebook.NOTEBOOK_RULE + (drama.OUTLINE if dramaturgy else ''),
                        {'story': plan['story'], 'settings': plan['settings'], 'windows': plan['windows']})
                    beats = result['beats']
                    if not isinstance(beats, list) or len(beats) != len(plan['windows']):
                        raise ValueError('大綱的事件數量與時間窗不同。')
                    return (_text(result['outline'], 2000), [_text(beat, 400) for beat in beats],
                            notebook.normalize(result.get('continuity_start', {})),
                            drama.anchor(result.get('stage_anchor')) if dramaturgy else '')
                plan['outline'], plan['beats'], plan['continuity_start'], stage_anchor = _retry(outline)
                if stage_anchor:
                    plan['stage_anchor'] = stage_anchor
            _save(root, table, data)
        if outline_only:
            data['state'] = 'outlined'
            return
        if authored is not None and not plan['acts']:
            plan['acts'] = authored[2]
            _save(root, table, data)
        hints = _authored_segment_hints(plan['story'], len(plan['windows']))
        for i in range(len(plan['acts']), len(plan['windows'])):
            current_state = (_next_state(plan['acts'][-1], 'end') if plan['acts']
                             else plan.get('continuity_start', {}))
            context = {'outline': plan['outline'], 'beat': plan['beats'][i],
                       'author_current_act': hints[i] if hints else '',
                       'source_draft': '' if hints else plan['story'][:4000],
                       'next_beat_do_not_perform': (hints[i+1] if hints else plan['beats'][i+1]) if i+1 < len(plan['windows']) else '',
                       'window': plan['windows'][i], 'shared': plan['settings']['kitchen_shared_setup'],
                       'slots': plan['settings']['image_slots'],
                       'incoming': plan['acts'][-1]['ending'] if plan['acts'] else '',
                       'incoming_continuity': current_state,
                       **({'stage_anchor': plan.get('stage_anchor', '')} if dramaturgy else {}),
                       'final_act': i == len(plan['windows']) - 1}
            def write_one(repair_feedback):
                raw = ask(
                '只寫本段（建議 3–4 鏡）；有 author_current_act 時以它為准，只用本段指定動作與台詞。'
                '大綱、上一段尾巴與 next_beat_do_not_perform 只用來銜接，不得重演或偷跑下一段動作和台詞。'
                '跨鏡延續同一動作，中段保留未完動勢給下一段接續，不擅自加片尾定格。'
                '嚴禁相鄰鏡頭重複句型或空泛對拳，具體寫出招式力學、服裝風塵反應與多變焦段運鏡。'
                'incoming_continuity 是段首先決狀態；優先於大綱、共同設定與參考圖內舊服裝，除非有本段明確轉場或換裝。'
                '回 JSON：title, shots[{action,camera,cut}], ending, continuity_changes（無則 {}）。'
                '段尾未完成的操作也要交接到 continuity_changes，具體寫出物件在哪、誰拿著、已做到哪一步，'
                '例如已夾住並沾墨但尚未蓋章；不得提前寫成已歸位。'
                '每個 cut 寫段內秒數與動作切點。' + notebook.NOTEBOOK_RULE
                + (drama.ACT if dramaturgy else ''),
                dict(context, repair_feedback=repair_feedback))
                act = _record(_act(raw), current_state)
                return _audit_handoff(act, current_state, context['incoming'],
                                      context['author_current_act'] or context['beat'])
            plan['acts'].append(_retry_handoff(write_one))
            _save(root, table, data)
        build_request(plan)
        data['state'] = 'ready'
    except Exception as exc:
        if previous := data.get('previous'):
            data = dict(previous, error=f'新版沒寫成，保留原稿。{exc}')
        else:
            data.update(state='failed', error=str(exc))
    finally:
        with LOCK:
            try:
                data.pop('previous', None)
                _write(root, table, data)
            finally:
                RUNNING.discard(table)
                gpu_lock.release()
            if data['state'] == 'ready' and data['current'].get('prompt_test'):
                _start_simulation_locked(root, table, data)


def _start_simulation_locked(root, table, data, preview=False):
    from banana_mv import film
    plan = data['current']
    key = 'preview_job_id' if preview else 'test_job_id'
    if not plan.get('imported_script' if preview else 'prompt_test') or data['state'] != 'ready' or plan.get('job_id'):
        raise ValueError('只有完整未拍的分鏡才能備稿。')
    from banana_mv import server as app
    try:
        if plan.get(key):
            prior = app.read_state(plan[key])
            if (not prior.get('prompt_test') or prior['request'].get('storyboard_version') != plan['version']):
                raise ValueError('備稿版號不符，不會改動原有提示詞。')
            if prior.get('status') == 'simulation_ready':
                return
            if app.GPU_LOCK.locked() and prior.get('status') in (
                    'planning_story', 'preparing_h3', 'running', 'simulating_render'):
                return
            film.resume_prompt_test(plan[key], plan['version'])
        else:
            job = film.start(build_request(plan), prompt_test=True)
            plan[key] = job['id']
        data.pop('test_error', None)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        data['test_error'] = str(error)
    _write(root, table, data)


def begin(root, body, gpu_lock):
    table = body.get('table')
    action = body.get('action')
    with LOCK:
        existing = _read(root, table)
        if table in RUNNING:
            raise ValueError('正在寫這桌的分鏡。')
        if existing and existing['state'] == 'writing' and existing.get('previous'):
            existing = dict(existing['previous'], error='新版沒寫成，保留原稿。寫稿已中斷。')
        if action == 'import_script':
            from film_v2.teppan_act_import import DIVIDER, SCRIPT_TAIL, import_setup, script_rows, parse
            from film_v2.teppan_specs import cap_for_width
            raw = body.get('story')
            settings = dict(body['settings'])
            if not isinstance(raw, str) or not raw.strip() or len(raw) > 30000:
                raise ValueError('ACT 原稿最多 30000 字。')
            settings.pop('prompt', None)
            settings.pop('kitchen_menu', None)
            cap = cap_for_width(settings['aspect'], settings['width'])
            picked = settings.get('fixed_segment_seconds')
            settings['kitchen_shared_setup'] = str(settings.get('kitchen_shared_setup', '')).strip()
            rows = script_rows(raw)
            first = rows[0] if rows else None
            append = first and int(first[1]) != 1
            current = existing['current'] if existing else None
            if current and current.get('job_id'):
                raise ValueError('這桌已開拍；請在新桌匯入完整 ACT 原稿。')
            if append and (not current or not current.get('imported_script') or existing['state'] != 'ready'):
                raise ValueError('這桌還沒有前一段；請先匯入 ACT01，或一次貼上完整稿。')
            if append and any(settings.get(k) != current['settings'].get(k)
                              for k in ('aspect','width','sampling_steps','image_slots','mode','sound_mode','kitchen_shared_setup')):
                raise ValueError('續匯入前請保持同一桌的拍攝設定與角色圖。')
            if first and not append:
                intro = import_setup(raw[:first.start()])
                if intro:
                    settings['kitchen_shared_setup'] = '\n\n'.join(dict.fromkeys(
                        x for x in [settings['kitchen_shared_setup'], intro] if x))
            source = re.sub(r'\n[ \t]*`{3}\s*$', '', raw.strip())
            if trailer := SCRIPT_TAIL.search(source):
                global_notes = DIVIDER.sub('', source[trailer.start():]).strip()
                settings['kitchen_shared_setup'] = '\n\n'.join(dict.fromkeys(
                    x for x in [settings['kitchen_shared_setup'], global_notes] if x))
            prior = current['windows'] if append else []
            windows, acts = parse(source, cap, prior, picked if picked in (5, 10, 15) and picked <= cap else None,
                                  shared_setup=settings['kitchen_shared_setup'])
            windows = prior + windows
            settings['segment_seconds'] = next(n for n in (5, 10, 15)
                                                if max(row['end']-row['start'] for row in windows) <= n)
            acts = (current['acts'] if append else []) + acts
            settings['max_seconds'] = windows[-1]['end']
            settings['composer_seconds'] = str(body.get('composer_seconds', 'auto'))
            story = current['story'] + '\n\n' + raw.strip() if append else raw.strip()
            if len(story) > 30000:
                raise ValueError('合併後的 ACT 原稿超過 30000 字。')
            history = list(existing['history']) + [current] if existing else []
            plan = dict(version=uuid.uuid4().hex, story=story, outline='', acts=acts, windows=windows,
                        imported_script=True, prompt_test=False, settings=settings)
            data = dict(state='ready', current=plan, history=history[-12:])
            build_request(plan)
            _write(root, table, data)
            if body.get('preview') is True:
                _start_simulation_locked(root, table, data, preview=True)
            return status(root, table)
        if action == 'preview_h3':
            if not existing or body.get('version') != existing['current']['version']:
                raise ValueError('請切回目前版本再備稿。')
            _start_simulation_locked(root, table, existing, preview=True)
            return status(root, table)
        if action == 'simulate':
            if not existing or body.get('version') != existing['current']['version']:
                raise ValueError('請打開目前的試寫分鏡。')
            _start_simulation_locked(root, table, existing)
            return status(root, table)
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
            history = list(existing['history']) if existing else []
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
                plan.pop('test_job_id', None)
            elif action == 'start':
                settings = dict(body['settings'])
                settings.pop('prompt', None)
                settings.pop('kitchen_menu', None)
                if settings.get('width') is not None:
                    from film_v2.teppan_specs import cap_for_width
                    cap = cap_for_width(settings.get('aspect', '16:9'), settings['width'])
                    if settings['segment_seconds'] > cap:
                        raise ValueError(f'這個解析度每段最多 {cap} 秒。')
                raw_story = body.get('story')
                if not isinstance(raw_story, str) or not raw_story.strip() or len(raw_story) > 12000:
                    raise ValueError('分鏡欄位空白或過長。')
                prompt_test = body.get('prompt_test', False)
                if type(prompt_test) is not bool:
                    raise ValueError('試寫模式須為勾選值。')
                plan = {'story': raw_story.strip(), 'outline': '', 'acts': [], 'prompt_test': prompt_test,
                        'settings': settings, 'drama_card': drama.VERSION,
                        'windows': timeline(settings['max_seconds'], settings['segment_seconds'])}
            else:
                raise ValueError('未知的分鏡操作。')
            plan['version'] = uuid.uuid4().hex
            data = {'state': 'writing', 'current': plan, 'history': history}
            if existing and existing['state'] in ('outlined', 'ready', 'stale'):
                data['previous'] = existing
        if not gpu_lock.acquire(blocking=False):
            raise ValueError('GPU 正忙，請等目前的工作完畢。')
        try:
            outline_only = ((action == 'start' and not data['current'].get('prompt_test'))
                            or (action == 'resume' and data.get('outline_only', False)))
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
    hints = _authored_segment_hints(plan.get('story',''), len(plan['windows']))
    fixed = re.sub(r'@(?:圖片|图片|image)\s*(\d+)', lambda m: f'<Picture {int(m[1])}>',
                   plan['settings'].get('kitchen_shared_setup',''), flags=re.I)
    from banana_mv.direction_contract import authored_dialogue
    for i, (window, act) in enumerate(zip(plan['windows'], plan['acts'])):
        lines = [f"【{clock(window['start'])} - {clock(window['end'])}】 — {act['title']}"]
        for number, shot in enumerate(act['shots'], 1):
            action = ' '.join(shot['action'].splitlines())
            if act.get('script_only'):
                lines.extend(('當段劇情（原稿未指定鏡頭或切點，依動作與台詞安排分鏡）：', shot['action']))
            else:
                lines.append(f"鏡頭 {number}｜動作：{action}｜運鏡：{shot['camera']}｜切點：{shot['cut']}")
            for spoken in shot.get('spoken', []):
                if 'name' in spoken:
                    delivery = f"（{spoken['delivery']}）" if spoken['delivery'] else ''
                    lines.append(f"指定具名對白：{spoken['name']}{delivery}：「{spoken['line']}」")
                else:
                    lines.append(f"指定對白：{spoken['role']}：「{spoken['line']}」")
        if hints and plan['settings'].get('sound_mode') != 'ambient':
            # The user's named action is the authority; the model may paraphrase
            # or omit the actor name inside a prose camera direction.
            for lock in authored_dialogue(hints[i], fixed):
                lines.append(f"指定對白：{lock.get('role') or lock['speaker']}：「{lock['line']}」")
        lines.append('段尾接續：' + act['ending'])
        parts.append('\n'.join(lines))
    menu = '\n\n'.join(parts)
    request = dict(plan['settings'], kitchen_mode=True, kitchen_menu=menu, storyboard_version=plan['version'],
                   teppan_h3_27b=True)
    if plan.get('imported_script') and request.get('visual_style', '真人電影') == '真人電影':
        from film_v2.teppan_h3 import authored_3d
        if authored_3d(request.get('kitchen_shared_setup'), menu):
            request['visual_style'] = '動畫'
    if plan.get('imported_script') or plan['settings'].get('fixed_segment_seconds'):
        request['teppan_exact_act_times'] = True
    if drama.enabled(plan):
        request['teppan_drama_card'] = drama.VERSION
        request['teppan_stage_anchor'] = drama.anchor(plan.get('stage_anchor'))
    if any(act.get('continuity') for act in plan['acts']):
        request['storyboard_continuity'] = [act.get('continuity') for act in plan['acts']]
    request['storyboard_estimated_seconds'] = request.pop('composer_seconds', 'auto') == 'auto'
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
        if plan.get('prompt_test'):
            raise ValueError('這是試寫分鏡，沒有送出 H3。正式拍攝請使用一般分鏡。')
        if plan.get('job_id'):
            return {'id': plan['job_id']}
        req = build_request(plan)
    with LOCK:
        data = _read(root, table)
        if not data or data['state'] != 'ready' or body.get('version') != data['current']['version']:
            raise ValueError('請確認目前已完成的分鏡版本。')
        plan = data['current']
        if plan.get('job_id'):
            return {'id': plan['job_id']}
        if plan.get('imported_script') and plan.get('preview_job_id'):
            from banana_mv import server as app
            preview = app.read_state(plan['preview_job_id'])
            if (not preview.get('prompt_test') or preview['status'] != 'simulation_ready' or
                    preview['request'].get('storyboard_version') != plan['version']):
                raise ValueError('請先等這版的 27B 六欄備好，再開拍。')
            req['verified_teppan_preview'] = preview['id']
        job = start(req)
        plan['job_id'] = job['id']
        _write(root, table, data)
        return job
