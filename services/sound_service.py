"""交易音效：收到金币 / 扣除金币时播放提示音。

实现方式：用标准库（wave）即时合成两段很短的 WAV 提示音放在内存里，
交给 flet_audio 的 Audio 服务播放，不需要任何外部音频文件。
安卓 APK 打包时随 flet-audio 扩展一起生效；音频不可用时静默降级，
绝不影响记账主流程。
"""
import io
import math
import struct
import wave

import config

_page = None
_audio_in = None
_audio_out = None
_keep_alive = []          # 播放中的动态播放器强引用，防止被回收而中断
_KEEP_ALIVE_MAX = 8


def _tone_wav(notes, sample_rate: int = 22050) -> bytes:
    """按 (频率Hz, 时长秒) 序列合成一段带衰减包络的单声道 WAV 字节。"""
    frames = bytearray()
    for freq, dur in notes:
        n = max(1, int(sample_rate * dur))
        for i in range(n):
            t = i / sample_rate
            env = math.exp(-4.5 * i / n)                      # 快速起音 + 指数衰减
            value = 0.6 * math.sin(2 * math.pi * freq * t)    # 基音
            value += 0.25 * math.sin(4 * math.pi * freq * t)  # 加一点泛音，更清脆
            value = max(-1.0, min(1.0, value))
            frames += struct.pack("<h", int(value * env * 32767))

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(bytes(frames))
    return buf.getvalue()


# 到账：上行两个音（明亮）；扣款：下行两个音（低沉）
_COIN_IN = _tone_wav([(988, 0.07), (1319, 0.16)])
_COIN_OUT = _tone_wav([(784, 0.08), (494, 0.18)])

# 暴露给语音服务：用于把提示音拼进语音播报里
COIN_IN_WAV = _COIN_IN
COIN_OUT_WAV = _COIN_OUT


def get_page():
    """返回当前绑定的页面（未绑定时为 None）。"""
    return _page


def attach(page):
    """绑定页面并确保音频播放器已创建（幂等，可在每次渲染时调用）。"""
    global _page, _audio_in, _audio_out
    if not config.SOUND_ENABLED:
        return

    if _page is not page:
        _page = page
        _audio_in = _audio_out = None
        try:
            import flet_audio as fta

            _audio_in = fta.Audio(src=_COIN_IN, volume=config.SOUND_VOLUME)
            _audio_out = fta.Audio(src=_COIN_OUT, volume=config.SOUND_VOLUME)
        except Exception:
            _audio_in = _audio_out = None

    # page.clean() 会重建根视图，这里保证播放器始终挂在当前视图的服务列表里。
    try:
        for player in (_audio_in, _audio_out):
            if player is not None and all(p is not player for p in page.services):
                page.services.append(player)
    except Exception:
        pass


def _play(player):
    if player is None or _page is None:
        return
    try:
        _page.run_task(player.play)
    except Exception:
        pass


def play_coin(amount: float):
    """amount > 0 播放到账音效；amount < 0 播放扣款音效；0 不播放。"""
    if not config.SOUND_ENABLED or not amount:
        return
    _play(_audio_in if amount > 0 else _audio_out)


def play_wav(wav: bytes, volume: float = None):
    """播放一段内存中的 WAV（每次新建播放器并保留强引用，避免被回收中断）。"""
    if not config.SOUND_ENABLED or not wav or _page is None:
        return
    try:
        import flet_audio as fta

        player = fta.Audio(src=wav, volume=config.SOUND_VOLUME if volume is None else volume)
    except Exception:
        return
    try:
        if all(p is not player for p in _page.services):
            _page.services.append(player)
    except Exception:
        pass

    _keep_alive.append(player)
    while len(_keep_alive) > _KEEP_ALIVE_MAX:
        old = _keep_alive.pop(0)
        try:
            _page.services.remove(old)
        except Exception:
            pass
    _play(player)
