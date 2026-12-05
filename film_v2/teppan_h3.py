"""Bonsai 27B-only H3 staging for confirmed Teppan storyboards.

The entire batch is written and checked before cast fitting or H3 generation.
A failed stage never falls back to the 9B rewrite node.
"""
from collections import Counter
import base64
import hashlib
import io
import json
from pathlib import Path
import re

from banana_mv import server as app
from banana_mv.direction_contract import authored_dialogue, validate_authored_dialogue, validate_h3_sections
from banana_mv.film_continuity import fit_chain5_delivery, motion_prefix, opens_with_cut, previous_clip_index
from banana_mv.scene_state import atomic_json
from film_v2 import teppan_agent as agent


WRITER_ID = 'bonsai27b-h3-batch-v3'
_CJK = re.compile(r'[\u2e80-\u9fff\u3040-\u30ff\uac00-\ud7af]')
_DIALOGUE = re.compile(r'<d>(.*?)</d>', re.S | re.I)
_SHOT = re.compile(r'^[ \t]*\[Shot[ \t]+([0-9]+)\]', re.M)
_AUTHORED_SHOT = re.compile(r'^[ \t]*鏡頭[ \t]+([0-9]+)[ \t]*[｜|]', re.M)
_SCRIPT_ONLY = '當段劇情（原稿未指定鏡頭或切點'
_LANGUAGE_LABEL = re.compile(r'^\s*\[[^\]\n]+\]\s*')
_EXPLICIT_DIALOGUE = re.compile(
    r'(?<![A-Za-z0-9])(S[1-8]|NPC[0-9]+)(?:\s*[（(][^）)\n]+[）)])?\s*[：:]\s*「([^」]+)」',
    re.I,
)
_AUDIO_DIALOGUE = re.compile(
    r'Audio\s*[：:]\s*\[\s*(S[1-8]|NPC[0-9]+)\s*[｜|][^\]]*\]\s*「([^」]+)」',
    re.I,
)
_NAMED_DIALOGUE = re.compile(
    r'(?m)^指定具名對白[：:]([^（：:\n]+)(?:（([^）\n]+)）)?[：:]「([^」\n]+)」')
_EXACT_NAME = re.compile(r'^\s*<Subject (\d+)>\s*(?:is\s+|[—:]\s*)([\u3400-\u9fff・·]{2,12})(?=[\s,，:：;；.]|$)', re.M)
_VOICE = re.compile(r'\((S\d+)\)', re.I)
_ROLE_CODE = re.compile(r'(?<![A-Za-z0-9])S\d+(?![A-Za-z0-9])', re.I)
_SUBJECT_TAG = re.compile(r'<Subject (\d+)>', re.I)
_H3_SHOT_BODY = re.compile(
    r'^[ \t]*detailed_description[ \t]*:[ \t]*(.*?)^[ \t]*overall_soundscape[ \t]*:',
    re.M | re.S,
)


# The external H3 guide numbers voices by order of first speech. Teppan's
# commissioned S IDs must instead survive every shot, clip and retake.
TEPPAN_H3_GUIDE = (
    'Write these six nonempty H3 sections in order: subject_definitions, summary, retention_analysis, '
    'detailed_description, overall_soundscape, non_diegetic_music. Put each field heading on its own line '
    'with a colon. Define stable <Subject N> identities and bind only supplied <Picture N> references. '
    'Start each shot on its own line with [Shot N]. Leave Shot 1 untimed; subsequent shots start with '
    'At MM:SS.mmm, using clip-local times. For speech write <Subject N> (Sx) says, <d>[Language] text</d>. '
    'Use the authored S ID throughout, regardless of speaking order; Subject and Picture numbering do '
    'not determine voice IDs. For speakers without an authored S ID use a distinct stable unused tag. '
    'Reserve voice tags for actual speech in shot prose. Keep SFX and ambience in overall_soundscape '
    'and any commissioned score in non_diegetic_music; use N/A when no music is requested.'
)
_3D_STYLE = re.compile(r'(?i)3D[ \t]*(?:動畫|卡通|渲染|風格|animation|animated|render(?:ed|ing)?)')


def authored_3d(*texts):
    return any(_3D_STYLE.search(text) for text in texts if text)


_CAST_SECTION = re.compile(r'^【(?:固定角色設定|角色設定|角色代號|角色表|人物設定)】')
_SETTING_BOUNDARY = re.compile(
    r'^(?:#{1,6}\s|[━─]{3,}|【(?:全片|道具|場景|場地|背景|環境|風格|畫風|BGM|SFX|音效|音樂)|(?:全片[^：:]*|道具|場景|場地|背景|環境|風格|畫風|BGM|SFX|音效|音樂)[：:])', re.I)
_ROLE_ROW = re.compile(
    r'^(?:[-*•]\s*)?(?:【\s*)?(?:(?:<Picture (\d+)>\s*[=＝]\s*)?)'
    r'(S[1-8]|NPC\d+)(?![A-Za-z0-9])(?:[ \t]*[=＝:：]?[ \t]*)'
    r'([\u3400-\u9fff・·／/]{2,32})?', re.I)
_NAMED_ROW = re.compile(r'^(?:[-*•]\s*|\d+[.、）)]\s*)?(?:【)?([\u3400-\u9fff・·]{2,12})(?:[：:（(]|】|$)')


def local_reference_settings(fixed, brief, hidden):
    """Project structured cast rows onto local performers, preserving other settings."""
    from banana_mv.film import _CAST_BINDING, _CAST_ROLE, _NOT_ONSCREEN, _ROLE_RANGE, scene_pictures
    unquoted = re.sub(r'「[^」\n]*」|『[^』\n]*』', '「」', brief)
    local = _NOT_ONSCREEN.sub('', unquoted)
    # An explicit speech or sound cue can need an actor who never appears.
    local += '\n' + '\n'.join(row for row in unquoted.splitlines() if re.search(
        r'指定(?:具名)?對白|Audio[：:]|幕外|畫外|旁白|同期|不入鏡.{0,12}(?:說|喊|問)', row, re.I))
    roles = {role.upper() for role in re.findall(r'(?<![A-Za-z0-9])(?:S[1-8]|NPC\d+)(?![A-Za-z0-9])', local, re.I)}
    for first, last in _ROLE_RANGE.findall(local):
        roles.update(f'S{role}' for role in range(int(first), int(last) + 1))
    pictures = set(re.findall(r'<Picture (\d+)>', local))
    cast_bindings = {name: (number, role.upper()) for number, name, role in _CAST_ROLE.findall(fixed)}
    role_names = {role: name for name, (_, role) in cast_bindings.items()}
    scenes = scene_pictures(fixed)
    lines = []
    in_cast = False
    keep_actor = None

    def named_here(name):
        return any(alias and alias in local for alias in re.split(r'[/／]', name))

    for line in fixed.splitlines():
        entry = line.strip()
        if _CAST_SECTION.match(entry):
            in_cast, keep_actor = True, None
        else:
            binding = _CAST_BINDING.search(entry)
            role_row = _ROLE_ROW.match(entry)
            named = _NAMED_ROW.match(entry) if in_cast else None
            if binding and int(binding[1]) not in scenes:
                number, name = binding.groups()
                role = cast_bindings.get(name, (None, None))[1]
                keep_actor = (int(number) not in hidden
                              and (number in pictures or role in roles or named_here(name)))
            elif role_row:
                number, role, name = role_row.groups()
                role = role.upper()
                keep_actor = role in roles or number in pictures or named_here(role_names.get(role, name or ''))
            elif binding or _SETTING_BOUNDARY.match(entry):
                in_cast, keep_actor = False, None
            elif named:
                keep_actor = named_here(named[1])
            elif not entry or entry.startswith('【'):
                in_cast, keep_actor = (in_cast and not entry), None
        if keep_actor is not False:
            lines.append(line)
    return '\n'.join(lines).strip()


def _jpeg_data_url(image):
    buffer = io.BytesIO()
    image.convert('RGB').save(buffer, format='JPEG', quality=88)
    return 'data:image/jpeg;base64,' + base64.b64encode(buffer.getvalue()).decode('ascii')


def rewrite_bonsai(_cfg, system, parts, request_id):
    """Reuse the already warm Bonsai llama-server, not the chat agent's tool loop."""
    instructions = (
        '\nH3 DELIVERABLE CONTRACT: Return ONLY the six native H3 sections, with '
        'the English field names in canonical order. Start each real shot on its own '
        'line with [Shot N] in detailed_description, in order starting from 1. '
        'Ordinary role labels and descriptions must be English, even if the source is Chinese. '
        'With no attached reference, describe the visual in words and do not invent Picture tags. '
        'Translate the approved event into observable English blocking, motion, camera '
        'and sound. Preserve authored shots and cut points; if the ACT explicitly has no '
        'authored shots, choose cuts within its time window without changing the story. '
        'Do not invent, remove or reassign characters, dialogue, props or outcomes. '
        'Keep explicitly scripted NPC lines in the designated NPC voice, without inventing a Picture tag. '
        'Replace abstract choreography and technical '
        'jargon with visible body mechanics, camera placement and reactions. '
        'Directions and cinematography must be in English. Keep Chinese only where '
        'it is an explicitly commissioned spoken line inside <d>...</d>, or an '
        'established character proper name; never silently translate or omit dialogue. '
        'Translate prop and dish names into concrete English visuals in every field outside <d>. '
        'Subject numbers, Picture numbers, and authored S voice IDs are independent. '
        'For example, <Subject 1> (S7) says is valid for S7. Do not also write S1 or duplicate bare S codes. '
        'The local task seconds override any obsolete total-second wording in the '
        'approved commission. Picture indices in the request have already been mapped '
        'by Python; do not shift them again. <Picture 1> when marked as a future '
        'continuation frame is not a speaking actor. No markdown fences.'
    )
    return complete_bonsai(system + instructions, parts)


def complete_bonsai(system, parts):
    """Send the caller's own output contract to the warm multimodal writer."""
    content = []
    for kind, value in parts:
        if kind == 'text':
            content.append({'type': 'text', 'text': str(value)})
        elif kind == 'image':
            content.append({'type': 'image_url', 'image_url': {'url': _jpeg_data_url(value)}})
        else:
            raise ValueError('27B 收到不支援的提示詞素材。')
    response = agent._json_request('/v1/chat/completions', {
        'model': 'bonsai27b',
        'messages': [{'role': 'system', 'content': system},
                     {'role': 'user', 'content': content}],
        'max_tokens': 8192, 'temperature': .35, 'top_p': .9, 'min_p': .05,
        'cache_prompt': True,
        'chat_template_kwargs': {'enable_thinking': True},
        'reasoning_budget_tokens': 1024,
        'reasoning_budget_message': agent.BUDGET_MESSAGE,
    }, timeout=300)
    choices = response.get('choices') or []
    if not choices:
        raise ValueError('27B 沒有回傳內容。')
    choice = choices[0]
    if choice.get('finish_reason') == 'length':
        raise ValueError('27B 稿件被輸出上限截斷。')
    result = choice.get('message', {}).get('content')
    if not isinstance(result, str) or not result.strip():
        raise ValueError('27B 正式稿為空，可能只輸出了思考內容。')
    return result


def _known_names(job, seg, prompt=''):
    fixed = seg.get('fixed_reference_settings') or job.get('shared_setup') or ''
    names = {entry['name'] for entry in named_dialogue(seg['director_plan']['event'])}
    names.update(m.group(1) for m in re.finditer(
        r'(?m)^\s*<Picture\s+\d+>\s*[=＝]\s*([^，,：:\s。；;=＝]+)', fixed
    ))
    names.update(m.group(1) for m in re.finditer(
        r'(?m)^\s*S[1-8]\s*[=＝]\s*([^，,：:\s。；;=＝]+)', fixed
    ))
    # A declared compound name can be used in full or by a slash-separated
    # alias. Do not mistake those exact aliases for leaked Chinese directions.
    names.update(part for name in tuple(names) for part in re.split(r'[/／]', name)
                 if len(part) >= 2 and _CJK.search(part))
    # An unbound textual actor can also be identified by the same short label
    # in the approved setup, the ACT itself, and a canonical subject definition.
    # This permits only that exact label, not arbitrary CJK prose.
    definitions = re.split(r'^[ \t]*summary[ \t]*:', prompt, maxsplit=1, flags=re.M)[0]
    event = seg.get('director_plan', {}).get('event', '')
    labels = re.findall(
        r'^[ \t]*<Subject[ \t]+[0-9]+>[ \t]+(?:is[ \t]+|[—:][ \t]*)'
        r'([\u2e80-\u9fff\u3040-\u30ff\uac00-\ud7af・·]{1,12})(?=[ \t,，:：；;。\n]|$)',
        definitions, re.M | re.I,
    )
    for label in labels:
        if label in event and re.search(re.escape(label) + r'(?=[ \t,，:：；;。=\n]|$)', fixed):
            names.add(label)
    return names


def _locked_lines(job, seg):
    if job['request'].get('sound_mode') == 'ambient':
        return []
    brief = seg['director_plan']['event']
    fixed = seg.get('fixed_reference_settings') or job.get('shared_setup') or ''
    if (job['request'].get('mode') == 'chain' and previous_clip_index(seg) is not None
            and not opens_with_cut(job, seg)):
        # write_prompt has reserved Picture 1 for the previous clip's end frame.
        # Validate the completed/cached prompt in exactly that picture namespace.
        picture = re.compile(r'<Picture (\d+)>')
        shifted = lambda m: f'<Picture {int(m[1]) + 1}>'
        brief = picture.sub(shifted, brief)
        fixed = picture.sub(shifted, fixed)
    return authored_dialogue(brief, fixed)


def pin_imported_cuts(prompt, commission):
    """The author's cut starts are data, not decisions for the translator."""
    starts = re.findall(r'(?m)^[ \t]*鏡頭[ \t]+[0-9]+[｜|][^\n]*[｜|]切點[：:](\d{2}:\d{2}(?:\.\d{1,3})?)–[^\n]*（段內）[ \t]*$', commission)
    if not starts or not (body := _H3_SHOT_BODY.search(prompt)):
        return prompt
    block = body[1]
    if len(_SHOT.findall(block)) != len(starts):
        return prompt  # The normal shot-count validator will reject it.
    def replace(match):
        index = int(match[1]) - 1
        if not 0 <= index < len(starts):
            return match[0]
        point = starts[index]
        sec, _, millis = point.partition('.')
        return f'[Shot {index + 1}]' + (f' At {sec}.{millis.ljust(3, "0")}, ' if index else ' ')
    block = re.sub(r'(?m)^[ \t]*\[Shot[ \t]+([0-9]+)\][ \t]*(?:At[ \t]+\d{1,2}:\d{2}(?:\.\d+)?[ \t]*,?[ \t]*)?', replace, block)
    return prompt[:body.start(1)] + block + prompt[body.end(1):]


def pin_imported_dialogue(prompt, locks, event=''):
    from banana_mv.direction_contract import _line_key, _definition_rows
    if not (body := _H3_SHOT_BODY.search(prompt)):
        return prompt
    refs = _definition_rows(prompt.split('summary:', 1)[0])
    binding = {}
    for lock in locks:
        key = _line_key(lock['line'])
        matches = [n for n,row in refs.items() if set(re.findall(r'<Picture \d+>', row)) == {lock['reference']}]
        if len(matches) == 1 and lock.get('role'):
            binding.setdefault(key, set()).add((matches[0], lock['role'], lock['line']))
    # NPC1–8 do not occupy the eight picture-backed S roles. Give them
    # stable distinct voice tags, but only with a uniquely named subject.
    known_keys = {key for key, items in binding.items() if len(items) == 1}
    for role, line in _scripted_lines(event):
        key = _line_key(line)
        if key in known_keys or not re.fullmatch(r'NPC[1-8]', role):
            continue
        matches = [n for n, row in refs.items()
                   if not re.search(r'<Picture \d+>', row)
                   and re.search(r'(?<![A-Za-z0-9])' + role + r'(?![A-Za-z0-9])', row, re.I)]
        if len(matches) == 1:
            binding.setdefault(key, set()).add((matches[0], 'S' + str(8 + int(role[3:])), line))
    block, chunks, cursor = body[1], [], 0
    # Replace the whole old speech cue rather than appending a second one.
    # Real writers often add "says in a ... voice" before their dialogue.
    cue = re.compile(
        r'<Subject \d+>\s*(?:\(S\d+\)\s*)?'
        r'(?P<delivery>(?:says?|asks?|whispers?|replies|speaks?)\b[^<>.!?\n]{0,220}?)?'
        r'\s*[,，：:]?\s*$', re.I,
    )
    for m in _DIALOGUE.finditer(block):
        local = _LANGUAGE_LABEL.sub('', m[1]).strip()
        mapped = binding.get(_line_key(local), ())
        if len(mapped) != 1:
            continue
        subject, role, line = next(iter(mapped))
        lead = block[cursor:m.start()]
        previous = cue.search(lead)
        delivery = (previous['delivery'] or '').strip() if previous else ''
        # Use the canonical verb checked by the attribution validator.
        delivery = re.sub(r'^\w+', 'says', delivery) if delivery else 'says'
        if previous:
            lead = lead[:previous.start()]
        chunks.append(lead.rstrip(' ,:，：'))
        chunks.append(f'\n<Subject {subject}> ({role}) {delivery}, <d>[Chinese] {line}</d>')
        cursor = m.end()
    if not chunks:
        return prompt
    return prompt[:body.start(1)] + ''.join(chunks) + block[cursor:] + prompt[body.end(1):]


def named_dialogue(event):
    source = re.split(r'(?m)^段尾接續[：:]', event, maxsplit=1)[0]
    return [{'name': name, 'delivery': delivery, 'line': line}
            for name, delivery, line in _NAMED_DIALOGUE.findall(source)]


def translate_visual_terms(prompt, job, seg):
    """Translate an exact authored dish name in visual prose, retaining its spoken form."""
    fixed = seg.get('fixed_reference_settings') or job.get('shared_setup') or ''
    term = '七福豐收飯'
    if term not in fixed and term not in seg['director_plan']['event']:
        return prompt
    # Split around complete dialogue tags so spoken text is never rewritten.
    pieces = re.split(r'(<d>.*?</d>)', prompt, flags=re.S | re.I)
    for i in range(0, len(pieces), 2):
        pieces[i] = pieces[i].replace(term, 'seven-blessing harvest rice')
    return ''.join(pieces)


def validate_voice_codes(prompt, event, locks=()):
    """Catch contradictory S codes before the imported dialogue repair can mask them."""
    from banana_mv.direction_contract import _definition_rows, _line_key, _SENTENCE_BREAK, _TAGGED
    prose = _DIALOGUE.sub('', prompt)
    declarations = _definition_rows(prose.split('summary:', 1)[0])
    codes = {}
    for subject, row in declarations.items():
        found = {code.upper() for code in _ROLE_CODE.findall(row)}
        if len(found) > 1:
            raise ValueError(f'<Subject {subject}> 有互相矛盾的角色代號：' + '、'.join(sorted(found)))
        if found:
            codes[subject] = found.pop()

    for subject, code in _TAGGED.findall(prose):
        if codes.setdefault(subject, code.upper()) != code.upper():
            raise ValueError(f'<Subject {subject}> 的角色代號矛盾：{codes[subject]} 與 {code}。')

    known = {}
    for role, line in _scripted_lines(event) + [(lock.get('role'), lock['line']) for lock in locks]:
        if role and re.fullmatch(r'S[1-8]', role):
            known.setdefault(_line_key(line), set()).add(role)
    body = _H3_SHOT_BODY.search(prompt)
    if not body:
        return
    block = body[1]
    for match in _DIALOGUE.finditer(block):
        context = _SENTENCE_BREAK.split(block[:match.start()].rstrip())[-1]
        tags = list(_VOICE.finditer(context))
        if not tags:
            continue
        # Compare the actual voice with codes in its speech cue, excluding
        # earlier comma-separated actions that may refer to another actor.
        voice = tags[-1][1].upper()
        before_voice = context[:tags[-1].start()].rstrip()
        lead = re.split(r'[,，;；]', before_voice)[-1]
        subject = _SUBJECT_TAG.findall(lead)
        mentioned = {code.upper() for code in _ROLE_CODE.findall(lead)}
        if len(subject) == 1 and subject[0] in codes:
            mentioned.add(codes[subject[0]])
        expected = known.get(_line_key(_LANGUAGE_LABEL.sub('', match[1])), set())
        if len(expected) == 1:
            mentioned.update(expected)
        if mentioned - {voice}:
            raise ValueError('說話者角色代號矛盾：' + '、'.join(sorted(mentioned | {voice}))
                             + '。請保留原稿的 S 代號，Subject 編號與 S 代號獨立。')


def _validate_named_dialogue(prompt, job, seg, entries):
    from banana_mv.direction_contract import _CAST_LINE, _CAST_ROLE_LINE, _definition_rows, _dialogue_subject, _SENTENCE_BREAK
    fixed = seg.get('fixed_reference_settings') or job.get('shared_setup') or ''
    definitions = prompt.split('summary:', 1)[0]
    subjects = _definition_rows(definitions)
    labels = _EXACT_NAME.findall(definitions)
    approved = {}
    body = _H3_SHOT_BODY.search(prompt)
    block = body[1] if body else ''
    for entry in entries:
        name = entry['name']
        references = {picture for picture, label in _CAST_LINE.findall(fixed) if label == name}
        if len(references) > 1:
            raise ValueError(f'具名講者「{name}」對應多張圖，請明示原稿講者的 S 代號。')
        roles = {role.upper() for role in re.findall(
            rf'(?mi)^[ \t]*(S[1-8])[ \t]*[=＝][ \t]*{re.escape(name)}(?=[ \t，,：:（(。]|$)', fixed)}
        if references:
            offset = int(job['request'].get('mode') == 'chain' and previous_clip_index(seg) is not None
                         and not opens_with_cut(job, seg))
            reference = f'<Picture {int(next(iter(references))) + offset}>'
            matches = {n for n, row in subjects.items() if set(re.findall(r'<Picture \d+>', row)) == {reference}}
            roles.update(role.upper() for number, role in _CAST_ROLE_LINE.findall(fixed) if number in references)
        else:
            matches = {n for n, label in labels if label == name}
        if len(matches) != 1 or len(roles) > 1:
            raise ValueError(f'具名講者「{name}」須有唯一的 <Subject N> 定義並維持原圖與 S 代號綁定。')
        approved.setdefault(entry['line'], []).append((next(iter(matches)), roles))

    delivered = Counter()
    for match in _DIALOGUE.finditer(block):
        line = _LANGUAGE_LABEL.sub('', match[1]).strip()
        if line not in approved:
            continue
        context = block[:match.start()]
        subject = _dialogue_subject(context)
        tags = _VOICE.findall(_SENTENCE_BREAK.split(context.rstrip())[-1])
        if not tags or not any(subject == n and (not roles or tags[-1].upper() in roles)
                               for n, roles in approved[line]):
            raise ValueError(f'具名台詞「{line}」講者或原稿 S 代號不符。')
        delivered[line, subject] += 1
    expected = Counter((line, subject) for line, bindings in approved.items() for subject, _ in bindings)
    if delivered != expected:
        raise ValueError('具名台詞漏掉、重複或改字，請逐字保留並交給原稿講者。')


def validate_generated(prompt, job, seg, locks=None):
    """Fail on incomplete or misbound prompts; preserve exact authored speech."""
    from banana_mv import film

    validate_h3_sections(prompt)
    locks = _locked_lines(job, seg) if locks is None else locks
    event = seg['director_plan']['event']
    validate_voice_codes(prompt, event, locks)
    film.validate_film_format(prompt, seg['seconds'], job['request']['sound_mode'], shot_headings_only=True)
    validate_authored_dialogue(prompt, locks)
    # Subject definitions and prose may refer to [Shot N] without declaring a shot.
    expected = [int(value) for value in _AUTHORED_SHOT.findall(event)]
    body = _H3_SHOT_BODY.search(prompt)
    delivered = [int(value) for value in _SHOT.findall(body[1])] if body else []
    if _SCRIPT_ONLY in event and not expected:
        if not delivered or delivered != list(range(1, len(delivered) + 1)):
            raise ValueError('27B 需為純 ACT 劇情安排連續編號的 H3 鏡頭。')
    elif not expected or expected != list(range(1, len(expected) + 1)) or delivered != expected:
        raise ValueError('27B H3 鏡數和已確認中文分鏡不同，不得合鏡或擅自增鏡。')
    if (job['request'].get('mode') == 'chain'
            and previous_clip_index(seg) is not None and not opens_with_cut(job, seg)):
        definitions = prompt.partition('summary:')[0]
        if re.search(r'<Subject\s+\d+>[^\n]*<Picture\s+1>', definitions):
            raise ValueError('尾幀 Picture 1 僅供接續，不能指派為角色。')

    named = named_dialogue(event) if job['request']['sound_mode'] != 'ambient' else []
    if named:
        _validate_named_dialogue(prompt, job, seg, named)
    _validate_scripted_text_dialogue(prompt, event, locks, job['request']['sound_mode'])
    prose = _DIALOGUE.sub('', prompt)
    for name in sorted(_known_names(job, seg, prompt), key=len, reverse=True):
        prose = prose.replace(name, '')
    conflict = _CJK.search(prose)
    if conflict:
        raise ValueError('H3 英文稿含中文導演描述（僅原角色名與指定 <d> 台詞可保留）：'
                         + prose[max(0, conflict.start()-14):conflict.start()+25]
                         + ' Use the English role description and stable <Subject N> in all sections; do not repeat the rejected Chinese phrase.')


def _scripted_lines(event):
    # The outgoing state can quote a prior line, but is not new dialogue.
    source = re.split(r'(?m)^段尾接續[：:]', event, maxsplit=1)[0]
    return [(role.upper(), line) for role, line in
            _EXPLICIT_DIALOGUE.findall(source) + _AUDIO_DIALOGUE.findall(source)]


def _validate_scripted_text_dialogue(prompt, event, locks, sound_mode):
    # Picture-backed speakers still use the strict subject/voice validator above.
    # For an explicit named line with no reference picture, check exact text
    # instead of treating it as invented or allowing arbitrary quoted prose.
    from banana_mv.direction_contract import _line_key
    explicit = [] if sound_mode == 'ambient' else [line for _, line in _scripted_lines(event)]
    named = {entry['line'] for entry in named_dialogue(event)} if sound_mode != 'ambient' else set()
    fixed = [lock['line'] for lock in locks if _CJK.search(lock['line'])]
    exact = {_line_key(line) for line in explicit if _CJK.search(line)} - {_line_key(line) for line in fixed}
    heard = set()
    for match in _DIALOGUE.finditer(prompt):
        line = _LANGUAGE_LABEL.sub('', match[1])
        if not _CJK.search(line):
            continue
        key = _line_key(line)
        if key in exact:
            heard.add(key)
        elif line.strip() in named:
            continue
        elif not any(item in line for item in fixed):
            raise ValueError('27B 產生未經指定的中文台詞；不允許自行新增或翻譯台詞。')
    if exact - heard:
        raise ValueError('27B 漏掉沒有參考圖的角色原稿台詞；請保留原句。')


def _fingerprint(job, seg, originals, hashes, guide_hash):
    values = {
        'writer': WRITER_ID,
        'storyboard_version': job['request'].get('storyboard_version'),
        **({'rough_cue': True} if job['request'].get('teppan_rough_cue') else {}),
        'segment': seg['index'], 'event': seg['director_plan']['event'],
        **({'physical_continuity': seg['physical_continuity']} if seg.get('physical_continuity') else {}),
        **({'drama_card': (job['request']['teppan_drama_card'], job['request'].get('teppan_stage_anchor'))}
           if job['request'].get('teppan_drama_card') else {}),
        'fixed': seg.get('fixed_reference_settings') or job.get('shared_setup') or '',
        'seconds': seg['seconds'], 'frames': seg['frames'],
        'model_frames': seg['model_frames'], 'mode': job['request']['mode'],
        'sound': job['request']['sound_mode'],
        'style': job['request']['visual_style'],
        'intensity': job['request']['intensity'],
        'genres': job['request'].get('genres', []),
        'references': [(str(p), hashes[str(p)]) for p in originals],
        'guide_sha256': guide_hash,
    }
    data = json.dumps(values, sort_keys=True, ensure_ascii=False).encode('utf-8')
    return hashlib.sha256(data).hexdigest()


def _write_text_atomic(path, text):
    temp = path.with_suffix('.tmp')
    temp.write_text(text, encoding='utf-8')
    temp.replace(path)


def _unload_verified():
    agent.stop_bonsai()
    if agent._port_in_use(agent.PORT) or (agent._PROC is not None and agent._PROC.poll() is None):
        raise RuntimeError('Bonsai 27B 未完全卸載，禁止將 H3 工作送進 ComfyUI。')


def prepare_all(job, cfg, originals, write_prompt):
    """Prepare every current ACT using one warm 27B session; no GPU work here."""
    rough = job['request'].get('teppan_rough_cue')
    if not job['request'].get('teppan_h3_27b') or not (rough or job['request'].get('storyboard_version')):
        raise ValueError('未確認 27B 分鏡版本。')
    if job['request'].get('manual_h3'):
        raise ValueError('手動 H3 模式不應進入 27B 備稿。')
    from banana_mv import film_kitchen
    from banana_mv.comfy import check_cancelled

    def check():
        if job.get('prompt_test'):
            if job['id'] in app.CANCEL:
                raise InterruptedError('製片模擬已停止。')
        else:
            check_cancelled(cfg)

    attempt = film_kitchen.latest(job)
    indices = attempt.get('clips', [])
    if not indices or len(set(indices)) != len(indices):
        raise ValueError('27B 備稿缺少有效 ACT 清單。')
    segments = [job['segments'][i] for i in indices]
    if not rough and len(segments) != len(job['segments']):
        raise ValueError('確認分鏡應一次完整備稿，禁止只交付部分 ACT。')
    if job['request'].get('cast_fitting') or job['request'].get('auto_cast_frames'):
        from banana_mv import cast_refs
        unbound = [actor for actor in cast_refs.unbound_cast(job.get('shared_setup'))
                   if any(cast_refs.mentioned(actor['role'], seg['director_plan']['event'])
                          for seg in segments)]
        if unbound:
            roles = ', '.join(actor['role'] for actor in unbound)
            raise ValueError('27B 整批先備稿暫不支援拍攝中新增角色圖（' + roles +
                             '）。請先替角色綁定圖片，或關閉「定裝補圖／毛片抽圖」後重試。')
    if rough and indices != list(range(len(job['segments']) - len(segments), len(job['segments']))):
        raise ValueError('粗 CUE 只可備稿目前新送出的毛片。')
    for seg in segments:
        if seg.get('manual_h3_prompt'):
            raise ValueError('27B 開炒不接受混用手動原生 H3 提示詞。')
        if opens_with_cut(job, seg):
            seg['opening_transition'] = 'cut'
        if fit_chain5_delivery(job, seg, motion_prefix(job, seg)):
            seg['refresh_prompt'] = True
            seg.pop('prompt_id', None)
    app.write_state(job)
    guide = Path(cfg['guides']['ref'])
    if not guide.is_file():
        raise ValueError('缺少 MiniMax H3 提示詞指南，無法讓 27B 正確轉譯。')
    guide_hash = hashlib.sha256(guide.read_bytes()).hexdigest()
    hashes = {str(p): hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in originals}
    work = app.job_dir(job['id'])
    job['status'] = 'preparing_h3'
    job['h3_prep'] = {'writer': WRITER_ID, 'completed': 0, 'total': len(segments)}
    preview_work, preview_originals, preview_hashes = None, [], {}
    if preview_id := job['request'].get('verified_teppan_preview'):
        if job.get('prompt_test'):
            raise ValueError('備稿測試不得引用另一桌的提示詞。')
        preview = app.read_state(preview_id)
        if (not preview.get('prompt_test') or preview.get('status') != 'simulation_ready' or
                preview['request'].get('storyboard_version') != job['request'].get('storyboard_version')):
            raise ValueError('這版的六欄備稿尚未完成或已換版。')
        preview_work = app.job_dir(preview_id)
        preview_originals = [app.backend.safe_child(preview_work, path) for path in preview['sources']['images']]
        if len(preview_originals) != len(originals):
            raise ValueError('備稿與開拍的圖片數不同；請先重備稿。')
        # Recreate the preview receipt using the current byte hashes but the
        # old paths, because checkpoint receipts also bind source paths.
        preview_hashes = {str(old): hashes[str(new)] for old, new in zip(preview_originals, originals)}

    def checkpoint(seg, fingerprint):
        index = seg['index']
        prompt_file = work / f'{index:02d}_prompt_v1.txt'
        receipt_file = work / f'{index:02d}_prompt_27b.json'
        if not prompt_file.is_file() or not receipt_file.is_file() or seg.get('refresh_prompt'):
            return None
        try:
            receipt = json.loads(receipt_file.read_text(encoding='utf-8'))
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if not isinstance(receipt, dict) or receipt.get('fingerprint') != fingerprint:
            return None
        prompt = prompt_file.read_text(encoding='utf-8')
        try:
            validate_generated(prompt, job, seg)
        except ValueError as error:
            raise ValueError('已保存的 27B H3 稿件驗證失敗；保留原檔不自動覆蓋：' + str(error)) from error
        return prompt

    def import_preview_prompt(seg, fingerprint):
        index = seg['index']
        old_receipt = json.loads((preview_work / f'{index:02d}_prompt_27b.json').read_text(encoding='utf-8'))
        expected = _fingerprint(job, seg, preview_originals, preview_hashes, guide_hash)
        if old_receipt.get('fingerprint') != expected:
            raise ValueError(f'ACT {index + 1:02d} 的備稿與現在的原稿、素材或規格不符；沒有送 H3。')
        prompt = (preview_work / f'{index:02d}_prompt_v1.txt').read_text(encoding='utf-8')
        validate_generated(prompt, job, seg)
        _write_text_atomic(work / f'{index:02d}_prompt_v1.txt', prompt)
        atomic_json(work / f'{index:02d}_prompt_27b.json', {**old_receipt, 'fingerprint': fingerprint,
                    'reference_sha256': hashes})
        seg.pop('refresh_prompt', None)
        return prompt

    success = False
    try:
        offset = 0
        if job.get('prompt_test') and job.pop('resume_prompt_checkpoint', False):
            for seg in segments:
                check()
                job['h3_prep']['current_act'] = seg['index'] + 1
                fingerprint = _fingerprint(job, seg, originals, hashes, guide_hash)
                prompt = checkpoint(seg, fingerprint)
                if prompt is None:
                    seg.pop('prompt', None)
                    break
                seg['prompt'] = prompt
                offset += 1
                job['h3_prep']['completed'] = offset
        if preview_work:
            for seg in segments:
                check()
                fingerprint = _fingerprint(job, seg, originals, hashes, guide_hash)
                import_preview_prompt(seg, fingerprint)
                job['h3_prep']['completed'] += 1
                app.write_state(job)
            offset = len(segments)
        app.write_state(job)
        if offset < len(segments):
            agent.ensure_bonsai_warm()
        for seg in segments[offset:]:
            check()
            index = seg['index']
            if job.get('prompt_test'):
                job['h3_prep']['current_act'] = index + 1
                app.write_state(job)
            prompt_file = work / f'{index:02d}_prompt_v1.txt'
            receipt_file = work / f'{index:02d}_prompt_27b.json'
            fingerprint = _fingerprint(job, seg, originals, hashes, guide_hash)
            prompt = checkpoint(seg, fingerprint)
            if prompt is None:
                if seg.get('status') == 'done':
                    raise ValueError('完成片段的 27B 稿件版本不符，禁止直接覆寫成品。')
                deferred = (job['request']['mode'] == 'chain'
                            and previous_clip_index(seg) is not None
                            and not opens_with_cut(job, seg))
                prompt = write_prompt(cfg, job, seg, originals,
                                      model_writer=rewrite_bonsai, deferred_tail=deferred)
                validate_generated(prompt, job, seg)
                _write_text_atomic(prompt_file, prompt)
                atomic_json(receipt_file, {
                    'writer': WRITER_ID, 'fingerprint': fingerprint,
                    'storyboard_version': job['request'].get('storyboard_version'),
                    'seconds': seg['seconds'], 'frames': seg['frames'],
                    'reference_sha256': hashes,
                })
            seg.pop('refresh_prompt', None)
            seg.pop('force_thinking', None)
            if job.get('prompt_test'):
                seg['prompt'] = prompt
            job['h3_prep']['completed'] += 1
            app.write_state(job)
        check()
        _unload_verified()
        success = True
        job['h3_prep']['status'] = 'ready'
        job['status'] = 'running'
        app.write_state(job)
    finally:
        if not success:
            try:
                _unload_verified()
            except Exception:
                # A failed unload is itself an error; the worker must not queue H3.
                pass
