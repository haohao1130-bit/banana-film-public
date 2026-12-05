"""Story-first short films. One upstream plan, isolated native H3 shot writers."""
import hashlib
import json
import logging
import math
from pathlib import Path
import random
import re
import shutil
import traceback
import threading
import time
import uuid

from banana_mv import server as app, masters
from banana_mv.core import FPS, dimensions, output_dimensions, map_image_mentions, reference_images
from banana_mv.film_media import trim_native, require_audio
from banana_mv.scene_state import parse_object, rewrite_retry_count, atomic_json
from banana_mv.shoot_plan import _pictures, _text

FILM_INTENSITY={
    'normal':'''FILM PHOTOGRAPHY: NATURAL. Grounded performances, observational
framing, motivated light and restrained movement. Choose clear cuts when useful;
natural photography does not require one continuous take.''',
    'high':'''FILM PHOTOGRAPHY: ASSERTIVE. Use deliberate camera placement, spatial
depth, motivated tracking, shaped light and distinct editorial viewpoints. Keep
real-time actions and reactions readable. Choose speed from the commissioned event,
not this photography setting. Avoid continuous frantic camera movement.''',
    'extreme':'''FILM PHOTOGRAPHY: CINEMATIC BURST. Create bold contrasts of scale,
perspective, light and proximity, motivated reveals and purposeful editorial cuts.
Intensity is photographic impact, not universally faster actors or camera motion.
Maintain believable acceleration, deceleration, contact and response. Do not squeeze
extra actions into each second or add obligatory slow motion. Choose shot durations
from the event. Describe discrete cuts to newly placed cameras with distinct visual
focus, rather than interpolating every viewpoint into one continuous rushing move.
Honor an explicitly requested continuous take. No mandatory shot count or montage
formula; comedy, intimacy, suspense, daily life and action have different rhythms.'''
}

PLANNER = """You are the screenwriter and director of a short film, not a music video.
Character grounding is mandatory: for every named or pictured actor, use the
explicit character name in EACH action, dialogue attribution, action target,
prop ownership, and transition. Bind @圖片N / <Picture N> to its named actor only
when that reference was supplied. Do not use 他, 她, 它, 牠 or ambiguous English
pronouns in place of a named character; do not guess an absent picture binding.
If the user's wording is ambiguous, preserve explicit requirements and make each
actor/action assignment unambiguous without inventing events.
Read the user's story and references, develop a compelling complete film within the
supplied duration contract. A max_seconds value is only a ceiling. Preserve any authored
scene timings and stop when the story ends. With duration_policy='target' (legacy) or 'flexible', treat target_seconds
as a soft preference unless target_is_exact is true. For an exact target, allocate
clip durations to reach requested_seconds within H3 frame alignment. Preserve identities, required lines and
outcome; do not exceed max_seconds. Allocate believable performance time before dividing into clips.
Do not merely inflate seconds, repeat events, add unrelated incidents or hold an
already completed ending. With no target contract, choose a natural finished length
within max_seconds; FAITHFUL never invents plot or dialogue to fill time.
Honor adaptation: FAITHFUL permits camera/staging decisions but no new plot or dialogue; AUTO permits creative development within explicit requirements. Genres are tone, not permission to replace the premise.
Preserve the user's identities, world, causal backbone and required outcome. Develop
staging, motivations, reactions and dialogue where permitted; do not mechanically
illustrate every sentence. Plan expressive performances and purposeful scene changes.
Give each clip a dramatic purpose: what changes in the situation, relationship or
viewer's understanding between its opening and ending. Express that change through
visible behavior, not an explanatory synopsis. Choose progression appropriate to the
story: comedy, intimacy, suspense, action or quiet drama need different rhythms; do
not force every film into a trailer-style escalation/reveal formula.
Budget duration for dialogue delivery, physical action, listener response and any
meaningful pause together. Preserve required lines verbatim; when they do not fit,
redistribute events across clips within the ceiling rather than silently dropping
lines or demanding unnaturally fast speech. Do not fill leftover seconds with an
arbitrary freeze or premature final pose. A pause must belong to the current event.
Each event happens once. At every clip boundary, compare the outgoing state with
the next opening: actor positions, facing/eyelines, held objects, completed actions
and emotional intensity. Carry current consequences into the next local brief;
do not restart an exchange. The final clip earns and completes the ending.
Clip boundaries are production windows, not mandatory scene endings. An intermediate
brief may end with an action or attention still developing; its exit state describes
that instant and does not require the actors to stop, reset, bow or conclude.
sound='ambient' means no speech, dialogue or vocals. sound='dialogue' permits concise
dialogue as the story requires. sound='auto' follows the original user's requested
voices and lines; never invent speech to fill running time. If the prompt is
explicitly silent or without dialogue, write only ambient sound and effects. Use environmental sound and effects; add a score
only when explicitly requested by the story, not an obligatory background song.
The next director sees ONLY one brief, the reference images, its duration and local
sound rules. Each brief must be self-contained: original <Picture N> identity bindings,
current location and props, opening situation, local events, current emotions, any exact
dialogue and speaker, sound/voice description, and the required local ending state.
Naturally include the local dramatic purpose, who approaches or withdraws, who looks
at whom, object handoffs, and the response needed for the event to register. Mention
only relationships relevant to this clip; do not force absent actors into coverage.
Carry only current facts, no whole-story recap, future events, or ending previews.
Reference images fix identity, not expressions, pose or eye state; unused references
do not require a character to appear. Keep dialogue short enough to finish within the
clip. Use only reference_count connected images; when it is zero, design actors and
places from the story without any <Picture N> tags. Do not split a spoken sentence
at a clip boundary. When no dialogue is requested,
use physical storytelling and environmental sound, not obligatory speech.
Extract shared_setup as FIXED REFERENCE SETTINGS for every local director.
Include explicit original name/role-to-<Picture N> bindings for every connected
reference, fixed world/geography and requested original supporting character designs.
Preserve names, roles and separate locations; do not reassign actors by appearance.
A reference showing a person defines the WHOLE named actor, even in a full-body,
costume or multi-view sheet. Clothing and body parts are attributes, not substitute
subjects that leave the wearer unnamed or their head implicitly unseen.
These settings identify references, not a mandatory attendance list. Keep plot
chronology, future events, the requested outcome and final shot OUT of shared_setup.
Each local brief also names its active actors with their bound <Picture N> tags.
Current clip states override reference expressions/poses and changed clothing.
Keep briefs concise and executable. No camera shot list here; the local director
chooses coverage. Reply ONLY valid JSON:
{"title":"film title","shared_setup":"fixed reference identities and world, no plot chronology","segments":[{"seconds":10,"mode":"story",
"brief":"self-contained local shooting commission"}]}.
Each seconds is between 5.2 and max_clip_seconds, total no greater than max_seconds.
mode is story or action. Every segment has a different progressing purpose.
When segment_policy='dynamic', choose variable clip lengths at natural event and
dialogue boundaries, using legal_clip_seconds (10–15 seconds for new projects).
Keep shorter camera shots inside a generation clip. The maximum is a ceiling, not a
fixed length. Break a longer event into connected self-contained local commissions
with distinct opening/exit states; do not copy the entire event into both clips.
Complete spoken sentences within their clip. A generation clip may have many shots.
With AUTO, develop the film naturally, preserving required events, lines and
ending. A complete shorter film is valid; never pad or repeat to meet a target.
This applies to every genre: each added beat changes the situation, relationship
or viewer's understanding through visible behavior, new information, a choice or
its consequences. Quiet reactions and daily-life events count when they develop
the scene. Do not impose fights, villains, conflict or a mandatory escalation
formula on stories that do not call for them. Shot changes, repeated dialogue,
unmotivated waiting, slow motion or stretching a finished ending are not new plot.
Keep shared_setup and local briefs concise enough to deliver the complete JSON."""

# MiniMax 官方 h3-prompt-writing 技能（含 base 指南）的寫作建議，只當建議，不做檢查。
H3_SKILL_TIPS = (
    "Writing tips from the official H3 skill (advice, not checks): "
    "open detailed_description with one or two sentences of concrete style; "
    "per shot, give composition, subject position, action and reaction, camera, and sound; "
    "write camera moves as natural English (push in, pull out, pan, truck, tilt, pedestal, arc, tracking, static, POV, roll, slight or strong shake), "
    "adding amplitude or speed whenever the energy calls for it; "
    "cut only for new information (subject, space, state, viewpoint or time), otherwise move the camera; "
    "when the commission gives separate time slots, give each slot its own [Shot N] at its time and never merge two slots into one shot; "
    "a match cut on action is a real cut: end the first shot before contact or completion, and finish the same motion in the next [Shot N] from a strongly contrasting angle; "
    "prefer concrete visual and audio detail over words like cinematic or beautiful; "
    "keep shot timing inside the clip duration; "
    "overall_soundscape: one to four sentences of ambience and physical sounds; "
    "when music is requested, non_diegetic_music: one to three sentences on instruments, tempo and dynamics, no mood words."
)

WRITER = """Translate ONE authoritative local film commission into a native MiniMax H3 ref2va filming prompt.
Every Shot and subject definition must repeat the explicit actor name for
each action, recipient, dialogue line and prop ownership. Bind names to supplied
<Picture N> references without inventing bindings. Do not replace character names
with 他, 她, 它, 牠 or ambiguous English pronouns. Resolve any wording ambiguity by
the authoritative commission and fixed character identity, never by inventing or
transferring an action to another performer.
You are the CINEMATOGRAPHY / SHOT DIRECTOR, never the screenwriter. The
current_clip_commission is the sole authority for the local narrative: who acts,
who receives each action, the object's owner and physical state, event order,
required dialogue and speaker, opening situation and outgoing state. NEVER
reassign a character's action to another actor, reverse an attacker and defender,
invent an opponent, exchange a prop between characters without an assigned handoff,
add or omit an event, change an outcome or invent dialogue. Even in AUTO mode,
creativity applies ONLY to how the existing event is filmed, not what happens.
fixed_reference_settings governs stable identity, appearance, fixed geography,
global filming style and silent soundscape constraints only. It never contains
performed events, cast attendance, or spoken dialogue. Only explicitly authored
character lines inside current_clip_commission may become (Sx) <d>speech</d>.
Global reference settings, camera instructions, production notes and quoted prop
text must NEVER be vocalized or paraphrased as speech. Begin with scene ambience
until the first explicitly scripted voice; do not generate opening filler voices. The guide governs
native H3 output syntax ONLY, not story alterations. A previous generated frame
is visual motion context ONLY, not permission to continue a different story.
If the local commission names a supporting character without a reference, retain
that existing character; do not invent a new performer just to create visual action.
If the commissioned actor is temporarily off-camera, continue their assigned
activity offscreen without transferring it to an available on-camera actor.
Follow the supplied guide's output sections, but there is NO source audio or song.
All sound is generated: describe environmental sound, effects and optional score in
the sound sections. Do not reference <Audio N>, <Video N>, audio reuse, fully_copy or
source-song lip sync. Use only connected <Picture N> references. Honor fixed_reference_settings as the
binding authority: names and roles stay attached to their assigned images. Never
replace an absent actor with another supplied reference or infer a new role from
image order. Only supporting actors ALREADY commissioned for this clip may appear
without invented Picture IDs; do not manufacture new supporting roles.
Fixed settings identify assets; the current commission chooses who is present.
For corrections, these bindings remain authoritative even if an older original_prompt
misassigned an actor. Preserve unchanged events without preserving wrong identities.
Keep current expressions, blocking and clothing changes from this clip, not static
reference poses. Cast does not have
to attend merely because a picture was provided. No new plot beyond this commission.
Follow the supplied MiniMax H3 full-reference guide for the six output
sections and its Shot, camera, Subject/Picture and sound conventions. Write the
visible scene in chronological playback order. For every [Shot N], state the
actual visible actors, positions, actions and relevant environment. A change
of camera viewpoint does not restart a previously completed action or relocate
someone who remains active elsewhere. Simultaneous activity may appear in
one composition or in motivated intercuts; never force a shot quota or fixed
cut interval. Use natural camera movement, shot sizes, foreground/background
and lighting as the event warrants. Keep normal faces framed with headroom;
intentional detail inserts and extreme close-ups are welcome.
Treat reference images as identity and appearance sources, not a demand for
every supplied character to appear, and not a fixed expression or body pose.
Keep character identity attached to the whole person; clothing and hands are
attributes or inserts, not replacement cast members. Do not add actions,
handoffs, outcomes, reactions or dialogue absent from the local commission.
For dialogue, use the guide's stable speaker IDs (S1), (S2) ONLY for actual
vocal sources, never as shot-local actor indices. Use <d>[Language] ...</d>
for commissioned speech. A silent actor has no speaker ID.
The delivery boundary is not a story ending. Honor clip_opening: after the
first clip, [Shot 1] continues the previous action and positions without
replaying a gesture or resetting a scene, unless the commission specifies a
scene or time change. Honor clip_boundary: an intermediate clip preserves
ongoing motion or attention rather than inventing a bow, farewell, fade,
ending pose or score resolution. The final clip may resolve only the
commissioned ending. Explicitly commissioned pauses remain valid.
No subtitles or text overlays unless the user explicitly requested them. Shot times
are clip-local and fit the duration. sound_mode='ambient' prohibits speech, dialogue,
vocals and singing. No background score unless the commission explicitly calls for it.
For a local correction preserve unrequested events, identity, dialogue and the ending;
rewrite the full prompt, not a diff. Output only the final filming prompt."""

GENRES={'comedy':'搞笑','cinematic':'電影','drama':'戲劇','action':'武打',
        'romance':'愛情','bl':'BL／男男愛情','sports':'運動','scifi':'科幻','horror':'懸疑恐怖'}


def slot_map(req):
    slots=req.get('image_slots')
    if slots is None:return {i+1:i+1 for i in range(len(req.get('image_ids',[])))}
    return {i+1:sum(x is not None for x in slots[:i+1]) for i,x in enumerate(slots) if x is not None}


def map_story(req,text,count):
    if req.get('image_slots') is None:return map_image_mentions(text,count)
    mapping=slot_map(req)
    def replace(m):
        number=int(m[1])
        if number not in mapping:raise ValueError(f'@圖片{number} 是空格，請在該格選圖。')
        return f'<Picture {mapping[number]}>'
    return re.sub(r'@(?:圖片|图片|image)\s*(\d+)',replace,text,flags=re.I)


def review_draft(job):
    reverse={v:k for k,v in slot_map(job['request']).items()}
    def label(text):
        return re.sub(r'<Picture (\d+)>',lambda m:'@圖片'+str(reverse.get(int(m[1]),int(m[1]))),text)
    return {'title':job['title'],'segments':[{'seconds':s['seconds'],'mode':s['director_mode'],
            'brief':label(s['director_plan']['event'])} for s in job['segments']]}



def validate_manual_sound(text, seconds, sound_mode):
    if sound_mode == 'ambient' and re.search(r'\(S[12]\)|<d>', text, re.I):
        raise ValueError('無對白模式不可使用說話者標記或 <d> 台詞。')


_SHOT_MARK=re.compile(r'\[Shot\s+(\d+)\]')
_SHOT_HEADING=re.compile(r'^[ \t]*\[Shot[ \t]+([0-9]+)\]', re.M)
_SHOT_HEADING_PREFIX=re.compile(r'^[ \t]*\[Shot\b', re.M)
_SHOT_AT=re.compile(r'\s*At\s+(\d{2}):(\d{2})\.(\d{3})\s*,?')


def fill_shot_times(text,seconds,*,shot_headings_only=False):
    """9B 偶爾漏寫某一鏡的「At MM:SS.mmm」：取前後兩鏡時間的中點補上，不整段退稿。"""
    head,sep,rest=text.partition('detailed_description:')
    body,tail=(rest.split('overall_soundscape:',1)+[''])[:2] if sep else (text,'')
    marker=_SHOT_HEADING if shot_headings_only else _SHOT_MARK
    shots=list(marker.finditer(body))
    if len(shots)<2:return text
    times=[]
    for index,match in enumerate(shots):
        found=_SHOT_AT.match(body,match.end())
        times.append(None if index==0 else
                     (int(found[1])*60+int(found[2])+int(found[3])/1000 if found else None))
    if all(t is not None for t in times[1:]):return text
    filled=list(times);filled[0]=0.0
    for index in range(1,len(filled)):
        if filled[index] is not None:continue
        after=next((filled[j] for j in range(index+1,len(filled)) if filled[j] is not None),float(seconds))
        gap=next(j for j in range(index+1,len(filled)+1) if j==len(filled) or filled[j] is not None)-index+1
        filled[index]=filled[index-1]+(after-filled[index-1])/gap
    pieces=[];last=0
    for index,match in enumerate(shots):
        if index and times[index] is None:
            value=filled[index];minute=int(value//60);sec=value-minute*60
            pieces.append(body[last:match.end()]+f' At {minute:02d}:{int(sec):02d}.{int(round((sec-int(sec))*1000))%1000:03d},')
            last=match.end()
    pieces.append(body[last:])
    logging.getLogger(__name__).warning('9B 漏寫切鏡時間，已自動補上第 %s 鏡。',
                                        '、'.join(str(i+1) for i,t in enumerate(times) if i and t is None))
    body=''.join(pieces)
    return head+sep+body+('overall_soundscape:'+tail if sep and 'overall_soundscape:' in rest else tail) if sep else body


def validate_film_format(text,seconds,sound_mode,*,shot_headings_only=False):
    """Deterministic MiniMax H3 format checks; no plot or camera-style judgement."""
    text=fill_shot_times(text,seconds,shot_headings_only=shot_headings_only)
    if text.lstrip().startswith('subject_definitions:'):
        from banana_mv.direction_contract import validate_h3_sections
        validate_h3_sections(text)
    body=(text.split('detailed_description:',1)[1].split('overall_soundscape:',1)[0]
          if 'detailed_description:' in text else text)
    marker=_SHOT_HEADING if shot_headings_only else _SHOT_MARK
    shots=list(marker.finditer(body))
    if not shots:
        raise ValueError('缺少 MiniMax H3 [Shot 1] 分鏡標記。')
    marker_prefix=_SHOT_HEADING_PREFIX if shot_headings_only else re.compile(r'\[Shot\b')
    if len(marker_prefix.findall(body))!=len(shots):
        raise ValueError('Shot 標記必須使用 [Shot N] 格式。')
    previous=0.0
    for index,match in enumerate(shots):
        if int(match.group(1))!=index+1:
            raise ValueError('Shot 編號必須從 1 開始連續遞增。')
        next_text=body[match.end():shots[index+1].start() if index+1<len(shots) else len(body)]
        timestamp=re.match(r'\s*At\s+(\d{2}):(\d{2})\.(\d{3})\s*,?',next_text)
        if index==0:
            if timestamp:
                raise ValueError('第一鏡 [Shot 1] 不應附加切鏡時間。')
        else:
            if not timestamp:
                raise ValueError(f'第 {index+1} 鏡缺少 At MM:SS.mmm 切鏡時間。')
            minute,second,milli=map(int,timestamp.groups())
            current=minute*60+second+milli/1000
            if second>=60 or not previous<current<float(seconds):
                raise ValueError(f'第 {index+1} 鏡時間碼必須遞增且小於當段 {seconds:g} 秒。')
            previous=current
        detail=next_text[timestamp.end():] if timestamp else next_text
        if not detail.strip():
            raise ValueError(f'第 {index+1} 鏡缺少拍攝內容。')
    if 'retention_analysis:' in text and 'detailed_description:' in text:
        retention=text.split('retention_analysis:',1)[1].split('detailed_description:',1)[0]
        if re.search(r'\(S\d+\)',retention):
            raise ValueError('retention_analysis 不應使用說話者 (Sx) 標記。')
    speakers=re.findall(r'\(S(\d+)\)',text)
    dialogue=re.search(r'<d>.*?</d>',text,re.S)
    if speakers and not dialogue:
        # 9B 把劇本的演員代號 S1 抄成 H3 的發聲標記 (S1)；整段沒台詞時這些標記沒有意義，直接刪掉不退稿。
        logging.getLogger(__name__).warning('整段沒有 <d> 台詞，刪掉 9B 多寫的 (Sx) 發聲標記：%s',
                                            '、'.join(f'S{n}' for n in dict.fromkeys(speakers)))
        text=re.sub(r'[ \t]*\(S\d+\)','',text)
        speakers=[]
    if sound_mode=='ambient' and (speakers or dialogue):
        raise ValueError('環境音模式不可加入說話者 ID 或對白。')
    if speakers and not dialogue:
        raise ValueError('(S1)/(S2) 僅用於實際發聲者；無對白不得標記鏡頭演員。')
    if dialogue and not speakers:
        raise ValueError('有對白必須使用穩定的 (Sx) 說話者 ID。')
    subject_to_voice={}
    voice_to_subject={}
    for subject,voice in re.findall(r'<Subject\s+(\d+)>\s*\(S(\d+)\)',text):
        if ((subject in subject_to_voice and subject_to_voice[subject]!=voice) or
            (voice in voice_to_subject and voice_to_subject[voice]!=subject)):
            raise ValueError('說話者 (Sx) 不可在不同 Subject 之間重複或改號。')
        subject_to_voice[subject]=voice
        voice_to_subject[voice]=subject
    return text


def normalize_prompt(text,count):
    from banana_mv.direction_contract import last_complete_h3
    text=_text(text).strip()
    kept=last_complete_h3(text)
    if kept!=text:
        logging.getLogger(__name__).warning('9B 把全咒寫了不只一份，只保留最後一份完整六欄（%d → %d 字）。',len(text),len(kept))
        text=kept
    if not text:raise ValueError('短片提示詞為空。')
    if re.search(r'<\s*(?:Audio|Video)\s*\d+\s*>',text,re.I):
        raise ValueError('短片未連接參考音訊或影片，提示詞不可引用 Audio／Video 標籤。')
    def checked(m):
        n=int(m[1])
        if not 1<=n<=count:raise ValueError('短片提示詞引用未連接的圖片。')
        return f'<Picture {n}>'
    return re.sub(r'<\s*(?:Picture|Image)\s*(\d+)\s*>',checked,text,flags=re.I)


def validate_plan(raw,req,image_count):
    data=parse_object(_text(raw));rows=data.get('segments')
    limit = 60 if req.get('kitchen_mode') and req.get('teppan_h3_27b') else 34
    if not isinstance(rows,list) or not 1<=len(rows)<=limit:raise ValueError(f'短片需有 1–{limit} 段。')
    shared=data.get('shared_setup','')
    if not isinstance(shared,str) or len(shared)>12000:
        raise ValueError('共用角色與場景設定需為文字，最多 12000 字。')
    shared=map_story(req,shared.strip(),image_count)
    if shared:shared=normalize_prompt(shared,image_count)
    if req.get('fixed_reference_version')==1:
        if not shared:raise ValueError('缺少 shared_setup 共用角色表與固定場景設定。')
        missing=[i for i in range(1,image_count+1) if f'<Picture {i}>' not in shared]
        if missing:raise ValueError('共用角色表漏掉圖片綁定：'+', '.join(map(str,missing)))
    result=[];start=0;seen=set()
    for i,row in enumerate(rows):
        if not isinstance(row,dict):raise ValueError('每個短片段落需為物件。')
        seconds=row.get('seconds');mode=row.get('mode','story');brief=row.get('brief')
        if isinstance(seconds,bool) or not isinstance(seconds,(int,float)) or not math.isfinite(seconds):
            raise ValueError('每段 seconds 需為有限數字。')
        # With no external soundtrack, use the model's exact AV frame grid rather
        # than generating a longer utterance and chopping off its last syllable.
        requested=round(seconds*FPS)
        exact_ten=bool(req.get('ten_second_delivery_v2')) and req['segment_seconds']==10 and req.get('segment_policy')=='capped'
        authored_clip=req.get('authored_clip_commissions',False)
        short_kitchen = bool(req.get('kitchen_mode')) and seconds == 5
        exact_act = req.get('kitchen_mode') and req.get('teppan_h3_27b') and req.get('teppan_exact_act_times')
        if exact_ten or authored_clip or short_kitchen or exact_act:
            # The 10S selector means exact DELIVERY length (240 frames at
            # 24fps), not the shorter native 5+17*k rendering grid.
            if (exact_ten and not authored_clip and not req.get('python_clip_windows')
                    and i < len(rows)-1 and abs(seconds-10.0)>1/FPS+1e-8):
                raise ValueError('10S 模式每個非最後片段都必須是完整 10 秒，僅短尾可縮短。')
            frames=requested
            from banana_mv.film_continuity import render_frames
            model_frames=(render_frames(frames) if i and req.get('mode')=='chain5'
                          else 5+17*math.ceil((frames-5)/17))
        else:
            frames=5+((requested-5)//17)*17
            model_frames=frames
        minimum=5 if short_kitchen else (req.get('dynamic_min_seconds',124/FPS) if req.get('segment_policy')=='dynamic'
                 and not authored_clip and not req.get('python_clip_windows') else 124/FPS)
        if seconds<minimum-1e-8 or seconds>req['segment_seconds']+1e-8 or frames<math.ceil(minimum*FPS):
            raise ValueError(f"第 {i+1} 段排了 {seconds:g} 秒；合法範圍是 {minimum:.6f}–{req['segment_seconds']:g} 秒。"
                             '請拆分超限事件並保留因果、完整台詞與結束狀態；短鏡頭可放在同一生成段內。')
        if mode not in ('story','action') or not isinstance(brief,str) or not 20<=len(brief.strip())<=5000:
            raise ValueError('每段需有 story/action 模式及完整當段委託。')
        brief=map_story(req,brief,image_count)
        brief=normalize_prompt(brief,image_count)
        key=re.sub(r'\s+','',brief)
        if key in seen:raise ValueError('短片重複完整事件，請推進故事而非複製段落。')
        seen.add(key)
        result.append({'index':i,'start_frame':start,'frames':frames,'start':start/FPS,
                       'seconds':frames/FPS,'model_frames':model_frames,'status':'waiting',
                       'director_mode':mode,'director_plan':{'index':i,'mode':mode,'event':brief}})
        if req.get('kitchen_mode'):
            result[-1]['absent_cast_pictures'] = sorted(kitchen_absent_pictures(brief, shared))
        start+=frames
    if start>math.floor(req['max_seconds']*FPS):
        raise ValueError(f'導演規劃 {start / FPS:.2f} 秒，超過片長上限 {req["max_seconds"]:g} 秒。')
    for seg in result:seg.update(song_seconds=start/FPS,segment_count=len(result),fixed_reference_settings=shared)
    return {'title':str(data.get('title') or '未命名短片')[:120],'duration':start/FPS,'segments':result,'shared_setup':shared}


def duration_contract(req):
    """Legacy saved jobs keep their old contract; new jobs carry the selected cap."""
    if req.get('duration_contract_version') != 3:
        return {}
    if req.get('duration_source') == 'prompt_ceiling':
        return {'duration_source': 'prompt_ceiling', 'target_is_exact': False}
    return {'requested_seconds': req['target_seconds'],
            'duration_source': req.get('duration_source','selector'),
            'target_is_exact': bool(req.get('target_is_exact',False))}


def validate_planned_duration(plan,req):
    """No lower-bound for AUTO. Explicit total-time scripts cannot silently drift."""
    if req.get('duration_contract_version') != 3:
        return None
    target=req['target_seconds']
    tolerance=req.get('timeline_tolerance',0)
    if plan['duration'] > target + tolerance + 1e-8:
        raise ValueError(f'導演排出 {plan["duration"]:.2f} 秒，超過指定 {target:g} 秒，不可擅自擴寫。')
    if req.get('target_is_exact') and plan['duration'] < target - tolerance - 1e-8:
        raise ValueError(f'劇本只有 {plan["duration"]:.2f} 秒，與明確指定 {target:g} 秒不符；只能安排原有事件。')
    return None


def plan_film(cfg,job,originals,*,work=None,shared_setup=None):
    work=work if work is not None else app.job_dir(job['id'])
    path=work/'director_plan.json';req=job['request']
    original_req = req
    source={'story':map_story(req,req['prompt'],len(originals)),
            'reference_count':len(originals),
            'max_seconds':req['max_seconds'],'max_clip_seconds':req['segment_seconds'],
            'style':req['visual_style'],'sound':req['sound_mode'],'intensity':req['intensity']}
    source.update(duration_contract(req))
    if shared_setup is not None:
        source['existing_shared_setup'] = shared_setup
        source['continuation_instruction'] = (
            'Plan only this menu as the next part of an existing film. Preserve the provided shared settings and character voices. '
            'Open directly on the current event and leave room for another dish.')
    if req.get('planning_contract_version')==2:
        minimum=req.get('dynamic_min_seconds',124/FPS) if req.get('segment_policy')=='dynamic' else 124/FPS
        source.update(segment_policy=req.get('segment_policy','capped'),min_clip_seconds=minimum,
                      legal_clip_seconds=([10.0,9.0,8.0,7.0,6.0,124/FPS]
                          if req.get('ten_second_delivery_v2') else
                          [frames/FPS for frames in range(124,math.floor(req['segment_seconds']*FPS)+1,17)
                           if frames/FPS>=minimum-1e-8]))
    if req.get('ten_second_delivery_v2') and req.get('segment_policy')=='capped':
        source['clip_duration_rule']=('Use exactly 10.000 seconds for every nonfinal clip; '
            'the final short tail may be shorter only when needed. 10 seconds means '
            'delivered length after trimming extra native H3 render frames.')
    if 'auto_director' in req:
        source['adaptation']=('AUTO: creatively develop the premise, keeping explicit events, dialogue and outcome.'
                              if req['auto_director'] else 'FAITHFUL: organize and stage only the supplied events and dialogue; do not invent new plot or lines.')
        source['genres']=[GENRES[g] for g in req.get('genres',[])]
        source['reference_slots']={f'@圖片{k}':f'<Picture {v}>' for k,v in slot_map(req).items()}
    legacy_fingerprint=hashlib.sha256(json.dumps(source,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    dish_seconds = source.get('requested_seconds') if req.get('kitchen_mode') else None
    single_dish = dish_seconds is not None and dish_seconds <= req['segment_seconds']
    planner = PLANNER
    windows = None
    if dish_seconds is not None:
        # 蕉彌（Python）決定生成窗；9B 只分配戲，填的秒數一律不採用。
        from banana_mv.teppan_timing import clip_windows
        windows = [5] if dish_seconds == 5 else clip_windows(dish_seconds, req['segment_seconds'])
        req = dict(req, max_seconds=sum(windows) + 1e-6, target_seconds=sum(windows),
                   target_is_exact=False, timeline_tolerance=1.0, python_clip_windows=True)
        source.update(max_seconds=dish_seconds, target_is_exact=True, fixed_dish_seconds=dish_seconds)
        planner += (
            f'\nTEPPANYAKI MENU: Python has already fixed this dish into {len(windows)} generation '
            f'clip(s) of {windows} seconds. Return exactly {len(windows)} segments entries, in order; '
            'Python overwrites every seconds value, so do not calculate durations. Give each entry only '
            'the actions and complete lines that can be performed naturally inside its window. '
            'Overlap reactions, ambience and ongoing actions where appropriate. Cut redundant coverage and '
            'invent no additional events or lines. End at the last requested beat without adding a scene ending.'
        )
        if single_dish:
            planner += (
                ' Camera cuts and movement belong inside that single entry. Do not split this dish into multiple generation clips.'
            )
    fingerprint=hashlib.sha256(json.dumps(source,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    if path.exists():
        saved=json.loads(path.read_text(encoding='utf-8'))
        if saved.get('input_sha256') == legacy_fingerprint:
            req = original_req
        elif saved.get('input_sha256') != fingerprint:
            raise ValueError('故事與已保存大綱不一致，請建立新作品。')
        verified=validate_plan(json.dumps({'title':saved['title'],'shared_setup':saved.get('shared_setup',''),'segments':[
            {'seconds':s['seconds'],'mode':s['director_mode'],'brief':s['director_plan']['event']}
            for s in saved['segments']]}),req,len(originals))
        if not saved.get('user_reviewed'):validate_planned_duration(verified,req)
        return verified
    parts=[('text',json.dumps(source,ensure_ascii=False))]+_pictures(originals)
    original_parts=list(parts)
    retries = min(req['rewrite_retries'], 2) if windows else req['rewrite_retries']
    for attempt in range(retries+1):
        attempt_cfg = cfg
        if windows and attempt and cfg.get('rewriter', {}).get('thinking'):
            # 重試只會是 JSON／格式問題，關掉 16K thinking 讓它快速交稿。
            from banana_mv.services import DEFAULTS
            attempt_cfg = dict(cfg, rewriter=dict(cfg['rewriter'], thinking=False,
                                                  max_length=DEFAULTS['rewriter']['max_length']))
        raw=app.backend.rewrite_local(attempt_cfg,planner,parts,uuid.uuid4().hex[:8])
        (work/f'director_attempt_{attempt:02d}.txt').write_text(raw,encoding='utf-8')
        try:
            if shared_setup is not None or windows:
                data = parse_object(_text(raw))
                if shared_setup is not None:
                    data['shared_setup'] = shared_setup
                if windows:
                    from banana_mv.teppan_timing import fit_segments
                    data['segments'], fitted = fit_segments(data.get('segments'), windows,
                                                            req['segment_seconds'])
                    if fitted != windows:
                        req = dict(req, max_seconds=sum(fitted) + 1e-6, target_seconds=sum(fitted))
                raw = json.dumps(data, ensure_ascii=False)
            plan=validate_plan(raw,req,len(originals))
            validate_planned_duration(plan,req)
            atomic_json(path,dict(plan,input_sha256=fingerprint))
            return plan
        except (ValueError,TypeError,KeyError) as error:
            if attempt==retries:raise
            invalid=[];missing_bindings=[]
            try:
                rejected=parse_object(_text(raw))
                shared=rejected.get('shared_setup','')
                if isinstance(shared,str):
                    shared=normalize_prompt(map_story(req,shared,len(originals)),len(originals)) if shared else ''
                    missing_bindings=[f'<Picture {i}>' for i in range(1,len(originals)+1) if f'<Picture {i}>' not in shared]
                for i,row in enumerate(rejected.get('segments',[])):
                    seconds=row.get('seconds') if isinstance(row,dict) else None
                    if (isinstance(seconds,bool) or not isinstance(seconds,(int,float))
                            or not math.isfinite(seconds) or not (req.get('dynamic_min_seconds',124/FPS) if req.get('segment_policy')=='dynamic' else 124/FPS)-1e-8<=seconds<=req['segment_seconds']+1e-8):
                        invalid.append({'segment':i+1,'seconds':seconds})
            except (ValueError,TypeError,KeyError):pass
            repair={'error':str(error),'invalid_segments':invalid,'missing_reference_bindings':missing_bindings,
                    'max_clip_seconds':req['segment_seconds'],'min_clip_seconds':(req.get('dynamic_min_seconds',124/FPS) if req.get('segment_policy')=='dynamic' else 124/FPS),
                    'instruction':'修正剛才拒絕稿並回傳完整 JSON。所有超限段落都必須拆分成更多合法生成段；不要原樣交回，'
                                  '不要只縮短秒數卻塞入原來過量的動作或台詞，也不要把同一事件完整重複兩遍。'
                                  '保留必須事件、角色、原句、因果與結局。'
                                  + ('若長度不足，僅重新安排原有事件，不可新增劇情、對白或額外結局。'
                                     if not req.get('auto_director',True) else
                                     '若長度不足，可在原主軸內增加必要的因果事件，不得湊秒或重複結局。')
                                  + '共用設定 shared_setup 必須用標準 <Picture N> 標籤'
                                  '補齊 missing_reference_bindings 中所有已連接圖片的原始姓名／角色／用途對照；'
                                  '依使用者故事與圖片判斷，不得交換身分，也不要求所有參考角色每段都出場。'}
            if windows:
                repair['instruction'] = (
                    f'這道菜已由 Python 切成 {len(windows)} 段（{windows} 秒），秒數不用你算。'
                    '請回傳格式正確的完整 JSON，每段都要有 brief。重新安排原有動作、反應及完整台詞，'
                    '能同時發生的就重疊安排。刪掉重複內容與自行添加的劇情，不要只改秒數或加快念台詞。'
                    '保留固定角色綁定與共用設定，並回傳完整 JSON。'
                )
                if single_dish:
                    repair['instruction'] += '只回傳一個 segments 項目；切鏡留在同一段裡，不要新增生成段。'
            parts=[*original_parts,('text','Previous rejected draft:\n'+raw),
                   ('text','Correct the delivery and return the complete JSON only. '+json.dumps(repair,ensure_ascii=False))]


_CAST_BINDING = re.compile(r'<Picture (\d+)>[ \t]*[=＝][ \t]*([^\s=＝，,。；;（(]+)')
_CAST_ROLE = re.compile(_CAST_BINDING.pattern + r'[ \t]*[=＝][ \t]*(S[1-8])(?![0-9])', re.I)
_ROLE_MENTION = re.compile(r'(?<![A-Za-z0-9])S[1-8](?![A-Za-z0-9])', re.I)
_ROLE_RANGE = re.compile(r'(?<![A-Za-z0-9])S([1-8])[ \t]*(?:到|至)[ \t]*S([1-8])(?![A-Za-z0-9])', re.I)
_PICTURE_TAG = re.compile(r'<Picture (\d+)>')
_ONSCREEN = re.compile(r'(?:^|[｜\n])\s*(?:[-*•]\s*)?【?入鏡(?:】\s*[：:]?|[：:])')


# 場景圖不是演員：舞台、擂台、房間這類圖不在入鏡名單很正常，不能被扣下
# （MV 實測 b43d9e4edec4：場景圖被扣，9B 只好自己腦補新場景）。
_SCENE_HEADING = re.compile(r'^\s*(?:[■#【\[]|─|━)?\s*[^\n]{0,6}(?:場景|場地|背景|環境|地點)')
_SCENE_WORDS = re.compile(r'舞台|擂台|場景|場地|背景|環境|房間|客廳|臥室|教室|廚房|食堂|餐廳|街|公寓|海邊|沙灘|'
                          r'公園|森林|城市|室內|室外|stage|ring|room|scene|background|location|street', re.I)
_NOT_ONSCREEN = re.compile(r'[^\s、,，/／;；：:]+?(?=不入鏡|不出場|不在場|沒入鏡|缺席)(?:不入鏡|不出場|不在場|沒入鏡|缺席)')


def scene_pictures(fixed):
    """設定裡的場景參考圖編號：寫在「場景」標題底下，或名稱本身就是地點。"""
    scenes, in_scene = set(), False
    for line in (fixed or '').splitlines():
        if re.match(r'\s*(?:[■#【]|─{3,}|━{3,})', line):
            in_scene = bool(_SCENE_HEADING.match(line)) and '隔離' not in line
        for number, name in _CAST_BINDING.findall(line):
            if in_scene or _SCENE_WORDS.search(name):
                scenes.add(int(number))
    return scenes


def kitchen_absent_pictures(brief, fixed):
    """Scan the clip commission against the shared character bindings."""
    # 「」裡是台詞不是入鏡：小浣說「小貓！你最好了！」不代表小貓在畫面裡。
    brief = re.sub(r'「[^」\n]*」|『[^』\n]*』', '「」', brief or '')
    # 「猴哥不入鏡」是在說誰不在，不能當成有提到猴哥。
    brief = _NOT_ONSCREEN.sub('', brief)
    scenes = scene_pictures(fixed)
    roles = {int(n): name for n, name in _CAST_BINDING.findall(fixed or '')
             if int(n) not in scenes and not re.search(r'場景|環境|背景|場地', name)}
    mentioned = {int(n) for n in _PICTURE_TAG.findall(brief)}
    mentioned_roles = {role.upper() for role in _ROLE_MENTION.findall(brief)}
    for first, last in _ROLE_RANGE.findall(brief):
        mentioned_roles.update(f'S{role}' for role in range(int(first), int(last) + 1))
    mentioned.update(int(n) for n, _, role in _CAST_ROLE.findall(fixed or '')
                     if role.upper() in mentioned_roles)
    present = {n for n, name in roles.items() if n in mentioned or name in brief}
    if not present and not _ONSCREEN.search(brief):
        return set()
    return roles.keys() - present


def segment_originals(job, seg, originals):
    """換角前已拍好的段：重拍時用它當時的參考圖，不換成新角色。"""
    sources = seg.get('reference_sources')
    if not sources or sources == job['sources']['images']:
        return originals
    return [app.backend.safe_child(app.job_dir(job['id']), rel) for rel in sources]


def segment_images(cfg, job, seg):
    """ComfyUI 上這段要用的參考圖檔名；換角前的段用內容雜湊命名上傳，不會被新圖蓋掉。"""
    sources = seg.get('reference_sources')
    if not sources or sources == job['sources']['images'] or cfg is None:
        return job['images_comfy']
    names = []
    for path in segment_originals(job, seg, []):
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()[:12]
        names.append(app.backend.upload_comfy_image(
            cfg, f'banana_film_{job["id"]}_ref_{digest}{path.suffix}', data, 'application/octet-stream'))
    return names


def kitchen_workflow_refs(job, seg, prompt, first, cfg=None):
    """Use dense picture numbers for H3 while keeping stored prompts editable."""
    images = segment_images(cfg, job, seg)
    if not job.get('kitchen') or seg.get('manual_h3_prompt'):
        return images, prompt
    offset = int(bool(first))
    fixed = seg.get('fixed_reference_settings') or job.get('shared_setup', '')
    planned_hidden = seg.get('absent_cast_pictures')
    hidden = (set(planned_hidden) if planned_hidden is not None else
              kitchen_absent_pictures(seg['director_plan']['event'], fixed))
    referenced = {int(n) for n in _PICTURE_TAG.findall(prompt)}
    # Saved legacy and manually overridden takes can still explicitly use these pictures.
    if not hidden or any(n + offset in referenced for n in hidden):
        return images, prompt
    active = [(n, image) for n, image in enumerate(images, 1) if n not in hidden]
    mapping = {old + offset: new + offset for new, (old, _) in enumerate(active, 1)}
    prompt = _PICTURE_TAG.sub(lambda m: f'<Picture {mapping.get(int(m[1]), int(m[1]))}>', prompt)
    return [image for _, image in active], prompt


def write_prompt(cfg,job,seg,originals,tail=None,correction=None,base=None,dest=None,artifact_prefix="",model_writer=None,deferred_tail=False):
    from banana_mv.direction_contract import authored_dialogue, validate_authored_dialogue
    from banana_mv.film_continuity import motion_prefix, opens_with_cut, previous_clip_index

    req=job['request'];offset=int(bool(tail) or deferred_tail);brief=seg['director_plan']['event']
    fixed=seg.get('fixed_reference_settings') or job.get('shared_setup','')
    teppan_writer = bool(model_writer and req.get('teppan_h3_27b'))
    if teppan_writer:
        from film_v2 import teppan_h3
    style = req['visual_style']
    if teppan_writer and style in ('真人電影', '動畫', '依故事決定') and teppan_h3.authored_3d(fixed, brief):
        style = '3D 動畫'
    if req.get('fixed_reference_version')==1 and not fixed:
        raise ValueError('當段缺少固定角色表與場景設定，請重新產生劇本。')
    hidden = set()
    if job.get('kitchen'):
        planned_hidden = seg.get('absent_cast_pictures')
        hidden = (set(planned_hidden) if planned_hidden is not None and not correction else
                  kitchen_absent_pictures(brief + ('\n' + correction if correction else ''), fixed))
    writer_fixed = teppan_h3.local_reference_settings(
        fixed, '\n'.join(filter(None, (brief, correction))), hidden) if teppan_writer else fixed
    if job.get('kitchen'):
        fixed = '\n'.join(line for line in fixed.splitlines()
                         if not any(int(n) in hidden for n, _ in _CAST_BINDING.findall(line)))
    brief = _PICTURE_TAG.sub(lambda m: f'<Picture {int(m[1])+offset}>', brief)
    fixed = _PICTURE_TAG.sub(lambda m: f'<Picture {int(m[1])+offset}>', fixed)
    writer_fixed = _PICTURE_TAG.sub(lambda m: f'<Picture {int(m[1])+offset}>', writer_fixed) if teppan_writer else fixed
    task={'seconds':seg['seconds'],'style':style,'sound_mode':req['sound_mode'],
          'reference_count':len(originals)+offset,
          'current_clip_commission':brief}
    # 9B 看圖會自己猜物種：原創吉祥物蕉彌被寫成兔子、生物、貓科（實測 c15e16581a5e 變成黃貓）。
    # 9B 每段重寫服裝會讓角色換衣服（MV 實測 5a114b855bf1 小語四段四套），改成靠圖定義。
    task['reference_identity'] = (
        'For every character with a <Picture N>, never guess a species, animal or category from the picture. '
        'Define them as name + <Picture N> + "appearance and costume exactly as in <Picture N>", adding only wording '
        'copied from the shared settings (or a commissioned outfit change); never describe hair, clothes or '
        'accessories from your own reading of the picture, and do not re-describe costumes in shots.')
    if job.get('kitchen'):
        task['cast_instruction'] = (
            'Use only the actors commissioned for this segment. Shared settings identify assets, '
            'and the previous frame is continuity only. Unavailable picture numbers must not '
            'appear in the prompt. Characters visible only in the previous frame cannot become '
            'new subjects or reappear in the commissioned shots.'
        )
        task['timing_instruction'] = (
            f'All camera cuts, motion, performance and complete spoken lines must fit in the '
            f'{seg["seconds"]:g}-second clip. Budget time for natural delivery and overlap simultaneous '
            'actions when appropriate. Do not add setup, extra dialogue or an ending beyond the commission.'
        )
    total=seg.get('segment_count') or len(job.get('segments',[])) or 1
    final=not job.get('kitchen') and seg['index']==total-1
    first = previous_clip_index(seg) is None
    cut = opens_with_cut(job, seg)
    task['clip_opening'] = {
        'position': 'first' if first else 'cut' if cut else 'continuation',
        'instruction': (
            'Begin the commissioned film opening.' if first else
            'Start Shot 1 in the commissioned new setting at the first frame. Begin with its local action, '
            'without showing the previous shot, holding on the old setting, or inventing a transition.'
            if cut else
            'Start Shot 1 at the exact ongoing narrative state inherited from the prior segment. Do not re-establish, '
            'reset actors or props, replay actions, or restart dialogue. Camera cuts are permitted when story time '
            'and physical continuity are preserved; honor any explicit commissioned scene or time transition.'
        ),
    }
    authored_clip = (seg.get('authored_clip_commission', req.get('authored_clip_commissions', False))
                     or (req.get('teppan_h3_27b') and req.get('authored_act_commissions')))
    if seg['index'] > 0 and req.get('python_auto_handoff') and not authored_clip and not job.get('kitchen') and not cut:
        previous = job['segments'][seg['index'] - 1]['director_plan']['event'].splitlines()[-1]
        task['already_established'] = re.sub(r'<Picture (\d+)>',
            lambda m:f'<Picture {int(m[1])+offset}>',previous)
    task['clip_boundary']={'position':'final' if final else 'intermediate',
        'instruction':('Complete only the commissioned film ending.' if final else
                       'Continue the current scene through this production boundary. Do not invent a stop, closing beat or music ending. '
                       'Preserve any pause or resolution explicitly required by the local commission.')}
    if writer_fixed:task['fixed_reference_settings']=writer_fixed
    continuity = None
    if req.get('teppan_h3_27b'):
        from film_v2 import teppan_notebook, teppan_drama
        if req.get('teppan_drama_card') == teppan_drama.VERSION:
            task['drama_execution'] = teppan_drama.NATIVE
            if stage_anchor := teppan_drama.anchor(req.get('teppan_stage_anchor')):
                task['stage_anchor'] = stage_anchor
        continuity = seg.get('physical_continuity') or teppan_notebook.payload(brief)
        if continuity:
            task['physical_continuity'] = continuity
            task['reference_identity'] = (
                'Reference pictures identify the same commissioned actors, not their current wardrobe. '
                'Start with the approved physical_continuity.start even if wardrobe in a reference differs. '
                'Changes are achieved only at their commissioned shots, never at the start or by replaying a prior action. '
                'Carry the rest unchanged and keep offscreen props where recorded; never add absent actors.')
    task['adaptation']='cinematography only: freely choose shots, camera moves, coverage and lighting; current_clip_commission events, actors, dialogue and outgoing state are immutable'
    locks = authored_dialogue(brief, fixed) if authored_clip and not correction and req['sound_mode'] != 'ambient' else []
    if locks:
        task['authored_dialogue'] = locks
        task['dialogue_contract'] = (
            'Each listed line must be spoken exactly once by its named speaker, never by the addressee. '
            'The approved dialogue row restates the same line from the action; never make it another shot or repeat it. '
            'In subject_definitions, bind each speaking <Subject N> to its exact reference <Picture N> on one line. '
            'Use the native H3 speaker and dialogue tags, with natural shot prose: write the speaker\'s '
            '<Subject N> (Sx) right before each line\'s speech verb, and never put another actor\'s (Sx) tag '
            'between the speaker and the line, because H3 voices a line with the nearest preceding (Sx). '
            'The continuation picture has no speaking identity. Preserve the authored actor performing each action.'
        )
    if model_writer and req.get('teppan_h3_27b') and req['sound_mode'] != 'ambient':
        from film_v2.teppan_h3 import named_dialogue
        if named := named_dialogue(brief):
            task['authored_named_dialogue'] = named
            task['named_dialogue_contract'] = (
                'Keep the source name immediately after <Subject N> is in subject_definitions, then a comma '
                'and the English description. Use that same subject in the shot, preserve any established picture '
                'or S voice binding, and express the listed delivery as English before <d>. Copy every line verbatim. '
                'The lock restates the action; do not repeat it as another line. Never equate an ambiguous alias '
                'with another character or assign an existing S voice based on the subject number.'
            )
    task['genres']=[GENRES[g] for g in req.get('genres',[])]
    if motion_prefix(job, seg):
        task['motion_context']='The first five render frames continue the preceding clip and are trimmed before delivery. Continue its motion into this local event; do not replay the previous event. Context is not another actor or numbered Picture reference.'
    if tail:
        task['continuity_reference']='<Picture 1> is the previous last frame anchored at frame zero. Continue from its exact composition, poses, and eyelines; this image is not another actor.'
    elif deferred_tail:
        task['continuity_reference']=('<Picture 1> is the previous last frame anchored at frame zero, supplied when H3 renders. '
             'Continue the same ongoing scene and poses at the opening without replaying the previous event. '
             'This is not an actor or a character reference.')
    if correction:task.update(original_prompt=base,local_correction=correction)
    text=json.dumps(task,ensure_ascii=False)
    guide = teppan_h3.TEPPAN_H3_GUIDE if teppan_writer else Path(cfg['guides']['ref']).read_text(encoding='utf-8')
    writer = WRITER
    if teppan_writer:
        writer = writer.replace("use the guide's stable speaker IDs (S1), (S2)",
                                'preserve the authored S voice IDs')
    system=guide+'\n'+writer+'\n'+H3_SKILL_TIPS+'\n'+FILM_INTENSITY[req['intensity']]
    refs=([tail] if tail else [])+list(originals)
    withheld = {n + offset for n in hidden}
    pictures = _pictures(refs) if not withheld and not deferred_tail else []
    if withheld or deferred_tail:
        for n, path in enumerate(refs, 1):
            picture_number = n + int(bool(deferred_tail))
            if picture_number not in withheld:
                pictures.extend([('text', f'<Picture {picture_number}>:'), _pictures([path])[1]])
    if dest:atomic_json(Path(dest)/(artifact_prefix+'repair_request.json'),{'system':system,'user':text})
    if seg.get('force_thinking'):
        # 使用者對卡住的這段按了「蕉彌開 Thinking 重寫」：只有這段開思考。
        cfg=dict(cfg,rewriter=dict(cfg['rewriter'],thinking=True,max_length=16384))
    for attempt in range(req['rewrite_retries']+1):
        call_cfg=cfg
        if attempt and cfg.get('rewriter',{}).get('thinking'):
            # 退稿重寫只是補格式／台詞，不需要再想 16K：關掉思考，約 20 秒交稿。
            from banana_mv.services import DEFAULTS
            call_cfg=dict(cfg,rewriter=dict(cfg['rewriter'],thinking=False,
                                            max_length=DEFAULTS['rewriter']['max_length']))
        try:
            raw=(model_writer or app.backend.rewrite_local)(call_cfg,system,[('text',text)]+pictures,uuid.uuid4().hex[:8])
        except (ValueError, RuntimeError, TimeoutError, OSError) as error:
            if not model_writer:raise
            target=Path(dest) if dest else app.job_dir(job['id'])
            (target/(f'{artifact_prefix or str(seg["index"]).zfill(2)+"_"}rewrite_rejected_{attempt:02d}.txt')).write_text(str(error),encoding='utf-8')
            if attempt==req['rewrite_retries']:raise
            text+='\nReturn a complete corrected H3 prompt; the previous attempt failed: '+str(error)
            continue
        target=Path(dest) if dest else app.job_dir(job['id'])
        (target/(f'{artifact_prefix or str(seg["index"]).zfill(2)+"_"}rewrite_raw_{attempt:02d}.txt')).write_text(raw,encoding='utf-8')
        try:
            if req.get('h3_validation_version')==1:
                from banana_mv.direction_contract import last_complete_h3, validate_h3_sections
                validate_h3_sections(last_complete_h3(_text(raw).strip()))
            normalized = normalize_prompt(raw,len(refs)+int(bool(deferred_tail)))
            if model_writer and req.get('teppan_h3_27b'):
                from film_v2.teppan_h3 import translate_visual_terms, validate_voice_codes
                validate_voice_codes(normalized, brief, locks)
                normalized = translate_visual_terms(normalized, job, seg)
            if continuity:
                normalized = teppan_notebook.imprint(normalized, continuity)
            if req.get('teppan_h3_27b') and locks:
                from banana_mv.direction_contract import clean_h3_non_shot_dialogue
                normalized = clean_h3_non_shot_dialogue(normalized)
            if (job.get('kitchen') and locks and not
                    (model_writer and req.get('teppan_h3_27b') and req.get('teppan_exact_act_times'))):
                # Repair known authored voice IDs before the structural validator can reject missing tags.
                from banana_mv.direction_contract import fix_speaker_tags
                normalized, early_voice_fixes = fix_speaker_tags(normalized, locks, pin_authored_role=True)
                if early_voice_fixes:
                    logging.getLogger(__name__).info('第 %d 段於格式檢查前補回固定對白 ID', seg['index'] + 1)
            if model_writer and req.get('teppan_h3_27b'):
                from film_v2.teppan_h3 import pin_imported_cuts
                normalized = pin_imported_cuts(normalized, brief)
                if req.get('teppan_exact_act_times'):
                    from film_v2.teppan_h3 import pin_imported_dialogue
                    normalized = pin_imported_dialogue(normalized, locks, brief)
            prompt = validate_film_format(
                normalized,seg['seconds'],req['sound_mode'],
                shot_headings_only=bool(model_writer and req.get('teppan_h3_27b')))
            if withheld.intersection(int(n) for n in _PICTURE_TAG.findall(prompt)):
                raise ValueError('Remove unavailable character reference pictures from the complete H3 prompt.')
            from banana_mv.direction_contract import fix_speaker_tags, speaker_missing
            missing = speaker_missing(prompt, locks)
            if missing and attempt < req['rewrite_retries']:
                # 說話的人沒定義成 <Subject N>，H3 不知道該用誰的聲音：退回重寫（最後一次就照常出菜）。
                raise ValueError('Define every speaking actor in subject_definitions with their <Picture N> and tag '
                                 'each line as <Subject N> (Sx) says, <d>…</d>. Missing: '
                                 + '、'.join(f'{lock["speaker"]} {lock["reference"]}「{lock["line"]}」' for lock in missing))
            prompt, repaired = fix_speaker_tags(prompt, locks)
            if repaired:
                logging.getLogger(__name__).warning('第 %d 段補上說話者：%s', seg['index'] + 1, '、'.join(repaired))
            try:
                validate_authored_dialogue(prompt, locks)
            except ValueError as warning:
                logging.getLogger(__name__).warning('第 %d 段台詞提醒：%s', seg['index'] + 1, warning)
            if model_writer:
                from film_v2.teppan_h3 import validate_generated
                validate_generated(prompt,job,seg,locks)
            return prompt
        except ValueError as error:
            # 記下退稿原因，才看得出為什麼一直重寫。
            logging.getLogger(__name__).warning('第 %d 段第 %d 次稿被退：%s',seg['index']+1,attempt+1,error)
            (target/(f'{artifact_prefix or str(seg["index"]).zfill(2)+"_"}rewrite_rejected_{attempt:02d}.txt')).write_text(str(error),encoding='utf-8')
            if attempt==req['rewrite_retries']:raise
            text+='\nReturn corrected complete prompt. '+str(error)


def inputs(job,cfg):
    originals=[app.backend.safe_child(app.job_dir(job['id']),p) for p in job['sources']['images']]
    if not all(p.is_file() for p in originals):raise ValueError('角色參考素材遺失。')
    if len(originals)!=len(job['images_comfy']):raise ValueError('專案圖片數量不符。')
    job['images_comfy'] = [
        app.backend.upload_comfy_image(cfg, f'banana_film_{job["id"]}_{i}{source.suffix}',
                                      source.read_bytes(), 'application/octet-stream')
        for i, source in enumerate(originals)
    ]
    return originals,None,None


_TOTAL_DURATION = re.compile(
    r'(?i)(?:全片|全長|影片長度|短片長度|影片總長|總長|總時長|總時間|片長|總計|total\s+duration|total\s+length|total\s+runtime|(?:film|video)\s+(?:duration|length|runtime))'
    r'\s*(?:[:：=]|為|是|約)?\s*(\d+(?:\.\d+)?)\s*(?:秒鐘?|s(?:ec(?:onds?)?)?\b)')


_NATURAL_FILM_DURATION = re.compile(
    r'(?im)(?:^|[。！？\n])\s*(?:請|我要|幫我)?\s*'
    r'(?:(?:生成|製作|拍攝|創作|拍出|做出)\s*)?'
    r'(?:一支|一部|一段)\s*(\d+(?:\.\d+)?)\s*'
    r'(?:秒(?:鐘)?|s(?:ec(?:onds?)?)?\b)'
)

def _total_from_complete_shot_timeline(story):
    """Use the same SHOT parser as the manual work-order compiler."""
    from banana_mv.film_manual import _FILM_SHOT_HEADER, _native_master_storyboard, parse_shot_time
    shots = [(int(match[1]), parse_shot_time(match[2]), parse_shot_time(match[3]))
             for match in _FILM_SHOT_HEADER.finditer(_native_master_storyboard(story))]
    if not shots:
        return None
    previous=0.0
    for expected, (number,start,end) in enumerate(shots,1):
        if (number != expected or abs(start-previous)>0.051
            or end<=start or end>300):
            return None
        previous=end
    return previous if 6 <= previous <= 300 else None


def _strip_manual_duration_header(story):
    """手動全咒上方只寫了「全片 20 秒」之類的長度說明時，切掉那行再交給分段器。"""
    source=story.strip()
    starts=[m.start() for m in re.finditer(r'(?im)^[ \t]*(?:subject_definitions:|===\s*CLIP\b|ACT\s*0*1\b)',source)]
    if not starts or starts[0]==0:
        return story
    header=source[:starts[0]]
    if len(header.strip())>60:
        return story
    try:
        if declared_film_seconds(header) is None:
            return story
    except ValueError:
        return story
    return source[starts[0]:]


def declared_film_seconds(story):
    """Detect an authored full runtime, never a standalone action timestamp."""
    declared=[float(m[1]) for m in _TOTAL_DURATION.finditer(story)]
    declared += [float(m) for m in re.findall(
        r'(?im)^\s*total runtime\s*:\s*(\d+(?:\.\d+)?)\s*(?:seconds?|s)\b', story)]
    if not declared:
        declared = [float(m) for m in re.findall(
            r'(?im)^\s*(\d+(?:\.\d+)?)\s*[- ]?\s*(?:seconds?|s\b|秒)\s*(?=cinematic|film|short|電影|短片|影片|$)', story)]
    # Natural director brief: '生成一支40秒、超寫實電影質感的短片'.
    declared += [float(m[1]) for m in _NATURAL_FILM_DURATION.finditer(story)]
    if not declared:
        declared=[float(m) for m in re.findall(
            r'(?<![\d.])(\d+(?:\.\d+)?)\s*'
            r'(?:秒(?:鐘)?|[sS])\s*(?:短片|影片|全片)', story)]
    if not declared:
        return _total_from_complete_shot_timeline(story)
    if any(not 6<=value<=300 for value in declared):
        raise ValueError('提示詞全片時間需在 6–300 秒之內。')
    if max(declared)-min(declared)>0.01:
        raise ValueError('提示詞有不同的全片秒數，請先統一。')
    return declared[0]


def start(req, *, prompt_test=False, native_kitchen=False, validate_only=False, rough_kitchen=False):
    req=dict(req)
    req.pop('teppan_rough_cue', None)
    if rough_kitchen:
        from banana_mv.film_kitchen import rough_cue_text
        menu = rough_cue_text(req.get('kitchen_menu'))
        for key in ('storyboard_version', 'storyboard_continuity', 'verified_teppan_preview',
                    'teppan_exact_act_times', 'teppan_drama_card', 'teppan_stage_anchor'):
            req.pop(key, None)
        req.update(kitchen_mode=True, teppan_h3_27b=True, teppan_rough_cue=True,
                   prompt=menu, auto_cast_frames=False, cast_fitting=False, rewriter_thinking=False)
    if validate_only and not (native_kitchen or rough_kitchen):
        raise ValueError('格式預檢僅限鐵板燒手動全咒。')
    if native_kitchen:
        from banana_mv.direction_contract import validate_h3_sections
        from banana_mv.film_manual import split_native_h3
        story = req.get('kitchen_menu')
        if not isinstance(story, str) or not 1 <= len(story.strip()) <= 30000:
            raise ValueError('請貼上完整 H3 全咒，最多 30000 字。')
        from film_v2.teppan_specs import cap_for_width
        cap = cap_for_width(req.get('aspect', '16:9'), req.get('width'))
        chosen = req.get('max_seconds', 'auto')
        selected_clip = req.get('fixed_segment_seconds')
        if selected_clip is not None and (type(selected_clip) is not int or selected_clip not in (5, 10, 15) or selected_clip > cap):
            raise ValueError(f'此解析度每段最多 {cap} 秒，請選擇可用的每段秒數。')
        if chosen != 'auto' and (type(chosen) not in (int, float) or not math.isfinite(chosen) or not 5 <= chosen <= 300):
            raise ValueError('手動全咒片長需在 5–300 秒。')
        clips = split_native_h3(story, min(selected_clip or 10, cap) if chosen == 'auto' else chosen)
        for i, (seconds, text) in enumerate(clips, 1):
            if seconds != 5 and not 124/FPS - 1e-8 <= seconds <= cap:
                raise ValueError(f'第 {i} 段片長超出上限 {cap} 秒或不是合法的 5 秒／5.17 秒以上；多段請分別標 CLIP。')
            try:
                validate_h3_sections(text)
            except ValueError as error:
                raise ValueError(f'第 {i} 段：{error}') from None
        total = sum(seconds for seconds, _ in clips)
        if chosen != 'auto' and abs(total - chosen) > 0.05:
            raise ValueError(f'CLIP 合計 {total:g} 秒，和選擇的 {chosen:g} 秒不同。請對齊，或選自動片長。')
        req.pop('storyboard_version', None)
        req.update(kitchen_mode=True, teppan_h3_27b=False, prompt=story, kitchen_shared_setup='',
                   max_seconds=total, segment_seconds=cap, duration_preference='selector',
                   auto_cast_frames=False, cast_fitting=False, rewriter_thinking=False)
    if prompt_test and not (req.get('teppan_h3_27b') and req.get('kitchen_mode')):
        raise ValueError('試寫只能使用完整的鐵板燒分鏡。')
    if req.get('teppan_h3_27b') and not (rough_kitchen or (req.get('kitchen_mode') and isinstance(req.get('storyboard_version'),str))):
        raise ValueError('27B H3 備稿只支援已確認版本的蕉彌鐵板燒分鏡。')
    if req.get('kitchen_mode'):
        shared = req.get('kitchen_shared_setup', '')
        if not isinstance(shared, str) or len(shared) > 12000:
            raise ValueError('共同設定最多 12000 字。')
        menu = req.get('kitchen_menu', req.get('prompt', ''))
        if not isinstance(menu, str) or not menu.strip():
            raise ValueError('請填寫第一道菜單。')
        for flag in ('auto_cast_frames', 'cast_fitting'):
            if type(req.get(flag, False)) is not bool:
                raise ValueError('沒圖角色的補圖設定必須為勾選值。')
        req.update(auto_director=not native_kitchen, script_review=False, face_refine=False, upscale_1080p=False)
        from banana_mv.film_act import kitchen_delivery
        delivery = {} if native_kitchen else kitchen_delivery(menu)
        resolution = delivery.pop('_resolution', None)
        req.update(delivery)
        if resolution is not None:
            req['width'] = {480: 854, 576: 1024, 720: 1280}[resolution] if req.get('aspect') == '16:9' else resolution
        if not rough_kitchen and req.get('max_seconds') == 'auto':
            from banana_mv.teppan_timing import estimate_menu
            req['max_seconds'] = estimate_menu(menu)['seconds']
            req['kitchen_estimated'] = True
    sampling_steps=req.get('sampling_steps',8)
    if type(sampling_steps) is not int or sampling_steps not in (6,8):
        raise ValueError('採樣步數僅支援 6 或 8。')
    story=req.get('prompt','')
    if not isinstance(story,str) or not 1<=len(story.strip())<=30000:raise ValueError('請填寫故事，最多 30000 字。')
    selected=req.get('max_seconds',300)
    preference=req.get('duration_preference','selector' if 'max_seconds' in req else 'prompt')
    if preference not in ('prompt','selector','custom'):
        raise ValueError('未知的全片秒數選擇方式。')
    declaration=declared_film_seconds(story) if preference=='prompt' else None
    if preference=='prompt' and declaration is not None:
        maximum=declaration;duration_source='prompt'
    else:
        maximum=300 if preference=='prompt' else selected;duration_source='custom' if preference=='custom' else 'prompt_ceiling' if preference=='prompt' else 'selector'
    chunk=req.get('segment_seconds','auto')
    if req.get('teppan_h3_27b') and req.get('width') is not None:
        from film_v2.teppan_specs import cap_for_width
        max_cap = cap_for_width(req.get('aspect', '16:9'), req['width'])
        if chunk == 'auto':
            chunk = max_cap
        elif type(chunk) in (int, float) and chunk > max_cap:
            raise ValueError(f'這個解析度每段最多 {max_cap} 秒。')
    dynamic=chunk=='auto'
    if dynamic:chunk=15
    if isinstance(chunk,bool) or not isinstance(chunk,(int,float)) or chunk not in ((5,6,10,15) if req.get('kitchen_mode') else (6,10,15)):raise ValueError('分段秒數不在可用範圍。')
    if rough_kitchen and selected == 'auto':
        from banana_mv.film_kitchen import resolve_seconds
        maximum, req['kitchen_estimated'] = resolve_seconds(menu, selected, cap=chunk)
    minimum_total = 5 if req.get('kitchen_mode') else 6
    if isinstance(maximum,bool) or not isinstance(maximum,(int,float)) or not math.isfinite(maximum) or not minimum_total<=maximum<=300:
        raise ValueError(f'片長上限為 {minimum_total}–300 秒。')
    estimated_storyboard = (req.get('kitchen_mode') and req.get('storyboard_version')
                            and req.get('storyboard_estimated_seconds') is True)
    exact = not estimated_storyboard and (declaration is not None or preference in ('custom', 'selector'))
    tolerance=1.5 if exact else 0.0
    req.update(production='film',fixed_reference_version=1,h3_validation_version=1,
               duration_contract_version=3,duration_source=duration_source,target_is_exact=exact,
               timeline_tolerance=tolerance,target_seconds=float(maximum),
               max_seconds=min(300.0,float(maximum)+tolerance),segment_seconds=float(chunk),
               ten_second_delivery_v2=(float(chunk)==10.0),
               segment_policy='dynamic' if dynamic else 'capped',dynamic_min_seconds=10.0 if dynamic else 124/FPS,planning_contract_version=2,film_motion_version=2,
               sampling_steps=sampling_steps,visual_style=req.get('visual_style','真人電影'),sound_mode=req.get('sound_mode','ambient'),
               rewrite=True,story_plan=True,project_scope='full',director=req.get('director','auto'))
    if req.get('mode','chain5') not in ('independent','chain','chain5'):raise ValueError('未知連續性模式。')
    req.setdefault('mode','chain5');req.setdefault('intensity','normal')
    if req['intensity'] not in FILM_INTENSITY:raise ValueError('未知攝影強度。')
    if req['visual_style'] not in ('真人電影','動畫','特攝','依故事決定'):raise ValueError('未知影像風格。')
    if req['sound_mode'] not in ('auto','ambient','dialogue'):raise ValueError('未知聲音模式。')
    req['rewrite_retries']=rewrite_retry_count(req)
    req.setdefault('auto_director',True);req.setdefault('script_review',True)
    if not isinstance(req['auto_director'],bool) or not isinstance(req['script_review'],bool):
        raise ValueError('自動導演與劇本確認必須為勾選值。')
    if not req['auto_director'] and req.get('rewriter_thinking') is True:
        req['rewriter_thinking'] = False
    cfg = app.backend.project_config(req)
    req['python_auto_handoff']=req['auto_director']
    req['duration_policy']='flexible' if req['auto_director'] else 'ceiling'
    genres=req.get('genres',[])
    if not isinstance(genres,list) or any(not isinstance(g,str) or g not in GENRES for g in genres):
        raise ValueError('請選擇有效題材。')
    req['genres']=list(dict.fromkeys(genres)) if req['auto_director'] else []
    if 'image_slots' in req:
        slots=req['image_slots']
        if not isinstance(slots,list) or len(slots)!=9 or any(x is not None and (not isinstance(x,str) or not x) for x in slots):
            raise ValueError('圖片需使用九個獨立格，空格填 null。')
        req['image_ids']=[x for x in slots if x is not None]
    ids=req.get('image_ids',[])
    if not isinstance(ids,list):raise ValueError('圖片素材需為清單。')
    if ids:ids=reference_images(ids,req['mode']=='chain')
    if req['mode']=='chain5' and not (prompt_test or validate_only):
        from banana_mv.film_continuity import preflight_nodes
        app.preflight(cfg,preflight_nodes())
    rows=[app.backend.asset(aid) for aid in ids]
    if any(r['kind']!='image' for r in rows):raise ValueError('角色／場景參考需為圖片。')
    originals=[app.backend.LIBRARY/r['file'] for r in rows]
    if not isinstance(req.get('upscale_1080p', False), bool):
        raise ValueError('升頻設定必須是布林值。')
    if type(req.get('upscale_resolution', 1080)) is not int or req.get('upscale_resolution', 1080) not in (1080, 1440):
        raise ValueError('升頻解析度必須為 1080P 或 1440P。')
    if not isinstance(req.get('face_refine', False), bool):
        raise ValueError('遠景救臉設定必須為布林值。')
    if req.get('face_refine'):
        from banana_mv.face_refine import references, template
        selected = references(req, len(rows))
        template(app, cfg, dual=len(selected) == 2, distant_only=req.get('upscale_resolution') == 1440)
    map_story(req,story,len(rows))
    manual_plan=None
    from banana_mv.film_act import split_act_commissions, split_act_native, split_clip_commissions
    if rough_kitchen:
        from banana_mv.film_kitchen import rough_cue_plan
        req.update(manual_h3=False, fixed_reference_version=0)
        manual_plan = rough_cue_plan(req, menu, shared, len(rows),
                                     req.get('project_name') or '新短片', maximum)
    elif req['auto_director']:
        req['manual_h3']=False  # Even a user-authored ACT outline MUST reach the 9B writer.
        # Director mode: Python dispatches immutable ACT commissions and one
        # shared reference/world table. The 9B local WRITER alone converts each
        # commission into the six-field MiniMax H3 filming prompt.
        if req.get('kitchen_mode'):
            from banana_mv.film_kitchen import authored_act_plan
            manual_plan = authored_act_plan(req, menu, shared.strip(), len(rows),
                                            req.get('project_name') or '新短片')
            if manual_plan is not None:
                req['authored_act_commissions'] = True
            elif req.get('teppan_h3_27b'):
                raise ValueError('27B 已確認分鏡無法解析為 ACT，禁止轉給 9B 規劃。')
        acts = split_act_commissions(story) if manual_plan is None else None
        clips = split_clip_commissions(story, float(chunk)) if acts is None and manual_plan is None else None
        if acts is not None or clips is not None:
            if acts is not None:
                shared, blocks = acts
                commissions = [(seconds, 'story', brief) for seconds, brief in blocks]
                authored_source = 'authored_acts'
                req['authored_act_commissions'] = True
            else:
                shared, commissions = clips
                authored_source = 'authored_clips'
                req['authored_clip_commissions'] = True
            authored_seconds = sum(seconds for seconds, _, _ in commissions)
            if preference=='prompt' and declaration is None:
                req.update(target_seconds=authored_seconds,
                           max_seconds=min(300.,authored_seconds+1.5),
                           timeline_tolerance=1.5,target_is_exact=True,
                           duration_source=authored_source)
            plan_data={'title':str(req.get('project_name') or ('ACT 自動導演' if acts else 'CLIP 自動導演')),
                       'shared_setup':shared,
                       'segments':[{'seconds':seconds,'mode':mode,'brief':brief}
                                   for seconds,mode,brief in commissions]}
            manual_plan=validate_plan(json.dumps(plan_data,ensure_ascii=False),req,len(rows))
            validate_planned_duration(manual_plan,req)
    else:
        # Manual mode: Python slices ONLY existing full H3 prompts.
        # It may remap input Picture ordinals and native render frame counts,
        # but must not infer a shared_setup or compose/voice any H3 content.
        from banana_mv.film_manual import CLIP, split_native_h3, make_manual_plan
        manual_story = _strip_manual_duration_header(story)
        manual_clips = clips if native_kitchen else split_act_native(manual_story)
        if manual_clips is None:
            ceiling = float(req['segment_seconds'])
            has_clips = bool(CLIP.search(manual_story))
            if not has_clips and req['target_is_exact'] and float(req['target_seconds']) > ceiling+1e-8:
                raise ValueError(f'單段 H3 全咒最多 {ceiling:g} 秒（生成分段上限），但全片設定是 '
                                 f'{float(req["target_seconds"]):g} 秒。請把全片改成 {ceiling:g} 秒以內，'
                                 '或用 === CLIP 1 (10s) === 分段，每段各寫一份六欄全咒。')
            # 沒指定全片長度時，單段全咒就是一段，長度取分段上限。
            single_seconds=min(float(req['target_seconds']),ceiling)
            manual_clips=split_native_h3(manual_story,single_seconds)
        for index,(seconds,h3_prompt) in enumerate(manual_clips,1):
            if not h3_prompt.lstrip().startswith('subject_definitions:'):
                raise ValueError(f'純提示詞第 {index} 段必須是使用者完成的 MiniMax H3 六欄全咒；Python 不代填共同設定、鏡頭或台詞。')
            from banana_mv.direction_contract import validate_h3_sections
            validate_h3_sections(h3_prompt)
        authored=sum(seconds for seconds,_ in manual_clips)
        if not (native_kitchen and authored == 5) and not 124/FPS-1e-8<=authored<=300:
            raise ValueError('H3 全咒總長需在 5.17–300 秒。')
        if authored > float(req['target_seconds']) + float(req['timeline_tolerance']) + 1e-8:
            raise ValueError(f'手動全咒總時長 {authored:.2f} 秒超過本次設定 {float(req["target_seconds"]):g} 秒。')
        # 全片設定是「上限」：照使用者寫的分段秒數精確交付，短於上限也可以。
        from banana_mv.film_continuity import render_frames
        delivery=[round(seconds*FPS) for seconds,_ in manual_clips]
        renders=[render_frames(f) if i and req['mode']=='chain5' else 5+17*math.ceil((f-5)/17)
                 for i,f in enumerate(delivery)]
        req.update(target_seconds=authored,max_seconds=min(300.,authored+1.5),
                   timeline_tolerance=1.5,target_is_exact=True,duration_source='manual_clips',
                   # 精確交付使用者寫的秒數（多渲染再裁掉）；超過 H3 安全影格數才退回網格對齊。
                   authored_segment_master=max(renders)<=362)
        req['manual_h3']=True
        manual_plan=make_manual_plan(manual_clips,req,normalize_prompt,map_story,
                                     len(rows),validate_manual_sound,
                                     title=str(req.get('project_name') or '手動 H3 原生攝影'))
    continuity_rows = req.pop('storyboard_continuity', None)
    if req.get('teppan_h3_27b') and continuity_rows is not None:
        from film_v2.teppan_notebook import assign_segments
        assign_segments(manual_plan['segments'], continuity_rows)
    size=dimensions(req.get('aspect','16:9'),req.get('width'));out=output_dimensions(req.get('aspect','16:9'),req.get('width'))
    if validate_only:
        return {'valid': True, 'segments': len(manual_plan['segments']), 'duration': manual_plan['duration'], 'llm': False}
    if not manual_plan:
        if not Path(cfg['guides']['ref']).is_file():raise ValueError('請先執行 Colab ② 下載 9B 與原生指南。')
        if not req.get('teppan_h3_27b'):
            app.preflight(cfg,{'encoder':{'class_type':'CLIPLoader','inputs':{'clip_name':cfg['rewriter']['model']}},
                               'generate':{'class_type':'TextGenerate','inputs':{}}})
    if not req['script_review'] and not prompt_test:
        app.preflight(cfg,app.build_workflow([r['comfy_name'] for r in rows],None,*size,124,'',0,
                                           **app.graph_options(req,6)))
    if not app.GPU_LOCK.acquire(blocking=False):raise ValueError('已有作品製作中，請先等它完成。')
    try:
        if not prompt_test:
            q=app.backend.comfy(cfg,'/queue')
            if q.get('queue_running') or q.get('queue_pending'):raise ValueError('ComfyUI 還有工作，請稍後再開拍。')
        seed=req.get('seed')
        if seed in ('',None):seed=random.randrange(2**48)
        if isinstance(seed,bool) or not str(seed).isdigit() or not 0<=int(seed)<2**48:raise ValueError('Seed 需為 0–281474976710655 的整數。')
        job_id=uuid.uuid4().hex[:12];work=app.RUNS/job_id;work.mkdir()
        source_dir=work/'sources';source_dir.mkdir();paths=[]
        for i,p in enumerate(originals):
            target=source_dir/f'image_{i}{p.suffix.lower()}';shutil.copyfile(p,target);paths.append(str(target.relative_to(work)))
        job={'id':job_id,'status':'planning_story','created':time.time(),'request':req,
             'face_refine_chain': bool(req.get('face_refine') and req['mode'] in ('chain', 'chain5')
                                       and not (req.get('upscale_1080p') and req.get('upscale_resolution') == 1440)),
             'duration':manual_plan['duration'] if manual_plan else 0,
             'segments':manual_plan['segments'] if manual_plan else [],'size':size,'output_size':out,'seed':int(seed),'settings_version':2,
             'images_comfy':[r['comfy_name'] for r in rows],'sources':{'images':paths},
             'title':str(req.get('project_name') or '新短片')[:120],'timeline_source':'film_plan',
             'note':'H3 原生影音生成；未做 GPU 品質驗證，跨段聲線與音樂不保證一致。'}
        if manual_plan:
            # Identical to Classic MV's saved handoff contract: a fixed
            # reference table lives alongside local segment commissions.
            job['shared_setup']=manual_plan['shared_setup']
            job['title']=manual_plan['title']
            if rough_kitchen:
                job['timeline_source'] = 'rough_cue'
            elif req.get('authored_act_commissions'):
                job['timeline_source'] = 'authored_acts'
            else:
                job['timeline_source']='authored_clips' if req.get('authored_clip_commissions') else 'manual_native_h3'
            atomic_json(work/'director_plan.json',dict(manual_plan,
                         input_sha256=hashlib.sha256(story.encode('utf-8')).hexdigest()))
        if req.get('kitchen_mode'):
            from banana_mv.film_kitchen import new_attempt
            attempt = new_attempt(menu, maximum)
            if native_kitchen:
                attempt['native_h3'] = True
            if rough_kitchen and req.get('kitchen_estimated'):
                attempt['estimated'] = True
            attempt['clips'] = list(range(len(job['segments'])))
            job['kitchen'] = {'dishes': [{'attempts': [attempt]}], 'auto_first_assembly': not rough_kitchen}
        if prompt_test:
            job['prompt_test'] = True
            job['note'] = '模擬製片；H3 未提交，沒有影片或實際尾幀。'
            args = (job, cfg, [work / name for name in paths])
        else:
            args = (job, cfg, *inputs(job,cfg))
        app.write_state(job)
        threading.Thread(target=worker,args=args,daemon=True).start()
        return job
    except Exception:app.GPU_LOCK.release();raise


def save_script(job_id,draft,revision,render=False):
    """Only unrendered review drafts may change. Approval atomically starts rendering."""
    if not app.GPU_LOCK.acquire(blocking=False):raise ValueError('已有作品製作中，請稍後再確認劇本。')
    handed_off=False
    try:
        job=app.read_state(job_id)
        if job['request'].get('production')!='film' or job['status']!='script_ready':
            raise ValueError('只有尚未開拍的劇本草稿可以修改或確認。')
        if not isinstance(revision,str) or revision!=job.get('script_revision'):
            raise ValueError('劇本已有更新，請重新開啟作品後再確認，避免覆蓋新版。')
        if not isinstance(draft,dict):raise ValueError('缺少劇本。')
        if job['request'].get('manual_h3'):
            from banana_mv.film_manual import make_manual_plan
            clips=[(row.get('seconds'),row.get('brief')) for row in draft.get('segments',[])]
            plan=make_manual_plan(clips,job['request'],normalize_prompt,map_story,
                                  len(job['images_comfy']),validate_manual_sound,
                                  title=str(draft.get('title') or job['title']))
        else:
            plan=validate_plan(json.dumps(dict(draft,shared_setup=job.get('shared_setup','')),ensure_ascii=False),job['request'],len(job['images_comfy']))
        if any(s.get('prompt_id') or s.get('prompt') for s in job['segments']):
            raise ValueError('已有生成稿，請建立新作品而非覆寫劇本。')
        cfg=app.backend.project_config(job['request'])
        if render:
            queue=app.backend.comfy(cfg,'/queue')
            if queue.get('queue_running') or queue.get('queue_pending'):raise ValueError('ComfyUI 尚有工作，請稍後開拍。')
            app.preflight(cfg,app.build_workflow(job['images_comfy'],None,*job['size'],plan['segments'][0]['model_frames'],'',job['seed'],
                                               **app.graph_options(job['request'],plan['segments'][0]['seconds'],plan['segments'][0])))
        job.setdefault('script_history',[]).append({'revision':revision,'script':job.get('script_draft',review_draft(job)),'note':'確認開拍' if render else '手動儲存','created':time.time()})
        job.update(title=plan['title'],segments=plan['segments'],duration=plan['duration'],shared_setup=plan['shared_setup'],
                   script_revision=uuid.uuid4().hex,script_approved=render,resumed=time.time())
        job['script_draft']=review_draft(job)
        previous=json.loads((app.job_dir(job_id)/'director_plan.json').read_text(encoding='utf-8'))
        atomic_json(app.job_dir(job_id)/'director_plan.json',dict(plan,input_sha256=previous['input_sha256'],user_reviewed=True))
        if render:
            originals,_,_=inputs(job,cfg);job['status']='running';app.CANCEL.discard(job_id)
        app.write_state(job)
        if render:
            thread=threading.Thread(target=worker,args=(job,cfg,originals,None,None),daemon=True)
            try:thread.start();handed_off=True
            except Exception:
                job.update(status='script_ready',script_approved=False);app.write_state(job);raise
        return job
    finally:
        if not handed_off:app.GPU_LOCK.release()



def revise_script(job_id,draft,revision,instruction):
    """Revise the submitted current draft; never render or silently replace a newer draft."""
    if not isinstance(instruction,str) or not 1<=len(instruction.strip())<=3000:
        raise ValueError('請填寫劇本修改意見，最多 3000 字。')
    if not app.GPU_LOCK.acquire(blocking=False):raise ValueError('導演正在工作，請稍後再修稿。')
    try:
        job=app.read_state(job_id)
        if job['status']!='script_ready' or job['request'].get('production')!='film':
            raise ValueError('只有尚未開拍的劇本可以請導演細修。')
        if revision!=job.get('script_revision'):raise ValueError('劇本已有更新，請重新開啟作品。')
        req=job['request'];count=len(job['images_comfy'])
        if req.get('manual_h3'):
            raise ValueError('原生 H3 手動模式不使用 9B 細修，請在劇本欄直接修改六段式全咒再儲存。')
        current=validate_plan(json.dumps(dict(draft,shared_setup=job.get('shared_setup','')),ensure_ascii=False),req,count)
        instruction=map_story(req,instruction,count)
        cfg=app.emergency_config(app.backend.project_config(job['request']), job_id)
        originals,_,_=inputs(job,cfg)
        source={'original_story':map_story(req,req['prompt'],count),
                'fixed_reference_settings':current['shared_setup'],
                'current_script':{'title':current['title'],'segments':[
                    {'seconds':s['seconds'],'mode':s['director_mode'],'brief':s['director_plan']['event']} for s in current['segments']]},
                'revision_request':instruction,'max_seconds':req['max_seconds'],
                'max_clip_seconds':req['segment_seconds'],'sound':req['sound_mode'],
                'style':req['visual_style'],'intensity':req['intensity'],
                'reference_count':count,'genres':[GENRES[g] for g in req.get('genres',[])]}
        system=PLANNER+"\nREVISION TASK: Edit the CURRENT SCRIPT according to revision_request. Preserve the title and all unaffected scenes, dialogue, actor identities, causal order and outcome unless the revision explicitly asks to change them. Do not restart from the original story or apply unrelated creative expansion. Return the complete revised JSON using the same schema."
        parts=[('text',json.dumps(source,ensure_ascii=False))]+_pictures(originals)
        for attempt in range(req['rewrite_retries']+1):
            raw=app.backend.rewrite_local(cfg,system,parts,uuid.uuid4().hex[:8])
            (app.job_dir(job_id)/f'script_revision_{revision}_{attempt}.txt').write_text(raw,encoding='utf-8')
            try:
                plan=validate_plan(raw,req,count);break
            except (ValueError,TypeError,KeyError) as error:
                if attempt==req['rewrite_retries']:raise
                parts=[*parts,('text','Return corrected complete JSON. '+str(error))]
        history=job.setdefault('script_history',[])
        history.append({'revision':revision,'script':draft,'note':instruction,'created':time.time()})
        job.update(title=plan['title'],segments=plan['segments'],duration=plan['duration'],shared_setup=plan['shared_setup'],script_revision=uuid.uuid4().hex)
        job['script_draft']=review_draft(job)
        path=app.job_dir(job_id)/'director_plan.json';previous=json.loads(path.read_text(encoding='utf-8'))
        atomic_json(path,dict(plan,input_sha256=previous['input_sha256'],user_reviewed=True))
        app.write_state(job);return job
    finally:
        app.CANCEL.discard(job_id)
        app.GPU_LOCK.release()

FILM_ERROR_LOG_DIR = Path(r'F:\LOG')


def _write_error_log(job, error):
    if not app.backend.use_film_bonsai():
        return
    try:
        FILM_ERROR_LOG_DIR.mkdir(parents=True, exist_ok=True)
        path = FILM_ERROR_LOG_DIR / f'film_error_{job["id"]}_{time.time_ns()}.log'
        path.write_text(
            f'job={job["id"]} stage={job.get("error_stage")} segment={job.get("current")}\n'
            f'work={app.job_dir(job["id"])}\nerror={type(error).__name__}: {error}\n\n'
            + ''.join(traceback.format_exception(error)),
            encoding='utf-8',
        )
    except OSError:
        logging.getLogger(__name__).warning('無法寫入短片錯誤日誌', exc_info=True)


def resume_prompt_test(job_id, storyboard_version):
    """Resume only a draft-only session, in its original checkpoint directory."""
    if not app.GPU_LOCK.acquire(blocking=False):
        raise ValueError('蕉彌正在忙別的工作，已備好的提示詞還在。')
    try:
        job = app.read_state(job_id)
        req = job['request']
        if (not job.get('prompt_test') or not req.get('teppan_h3_27b') or
                req.get('storyboard_version') != storyboard_version):
            raise ValueError('備稿版號不符，不會改動原有提示詞。')
        if job['status'] not in ('error', 'cancelled', 'interrupted', 'planning_story',
                                 'preparing_h3', 'running', 'simulating_render'):
            raise ValueError('這版沒有可繼續的備稿。')
        work = app.job_dir(job_id)
        originals = [app.backend.safe_child(work, ref) for ref in job['sources']['images']]
        if len(originals) != len(job['images_comfy']) or not all(ref.is_file() for ref in originals):
            raise ValueError('原備稿的角色圖已遺失，不能用其他圖替換續寫。')
        cfg = app.backend.project_config(req)
        job.update(status='preparing_h3', resume_prompt_checkpoint=True, resumed=time.time())
        job.pop('error', None)
        job.pop('error_stage', None)
        app.CANCEL.discard(job_id)
        app.write_state(job)
        # This entry must never call inputs(), upload refs, or queue Comfy work.
        threading.Thread(target=worker, args=(job, cfg, originals), daemon=True).start()
        return job
    except Exception:
        app.GPU_LOCK.release()
        raise


def simulate_production(job, cfg, originals):
    from film_v2 import teppan_h3
    from banana_mv.film_continuity import previous_clip_index, opens_with_cut
    if not job.get('prompt_test') or not job.get('segments'):
        raise ValueError('試寫沒有完整分鏡。')
    teppan_h3.prepare_all(job, cfg, originals, write_prompt)
    work = app.job_dir(job['id'])
    job['status'] = 'simulating_render'
    app.write_state(job)
    for seg in job['segments']:
        if job['id'] in app.CANCEL:
            raise InterruptedError('製片模擬已停止。')
        index = seg['index']
        prompt = (work / f'{index:02d}_prompt_v1.txt').read_text(encoding='utf-8')
        previous = previous_clip_index(seg)
        seg['prompt'] = prompt
        seg['simulated_render'] = {
            'status': 'simulated', 'h3_submitted': False,
            'previous_act': None if previous is None or opens_with_cut(job, seg) else previous + 1,
        }
        app.write_state(job)
    job['status'] = 'simulation_ready'
    app.write_state(job)


def worker(job,cfg,originals,song=None,drive=None):
    work=app.job_dir(job['id']);tail=None
    from banana_mv import face_refine
    from banana_mv.comfy import check_cancelled, track_prompt
    from banana_mv.film_continuity import (
        add_motion_guide, fit_chain5_delivery, motion_prefix, opening_render_frames, opens_with_cut, upload_motion_tail,
    )
    try:
        if job.get('prompt_test'):
            simulate_production(job, cfg, originals)
            return  # No cast renders, H3 submissions or assembly for this job.
        cfg = app.emergency_config(cfg, job['id'])
        kitchen = job.get('kitchen')
        if kitchen:
            from banana_mv import film_kitchen
            film_kitchen.prepare(job, cfg, originals)
            check_cancelled(cfg)
            app.write_state(job)
            if job['request'].get('teppan_h3_27b') and not kitchen.get('serving'):
                if not job['segments'] or not film_kitchen.latest(job)['clips']:
                    raise ValueError('27B 開炒沒有有效的已確認 ACT，拒絕改由 9B 規劃。')
                from film_v2 import teppan_h3
                teppan_h3.prepare_all(job,cfg,originals,write_prompt)
                check_cancelled(cfg)
                app.write_state(job)
            if not kitchen.get('serving'):
                from banana_mv import cast_refs
                from banana_mv.core import command
                try:
                    cast_refs.fitting(app, cfg, job, originals, command)
                except InterruptedError:
                    raise
                except Exception as error:
                    # 定裝照失敗不擋出菜：記下原因，照常用文字描述開炒。
                    logging.getLogger(__name__).warning('定裝照失敗：%s', error)
                    job['cast_fitting_error'] = f'{type(error).__name__}: {error}'
                    job.pop('cast_fitting_progress', None)
                check_cancelled(cfg)
                app.write_state(job)
            attempt = film_kitchen.latest(job)
            serving = kitchen.get('serving')
            active_segments = [] if serving else [job['segments'][i] for i in attempt['clips']]
        else:
            active_segments = job['segments']
        if not kitchen and not job['segments']:
            job['status']='planning_story';app.write_state(job)
            plan=plan_film(cfg,job,originals)
            check_cancelled(cfg)
            job.update(segments=plan['segments'],duration=plan['duration'],shared_setup=plan['shared_setup'])
            active_segments = job['segments']
            if not job['request'].get('project_name'):job['title']=plan['title']
            app.write_state(job)
        if job['request'].get('script_review') and not job.get('script_approved'):
            job.update(status='script_ready',script_revision=uuid.uuid4().hex)
            job['script_draft']=review_draft(job);app.write_state(job);return
        guide_source = None
        for seg in active_segments:
            cut = opens_with_cut(job, seg)
            if 'kitchen_previous' in seg:
                previous = seg['kitchen_previous']
                guide_source = None
                if previous is not None and not cut:
                    earlier = job['segments'][previous]
                    part = app.adopted_part(job, earlier)
                    if not app.valid_part(part, earlier, job['size']):
                        raise ValueError('上一道採用的毛片遺失。')
                    guide_source = part
            if job['id'] in app.CANCEL:job['status']='cancelled';app.write_state(job);return
            i=seg['index'];part=app.adopted_part(job,seg);job['current']=i+1
            if seg.get('takes') and not part.is_file():raise ValueError('採用版片段遺失，請恢復該版本或另選版本。')
            if seg.get('status')=='done' and app.valid_part(part,seg,job['size']):
                require_audio(part)
                guide_source = face_refine.chained_part(app, cfg, job, seg, part, originals, reuse=True)
                continue
            if cut and seg.get('opening_transition') != 'cut':
                seg.update(opening_transition='cut', refresh_prompt=True)
                for field in ('opening_sha256', 'motion_context', 'prompt_id'):
                    seg.pop(field, None)
            tail=None;context_names=[];prefix=motion_prefix(job,seg)
            if fit_chain5_delivery(job, seg, prefix):
                if job['request'].get('teppan_h3_27b'):
                    raise ValueError('27B 備稿後段長再次改動，禁止使用舊稿或回退 9B。')
                # 長度變了：舊稿（照 10 秒寫的）要重寫，佇列中的舊算圖也不能沿用.
                seg['refresh_prompt']=True;seg.pop('prompt_id',None);app.write_state(job)
            if prefix:
                source=guide_source
                context_names,receipt=upload_motion_tail(cfg,source,work/'motion_context',f'banana_motion_{job["id"]}_{i:02d}')
                previous=seg.get('motion_context')
                if previous and previous['source_sha256']!=receipt['source_sha256'] and seg.get('prompt_id'):
                    raise ValueError('前段版本已改變，不能沿用舊動作上下文佇列；請建立補拍候選。')
                seg['motion_context']=receipt
            if not cut and guide_source is not None and job['request']['mode']=='chain':
                tail=work/f'{i:02d}_opening.png'
                app.last_frame(guide_source,tail)
                opening_sha256=hashlib.sha256(tail.read_bytes()).hexdigest()
                if seg.get('opening_sha256')!=opening_sha256:
                    seg.pop('prompt_id',None)
                seg['opening_sha256']=opening_sha256
            from banana_mv.takes import existing_file
            prompt_file=existing_file(job,i,seg.get('selected_take','original'),'prompt.txt')
            if prompt_file.exists() and not seg.get('refresh_prompt'):prompt=prompt_file.read_text(encoding='utf-8')
            else:
                prompt_file=work/f'{i:02d}_prompt_v1.txt'
                job['status']='running';seg['status']='rewriting';app.write_state(job)
                if job['request'].get('manual_h3') or seg.get('manual_h3_prompt'):
                    prompt=seg['manual_h3_prompt']
                    if seg.get('continuity_context'):
                        prompt=('Already established before this clip; continue from its result without replaying it: '
                                + seg['continuity_context'] + '\n\n' + prompt)
                    if tail:
                        prompt=re.sub(r'<Picture (\d+)>',
                                      lambda m:f'<Picture {int(m[1])+1}>',prompt)
                    validate_manual_sound(normalize_prompt(prompt,len(originals)+int(bool(tail))),
                                         seg['seconds'],job['request']['sound_mode'])
                else:
                    if job['request'].get('teppan_h3_27b'):
                        raise ValueError('27B 已驗收稿件遺失或失效，禁止自動呼叫 9B。')
                    prompt=write_prompt(cfg,job,seg,originals,tail)
                prompt_file.write_text(prompt,encoding='utf-8')
                seg.pop('prompt_id',None);seg.pop('refresh_prompt',None);seg.pop('force_thinking',None)
            from banana_mv.film_manual import protect_chain5_opening, protect_render_tail
            guarded = protect_chain5_opening(prompt) if prefix else prompt
            guarded = protect_render_tail(guarded, seg['frames'], opening_render_frames(job, seg), prefix)
            if True:
                if guarded != prompt:
                    prompt = guarded
                    prompt_file.write_text(prompt, encoding='utf-8')
            seg.update(prompt=prompt,status='generating');job['status']='running';app.write_state(job)
            first=None
            if tail:
                first=app.backend.upload_comfy_image(cfg,f'banana_film_{job["id"]}_tail_{i}.png',tail.read_bytes(),'image/png')
            images, graph_prompt = kitchen_workflow_refs(job, seg, prompt, first, cfg)
            graph=app.build_workflow(images,None,*job['size'],opening_render_frames(job,seg),graph_prompt,
                                     (job['seed']+i)%(2**48),first,**app.graph_options(job['request'],seg['seconds'],seg))
            if context_names:add_motion_guide(graph,context_names,seg['frames'])
            graph['16']['inputs']['filename_prefix']=f'BananaFilm/{job["id"]}/{i:02d}_v1'
            atomic_json(work/f'{i:02d}_workflow_v1.json',graph);app.preflight(cfg,graph)
            entry=app.backend.history_entry(cfg,seg['prompt_id']) if seg.get('prompt_id') else None
            if entry is None and job.get('resuming'):seg.pop('prompt_id',None)
            if entry and entry.get('status',{}).get('status_str')=='error':entry=None;seg.pop('prompt_id',None)
            if not entry or not entry.get('status',{}).get('completed'):
                if not seg.get('prompt_id'):seg['prompt_id']=app.backend.queue_prompt(cfg,graph);app.write_state(job)
                else:track_prompt(cfg,seg['prompt_id'])
                entry=app.wait_generation(cfg,seg['prompt_id'],job)
            # 生成已完成：先存下這段，停爐要求在下一段開始前處理，不浪費已算好的 GPU 時間。
            app.backend.comfy_download(cfg,app.video_info(entry),work/f'{i:02d}_raw_v1.mp4')
            part=work/f'{i:02d}_part_v1.mp4'
            if prefix:trim_native(work/f'{i:02d}_raw_v1.mp4',part,seg['frames'],prefix_frames=prefix)
            else:trim_native(work/f'{i:02d}_raw_v1.mp4',part,seg['frames'])
            if not app.valid_part(part,seg,job['size']):raise ValueError('短片影格或尺寸驗證失敗。')
            seg['status']='done';seg.pop('redo',None)
            guide_source = face_refine.chained_part(app, cfg, job, seg, part, originals)
            if kitchen:
                from banana_mv import cast_refs
                from banana_mv.core import command
                try:
                    cast_refs.grab_from_clip(app, cfg, job, seg, part, prompt, originals, command)
                except Exception as error:
                    logging.getLogger(__name__).warning('從影片抓角色圖失敗：%s', error)
                    job['cast_ref_error'] = f'{type(error).__name__}: {error}'
            app.write_state(job)
            if first:(Path(cfg['comfy_input_dir'])/first).unlink(missing_ok=True)
        if job['id'] in app.CANCEL:job['status']='cancelled';app.write_state(job);return
        if kitchen and not serving:
            serving = film_kitchen.auto_adopt_first(job)
        if kitchen and not serving:
            job['status'] = 'kitchen_ready'
            for key in ('error', 'error_stage', 'resuming'):
                job.pop(key, None)
            app.write_state(job)
            return
        chosen = film_kitchen.adopted(job) if kitchen else list(range(len(job['segments'])))
        job['status']='assembling';app.write_state(job);masters.preserve_current(job,work)
        pending=work/'final_pending.mp4'
        parts = [app.adopted_part(job, job['segments'][i]) for i in chosen]
        app.assemble(parts,None,pending,job['duration'],job['output_size'])
        check_cancelled(cfg)
        choices = {i: job['segments'][i].get('selected_take','original') for i in chosen}
        master=masters.archive(job,work,pending,'original' if not job.get('current_master') else 'resume',choices)
        pending.replace(work/'final.mp4');job['current_master']=master['version']
        try:app.export_finished_video(job,work/'final.mp4')
        except OSError as error:job['export_error']=str(error)
        from banana_mv import nv_upscale
        if (job['request'].get('face_refine') and job['id'] not in app.CANCEL
                and not nv_upscale.face_after_upscale(job['request'])):
            try:
                parts = [app.adopted_part(job, segment) for segment in job['segments']]
                face_refine.render_version(app, cfg, job, parts, originals)
            except Exception as error:
                job['face_refine_error'] = str(error)
        if job['request'].get('upscale_1080p'):
            nv_upscale.render_version(app, cfg, job)
        check_cancelled(cfg)
        job.update(status='done',video=f'/api/mv/file?id={job["id"]}')
        job.pop('error',None);job.pop('error_stage',None);job.pop('resuming',None);app.write_state(job)
    except Exception as error:
        if isinstance(error, InterruptedError) or job['id'] in app.CANCEL:
            current = job.get('current', 0)
            if type(current) is int and 1 <= current <= len(job['segments']):
                segment = job['segments'][current-1]
                if segment.get('status') != 'done':
                    segment['status'] = 'waiting'
                    segment.pop('prompt_id', None)
            job.update(status='cancelled', error=str(error))
        else:
            traceback.print_exc()
            job.update(error_stage=job.get('status'),status='error',error=f'{type(error).__name__}: {error}')
        app.write_state(job)
        if job['status'] == 'error':
            _write_error_log(job, error)
    finally:
        app.CANCEL.discard(job['id']);app.GPU_LOCK.release()
