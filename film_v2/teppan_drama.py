"""Compact, staged reading of the Teppan directing card (new storyboards only)."""

VERSION = 1
ANCHOR_MAX = 260

OUTLINE = (
    '【文戲導演卡】讓每段是上一段的因果：開場亮目標或破綻，'
    '中間由可見事件改變局勢，末段用動作或反應收梗。起承轉合不必各占一段。'
    '荒謬設定照世界規則演，不改成夢境或旁白。另回 stage_anchor 字串，'
    '用地標定主角在場景哪一側、固定相對位置與對話軸；最多260字，無則空。'
)
ACT = (
    '【站位與演法】開鏡以地標交代人物在哪、朝哪、在看誰、哪隻手拿道具。'
    '只記必要走位及觸發，避免跨軸讓左右跳換，段尾交代人停哪及動作做到哪。'
    '指定事件要寫進 action，不能只出現在大綱。既定角色聲線固定；'
    '每句另寫當下的停頓、語速、尾音或視線，挑最必要的1–2項。'
    '台詞逐字保留、配固定ID，語氣不得朗讀；沉默者只演可見反應。'
)
NATIVE = (
    "Keep the commissioned staging, camera side and eyelines, then show the actual visible "
    "contact or reaction. Do not replay the preceding beat. Preserve each speaker's established "
    "voice identity while conveying only the local commissioned delivery (pause, pace, "
    "intensity or gaze). Speak only the locked words; never speak performance notes. "
    "A silent listener reacts without speaking."
)

def anchor(raw):
    return ' '.join(raw.split())[:ANCHOR_MAX] if isinstance(raw, str) else ''


def enabled(plan):
    return type(plan.get('drama_card')) is int and plan['drama_card'] == VERSION
