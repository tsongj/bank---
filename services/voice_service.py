"""语音播报：到账 / 扣款 / 审批结果的语音 + 提示音。

安卓 APK 里没有 Windows SAPI，pyttsx3 无法工作（这就是「语音播报失效」的根因）。
因此这里把开发机预生成的中文语音片段（voice_clips，zlib + base64 内嵌）在运行时
解码，按需拼接成整句 WAV，再交给 flet_audio 播放，安卓与桌面表现一致。

任意文本的 speak() 仍走桌面端 pyttsx3（尽力播报），移动端静默降级，
绝不影响记账主流程。
"""
import base64
import io
import queue
import threading
import wave
import zlib

import config
from services import sound_service

# ------------------------------------------------------------------ 离线素材
_clip_cache = None

_DIGITS = ["d0", "d1", "d2", "d3", "d4", "d5", "d6", "d7", "d8", "d9"]
_PLACE_UNITS = ["", "ten", "hundred", "thousand"]   # 个、十、百、千


def _clips() -> dict:
    """懒加载并解码全部离线语音片段。"""
    global _clip_cache
    if _clip_cache is None:
        from services import voice_clips

        _clip_cache = {
            key: zlib.decompress(base64.b64decode(val))
            for key, val in voice_clips.CLIPS.items()
        }
    return _clip_cache


def _group4(n: int) -> list:
    """把 0~9999 转成中文读法对应的语音片段序列。"""
    digits = [int(c) for c in str(n)]
    out = []
    zero_pending = False
    length = len(digits)
    for i, d in enumerate(digits):
        place = length - i - 1
        if d == 0:
            zero_pending = True
            continue
        if zero_pending and out:
            out.append("d0")
        zero_pending = False
        if d == 1 and place == 1 and i == 0:
            out.append("ten")            # 十二 而不是 一十二
        else:
            out.append(_DIGITS[d])
            if place:
                out.append(_PLACE_UNITS[place])
    return out


def _int_clips(n: int) -> list:
    n = int(n)
    if n == 0:
        return ["d0"]
    if n < 10000:
        return _group4(n)
    wan, rest = divmod(n, 10000)
    out = _int_clips(wan) + ["wan"]
    if rest == 0:
        return out
    if rest < 1000:
        out.append("d0")                 # 一万零五十
    return out + _group4(rest)


def _number_clips(value) -> list:
    """把金额转成中文读法片段（含「点」与小数位）。"""
    try:
        text = f"{abs(round(float(value), 2)):g}"
        if "e" in text or "E" in text:   # 特大数字退化为逐位朗读
            return [_DIGITS[int(c)] for c in text if c.isdigit()][:6]
        int_part, _, dec_part = text.partition(".")
        out = _int_clips(int(int_part or 0))
        if dec_part:
            out.append("dot")
            out += [_DIGITS[int(c)] for c in dec_part if c.isdigit()]
        return out
    except Exception:
        return []


def _concat(items) -> bytes:
    """把若干语音片段键名（或 WAV 字节）按顺序拼成一整段 WAV。"""
    clips = _clips()
    frames = bytearray()
    params = None
    for item in items:
        data = item if isinstance(item, (bytes, bytearray)) else clips.get(item)
        if not data:
            continue
        with wave.open(io.BytesIO(bytes(data)), "rb") as w:
            p = w.getparams()
            frames += w.readframes(w.getnframes())
        if params is None:
            params = p
    if params is None or not frames:
        return b""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(params.nchannels)
        w.setsampwidth(params.sampwidth)
        w.setframerate(params.framerate)
        w.writeframes(bytes(frames))
    return buf.getvalue()


def _play(items):
    """把片段拼接成 WAV 并播放（跨平台，安卓 APK 同样生效）。"""
    if not config.VOICE_ENABLED:
        return
    try:
        wav = _concat(items)
    except Exception:
        return
    if wav:
        sound_service.play_wav(wav)


# ------------------------------------------------------------------ 银行播报
_suppress_once = False


def suppress_next_announce():
    """让紧接着的一次 announce() 静默（用审批专用音替代默认的到账播报）。"""
    global _suppress_once
    _suppress_once = True


def clear_suppress():
    """撤销静默标记（审批失败时回滚，避免误吞下一条播报）。"""
    global _suppress_once
    _suppress_once = False


def announce(amount: float, reason: str = ""):
    """按交易金额生成银行式播报：先响提示音，再朗读金额。"""
    global _suppress_once
    if _suppress_once:
        _suppress_once = False
        return
    tone = sound_service.COIN_IN_WAV if amount >= 0 else sound_service.COIN_OUT_WAV
    head = "income" if amount >= 0 else "expense"
    _play([tone, head, *_number_clips(amount), "coin"])


def approve():
    """审批通过：到账提示音 + 「审批通过」。"""
    _play([sound_service.COIN_IN_WAV, "approved"])


def reject():
    """驳回申请：扣款提示音 + 「已驳回」。"""
    _play([sound_service.COIN_OUT_WAV, "rejected"])


# ------------------------------------------------------------------ 桌面端朗读
# 任意文本只有桌面端（Windows SAPI）能读；移动端不可用，自动静默降级。
_queue: "queue.Queue[str]" = queue.Queue()
_started = False
_start_lock = threading.Lock()


def _worker():
    try:
        import pyttsx3

        engine = pyttsx3.init()
        engine.setProperty("rate", config.VOICE_RATE)
    except Exception:
        return  # 引擎不可用（如安卓 APK），直接退出工作线程，后续播报全部丢弃

    while True:
        text = _queue.get()
        if text is None:
            return
        try:
            engine.say(text)
            engine.runAndWait()
        except Exception:
            pass
        finally:
            _queue.task_done()


def _ensure_worker():
    global _started
    if _started:
        return
    with _start_lock:
        if not _started:
            threading.Thread(target=_worker, daemon=True).start()
            _started = True


def speak(text: str):
    """播报任意文本（仅桌面端有效）。"""
    if not config.VOICE_ENABLED or not text:
        return
    try:
        _ensure_worker()
        _queue.put(text)
    except Exception:
        pass
