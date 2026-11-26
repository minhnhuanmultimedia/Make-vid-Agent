"""Giọng đọc: ElevenLabs (nếu có ELEVENLABS_API_KEY) hoặc edge-tts (miễn phí, không cần key).

ELEVENLABS_API_KEY có thể chứa nhiều key cách nhau bằng dấu phẩy: key nào sai hoặc hết hạn mức thì tự
chuyển sang key kế tiếp. Hết key, hoặc ElevenLabs lỗi kéo dài (mạng...), thì DỪNG và báo lỗi (VoiceError),
không tự đổi sang edge-tts để video không bị lẫn hai giọng. Muốn giọng miễn phí thì chọn edge từ đầu.
Hỗ trợ đa ngôn ngữ qua tham số `lang` (vi, en, ja, ko, zh, fr, de, es).
"""
import asyncio
import base64
import json
import os
import re
import threading
import time

import requests

from .errors import VoiceError, explain_eleven, warn

DEFAULT_VOICES = {
    "vi": "vi-VN-HoaiMyNeural",   # nữ; nam: vi-VN-NamMinhNeural
    "en": "en-US-AriaNeural",
    "ja": "ja-JP-NanamiNeural",
    "ko": "ko-KR-SunHiNeural",
    "zh": "zh-CN-XiaoxiaoNeural",
    "fr": "fr-FR-DeniseNeural",
    "de": "de-DE-KatjaNeural",
    "es": "es-ES-ElviraNeural",
}

MALE_VOICES = {
    "vi": "vi-VN-NamMinhNeural",
    "en": "en-US-GuyNeural",
    "ja": "ja-JP-KeitaNeural",
    "ko": "ko-KR-InJoonNeural",
    "zh": "zh-CN-YunxiNeural",
    "fr": "fr-FR-HenriNeural",
    "de": "de-DE-ConradNeural",
    "es": "es-ES-AlvaroNeural",
}


def default_voice(lang: str, gender: str = "female") -> str:
    """Tên giọng edge-tts theo ngôn ngữ và giới tính. Giọng nữ trả về rỗng (= giọng mặc định của ngôn ngữ).
    Giọng ElevenLabs không đổi theo giới tính: chọn bằng ELEVENLABS_VOICE_ID."""
    return MALE_VOICES.get(lang, MALE_VOICES["en"]) if gender == "male" else ""


ELEVEN_DEFAULT_VOICE_ID = "pNInz6obpgDQGcFmaJgB"   # Adam; đổi bằng ELEVENLABS_VOICE_ID
ELEVEN_DEFAULT_MODEL = "eleven_multilingual_v2"
ELEVEN_BASE = "https://api.elevenlabs.io"
ELEVEN_ATTEMPTS = 5   # số lần thử mỗi cảnh với lỗi tạm thời (mạng, 429, 5xx) trước khi dừng video

# Các model nhận tham số language_code (multilingual_v2 tự nhận diện nên không cần)
ELEVEN_LANG_CODE_MODELS = {"eleven_flash_v2_5", "eleven_turbo_v2_5", "eleven_v3",
                           "eleven_v4", "eleven_v4_turbo"}

# Model hiểu thẻ cảm xúc dạng [whispering], [excited]... (model khác sẽ đọc to chữ trong thẻ)
AUDIO_TAG_MODELS = {"eleven_v3", "eleven_v4", "eleven_v4_turbo"}
_TAG_RE = re.compile(r"\[[^\]]{1,60}\]")

# Eleven v4 không có Style/Speed slider nên bỏ voice_settings.speed
ELEVEN_NO_SPEED_MODELS = {"eleven_v4", "eleven_v4_turbo"}

class _ElevenState:
    """Trạng thái dùng chung giữa các cảnh (được đọc song song): đang dùng key thứ mấy, và lỗi dừng nếu có.
    Đổi key thì các cảnh sau dùng luôn key mới; đã hết key hoặc lỗi kéo dài thì các cảnh còn lại dừng ngay."""

    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self.key_index = 0
        self.fatal: VoiceError | None = None


_eleven = _ElevenState()

# Dấu hiệu lỗi do KEY (không phải lỗi tạm thời): đổi sang key khác mới có ích
KEY_ERROR_MARKERS = ("quota_exceeded", "invalid_api_key", "voice_not_found", "payment_required",
                     "insufficient_credits", "missing_permissions")


class ElevenKeyError(RuntimeError):
    """Key hiện tại không dùng được (sai key, hết hạn mức, không có giọng này): nên đổi sang key kế tiếp."""


def timing_path(audio_path: str) -> str:
    """File JSON cạnh file mp3 chứa mốc thời gian từng từ: [{"text", "start", "end"}], tính bằng giây."""
    return f"{audio_path}.words.json"


def load_timings(audio_path: str) -> list[dict] | None:
    """Đọc mốc thời gian từng từ của một file giọng đọc; None nếu không có (khi đó phụ đề dùng thời gian ước lượng)."""
    try:
        data = json.loads(open(timing_path(audio_path), encoding="utf-8").read())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, list) and data else None


def _save_timings(audio_path: str, words: list[dict] | None) -> None:
    if not words:
        return
    try:
        with open(timing_path(audio_path), "w", encoding="utf-8") as f:
            json.dump(words, f, ensure_ascii=False)
    except OSError:
        pass   # không lưu được thì chỉ mất độ chính xác của phụ đề, không ảnh hưởng video


_WORD_BREAK = set("。！？，、；：")   # dấu câu CJK: tiếng Nhật/Trung không có dấu cách giữa các từ


def alignment_to_words(alignment: dict | None) -> list[dict]:
    """Đổi bảng thời gian từng ký tự của ElevenLabs thành từng từ. Bỏ thẻ cảm xúc [excited]... vì phụ đề không hiện chúng."""
    try:
        chars = alignment["characters"]
        starts = alignment["character_start_times_seconds"]
        ends = alignment["character_end_times_seconds"]
        if not (len(chars) == len(starts) == len(ends)):
            return []
    except (TypeError, KeyError):
        return []
    text = "".join(chars)
    dropped = set()
    for m in _TAG_RE.finditer(text):
        dropped.update(range(m.start(), m.end()))

    words, cur, w_start, w_end = [], [], 0.0, 0.0
    def flush():
        nonlocal cur
        if cur:
            words.append({"text": "".join(cur), "start": round(w_start, 3), "end": round(w_end, 3)})
            cur = []
    for i, ch in enumerate(chars):
        if i in dropped:
            continue
        if ch.isspace():
            flush()
            continue
        if not cur:
            w_start = float(starts[i])
        cur.append(ch)
        w_end = float(ends[i])
        if ch in _WORD_BREAK:
            flush()
    flush()
    return words


def eleven_keys() -> list[str]:
    """Danh sách key trong ELEVENLABS_API_KEY, cách nhau bằng dấu phẩy (chấp nhận cả xuống dòng, khoảng trắng)."""
    keys = [k for k in re.split(r"[,;\s]+", os.environ.get("ELEVENLABS_API_KEY", "")) if k]
    return list(dict.fromkeys(keys))   # bỏ key trùng, giữ thứ tự


def _key_error_reason(exc: Exception) -> str:
    low = str(exc).lower()
    if "voice_not_found" in low:
        return "tài khoản này không có giọng đang chọn"
    if "invalid_api_key" in low or ("http 401" in low and "quota" not in low):
        return "key sai"
    return "hết hạn mức"


def strip_tags(text: str) -> str:
    """Bỏ thẻ cảm xúc: dùng cho phụ đề, edge-tts và các model ElevenLabs không hỗ trợ thẻ."""
    return " ".join(_TAG_RE.sub(" ", text or "").split())


def resolve_provider(provider: str = "auto") -> str:
    if provider == "auto":
        return "elevenlabs" if eleven_keys() else "edge"
    return provider


def _edge_voice(voice: str, lang: str) -> str:
    # Tên giọng edge-tts luôn có đuôi "Neural"; ID giọng ElevenLabs thì không
    if voice and "Neural" in voice:
        return voice
    return DEFAULT_VOICES.get(lang, DEFAULT_VOICES["en"])


def _eleven_voice(voice: str, lang: str = "vi") -> str:
    if voice and "Neural" not in voice:
        return voice
    # Ưu tiên giọng riêng theo ngôn ngữ: ELEVENLABS_VOICE_ID_JA, ELEVENLABS_VOICE_ID_FR...
    return (os.environ.get(f"ELEVENLABS_VOICE_ID_{lang.upper()}")
            or os.environ.get("ELEVENLABS_VOICE_ID")
            or ELEVEN_DEFAULT_VOICE_ID)


def _rate_to_speed(rate: str) -> float | None:
    """'+10%' -> 1.1, '-20%' -> 0.8 (ElevenLabs chỉ nhận khoảng 0.7-1.2)."""
    m = re.fullmatch(r"\s*([+-]?\d+)%\s*", rate or "")
    if not m or int(m.group(1)) == 0:
        return None
    return round(min(1.2, max(0.7, 1 + int(m.group(1)) / 100)), 2)


def _elevenlabs(text: str, out_path: str, voice: str, rate: str, lang: str = "vi", key: str = "") -> str:
    key = key or eleven_keys()[0]
    base = (os.environ.get("ELEVENLABS_API_BASE") or ELEVEN_BASE).rstrip("/")
    url = f"{base}/v1/text-to-speech/{_eleven_voice(voice, lang)}"
    headers = {"xi-api-key": key, "Content-Type": "application/json", "Accept": "audio/mpeg"}
    model = os.environ.get("ELEVENLABS_MODEL") or ELEVEN_DEFAULT_MODEL
    if model not in AUDIO_TAG_MODELS:
        text = strip_tags(text)
    body = {"text": text, "model_id": model}
    if model in ELEVEN_LANG_CODE_MODELS:
        body["language_code"] = lang
    speed = None if model in ELEVEN_NO_SPEED_MODELS else _rate_to_speed(rate)
    if speed:
        body["voice_settings"] = {"speed": speed}

    timed = True   # lấy luôn mốc thời gian từng ký tự; endpoint này lỗi thì quay về endpoint thường
    last = None
    for attempt in range(1, ELEVEN_ATTEMPTS + 1):
        try:
            r = requests.post(url + ("/with-timestamps" if timed else ""),
                              params={"output_format": "mp3_44100_128"}, headers=headers,
                              json=body, timeout=120)
        except requests.RequestException as exc:   # mạng chập chờn: chờ rồi thử lại như lỗi quá tải
            last = f"Lỗi mạng: {type(exc).__name__}: {str(exc)[:200]}"
            time.sleep(min(2 * attempt, 8))
            continue
        if r.status_code == 200 and timed:
            try:
                data = r.json()
                audio = base64.b64decode(data["audio_base64"])
                words = alignment_to_words(data.get("alignment"))
            except Exception as exc:   # phản hồi không đúng dạng: bỏ mốc thời gian, dùng endpoint thường
                last = f"with-timestamps trả về dữ liệu lạ: {type(exc).__name__}"
                timed = False
                continue
            if audio:
                with open(out_path, "wb") as f:
                    f.write(audio)
                _save_timings(out_path, words)
                return out_path
            timed = False
            continue
        if r.status_code == 200 and r.content:
            with open(out_path, "wb") as f:
                f.write(r.content)
            return out_path
        last = f"HTTP {r.status_code}: {r.text[:300]}"
        if r.status_code in (401, 402, 403) or any(m in r.text.lower() for m in KEY_ERROR_MARKERS):
            raise ElevenKeyError(last)           # lỗi do key: không thử lại bằng cùng key này
        if timed and r.status_code in (404, 405):
            timed = False                        # không có endpoint with-timestamps: dùng endpoint thường
            continue
        if r.status_code == 422:
            # Thử lại bỏ dần các tham số tùy chọn (tốc độ, language_code)
            if "voice_settings" in body:
                body.pop("voice_settings")
                continue
            if "language_code" in body:
                body.pop("language_code")
                continue
        if r.status_code in (429, 500, 502, 503, 504):
            time.sleep(min(2 * attempt, 8))     # quá tải tạm thời: chờ rồi thử lại
            continue
        break
    raise RuntimeError(last)


async def _edge(text: str, voice: str, rate: str, out_path: str) -> list[dict]:
    """Đọc bằng edge-tts, ghi mp3 và trả về mốc thời gian từng từ (giây). Bản edge-tts không có tham số
    boundary thì đọc như cũ và trả về danh sách rỗng."""
    import edge_tts

    try:
        comm = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    except TypeError:
        comm = edge_tts.Communicate(text, voice, rate=rate)
    words = []
    with open(out_path, "wb") as f:
        async for msg in comm.stream():
            if msg["type"] == "audio":
                f.write(msg["data"])
            elif msg["type"] in ("WordBoundary", "SentenceBoundary"):
                start = msg["offset"] / 1e7   # đơn vị gốc là 100 nanogiây
                words.append({"text": msg["text"], "start": round(start, 3),
                              "end": round(start + msg["duration"] / 1e7, 3)})
    return words


def _out_of_keys_error(exc: Exception, n_keys: int) -> VoiceError:
    title, advice = explain_eleven(exc)
    if n_keys > 1:
        advice = (f"Đã thử cả {n_keys} key đều không dùng được (key cuối: {_key_error_reason(exc)}). "
                  + advice)
    return VoiceError(title, advice, f"Chi tiết kỹ thuật: {str(exc)[:200]}")


def _synthesize_elevenlabs(text: str, out_path: str, voice: str, rate: str, lang: str) -> str:
    """Đọc bằng ElevenLabs. Key hỏng thì đổi key kế tiếp rồi đọc lại đúng cảnh này;
    hết key hoặc lỗi kéo dài thì dừng hẳn bằng VoiceError (không đổi sang giọng khác)."""
    keys = eleven_keys()
    if not keys:
        raise VoiceError("Chưa có key ElevenLabs",
                         "Thêm secret ELEVENLABS_API_KEY hoặc chọn 'edge' ở ô giọng đọc.")
    while True:
        with _eleven.lock:
            if _eleven.fatal:
                raise _eleven.fatal   # cảnh khác đã hết key: dừng ngay, khỏi gọi API thêm
            used = _eleven.key_index
        try:
            return _elevenlabs(text, out_path, voice, rate, lang, keys[used])
        except ElevenKeyError as exc:
            with _eleven.lock:
                # Nhiều cảnh cùng lỗi một key thì chỉ đổi key một lần
                switched = _eleven.key_index == used
                if switched:
                    _eleven.key_index += 1
                if _eleven.key_index >= len(keys):
                    if not _eleven.fatal:
                        _eleven.fatal = _out_of_keys_error(exc, len(keys))
                        print(f"[tts] Hết key ElevenLabs, dừng video: {exc}", flush=True)
                    raise _eleven.fatal
            if switched:
                n, reason = used + 1, _key_error_reason(exc)
                print(f"[tts] Key ElevenLabs số {n}/{len(keys)} không dùng được ({reason}), "
                      f"chuyển sang key số {n + 1}", flush=True)
                warn("Đã đổi key ElevenLabs",
                     f"Key số {n}/{len(keys)} không dùng được ({reason}) nên đã chuyển sang key số {n + 1}.")
        except Exception as exc:
            with _eleven.lock:
                if not _eleven.fatal:
                    _eleven.fatal = VoiceError(*explain_eleven(exc), f"Chi tiết kỹ thuật: {str(exc)[:200]}")
                    print(f"[tts] ElevenLabs lỗi kéo dài, dừng video: {exc}", flush=True)
                raise _eleven.fatal


def _synthesize_edge(text: str, out_path: str, voice: str, rate: str, lang: str) -> str:
    edge_voice = _edge_voice(voice, lang)
    clean = strip_tags(text)
    last = None
    for attempt in range(1, 4):
        try:
            # edge-tts không có timeout tổng, nên tự giới hạn 90 giây mỗi lần
            words = asyncio.run(asyncio.wait_for(_edge(clean, edge_voice, rate, out_path), timeout=90))
            _save_timings(out_path, words)
            return out_path
        except Exception as exc:   # kể cả asyncio.TimeoutError
            last = exc
            print(f"[tts] edge-tts lần {attempt} lỗi: {type(exc).__name__}: {exc}")
            time.sleep(2 * attempt)
    raise RuntimeError(f"edge-tts thất bại sau 3 lần: {last}")


def synthesize(text: str, out_path: str, voice: str = "", rate: str = "+0%",
               lang: str = "vi", provider: str = "auto") -> str:
    """Đọc một đoạn thành file mp3. provider: auto (ElevenLabs nếu có key, không thì edge), elevenlabs, edge."""
    if resolve_provider(provider) == "elevenlabs":
        return _synthesize_elevenlabs(text, out_path, voice, rate, lang)
    return _synthesize_edge(text, out_path, voice, rate, lang)
