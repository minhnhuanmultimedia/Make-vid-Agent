import base64
import json

import pytest

from src import tts
from src.errors import VoiceError


def test_strip_tags():
    assert tts.strip_tags("[excited] Xin  chào [laughs softly] các bạn") == "Xin chào các bạn"
    assert tts.strip_tags("") == ""


def test_rate_to_speed():
    assert tts._rate_to_speed("+0%") is None
    assert tts._rate_to_speed("+10%") == 1.1
    assert tts._rate_to_speed("-20%") == 0.8
    assert tts._rate_to_speed("+50%") == 1.2    # ElevenLabs chỉ nhận 0,7 tới 1,2
    assert tts._rate_to_speed("abc") is None


def test_eleven_keys_dedupes_and_splits(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "k1, k2;k1\nk3")
    assert tts.eleven_keys() == ["k1", "k2", "k3"]
    monkeypatch.delenv("ELEVENLABS_API_KEY")
    assert tts.eleven_keys() == []


def test_resolve_provider(monkeypatch):
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    assert tts.resolve_provider("auto") == "edge"
    monkeypatch.setenv("ELEVENLABS_API_KEY", "k")
    assert tts.resolve_provider("auto") == "elevenlabs"
    assert tts.resolve_provider("edge") == "edge"


def test_default_voice():
    assert tts.default_voice("vi", "female") == ""
    assert tts.default_voice("vi", "male") == "vi-VN-NamMinhNeural"
    assert tts.default_voice("xx", "male") == tts.MALE_VOICES["en"]
    assert set(tts.MALE_VOICES) == set(tts.DEFAULT_VOICES)


def test_alignment_to_words_drops_tags_and_splits_on_space():
    text = "[excited] Xin chào bạn"
    chars = list(text)
    starts = [i * 0.1 for i in range(len(chars))]
    ends = [i * 0.1 + 0.1 for i in range(len(chars))]
    words = tts.alignment_to_words({"characters": chars, "character_start_times_seconds": starts,
                                    "character_end_times_seconds": ends})
    assert [w["text"] for w in words] == ["Xin", "chào", "bạn"]
    assert words[0]["start"] == pytest.approx(1.0)      # sau thẻ "[excited] " (10 ký tự)
    assert words[-1]["end"] == pytest.approx(2.2)


def test_alignment_to_words_splits_cjk_punctuation_and_handles_bad_input():
    text = "今日は。晴れ"
    n = len(text)
    words = tts.alignment_to_words({"characters": list(text),
                                    "character_start_times_seconds": [0.1 * i for i in range(n)],
                                    "character_end_times_seconds": [0.1 * i + 0.1 for i in range(n)]})
    assert [w["text"] for w in words] == ["今日は。", "晴れ"]
    assert tts.alignment_to_words(None) == []
    assert tts.alignment_to_words({"characters": ["a"], "character_start_times_seconds": [], 
                                   "character_end_times_seconds": []}) == []


def test_load_timings_roundtrip_and_missing(tmp_path):
    audio = str(tmp_path / "s01.mp3")
    assert tts.load_timings(audio) is None
    tts._save_timings(audio, [{"text": "a", "start": 0.0, "end": 0.5}])
    assert tts.load_timings(audio) == [{"text": "a", "start": 0.0, "end": 0.5}]
    (tmp_path / "s02.mp3.words.json").write_text("không phải json", encoding="utf-8")
    assert tts.load_timings(str(tmp_path / "s02.mp3")) is None
    tts._save_timings(audio, None)   # không ghi đè khi không có mốc


class _Resp:
    def __init__(self, status=200, json_data=None, content=b"", text=""):
        self.status_code = status
        self._json = json_data
        self.content = content
        self.text = text

    def json(self):
        if self._json is None:
            raise ValueError("no json")
        return self._json


def _eleven_ok(audio=b"MP3DATA"):
    chars = list("Xin chào")
    return {"audio_base64": base64.b64encode(audio).decode(),
            "alignment": {"characters": chars,
                          "character_start_times_seconds": [0.1 * i for i in range(len(chars))],
                          "character_end_times_seconds": [0.1 * i + 0.1 for i in range(len(chars))]}}


def test_elevenlabs_uses_timestamps_endpoint_and_saves_words(tmp_path, monkeypatch):
    urls = []

    def fake_post(url, **kw):
        urls.append(url)
        return _Resp(200, _eleven_ok())

    monkeypatch.setattr(tts.requests, "post", fake_post)
    out = str(tmp_path / "a.mp3")
    tts._elevenlabs("Xin chào", out, "", "+0%", "vi", key="k")
    assert urls[0].endswith("/with-timestamps")
    assert open(out, "rb").read() == b"MP3DATA"
    assert [w["text"] for w in tts.load_timings(out)] == ["Xin", "chào"]


def test_elevenlabs_falls_back_to_plain_endpoint(tmp_path, monkeypatch):
    urls = []

    def fake_post(url, **kw):
        urls.append(url)
        if url.endswith("/with-timestamps"):
            return _Resp(404, text="not found")
        return _Resp(200, content=b"PLAIN")

    monkeypatch.setattr(tts.requests, "post", fake_post)
    out = str(tmp_path / "a.mp3")
    tts._elevenlabs("Xin chào", out, "", "+0%", "vi", key="k")
    assert not urls[1].endswith("/with-timestamps")
    assert open(out, "rb").read() == b"PLAIN"
    assert tts.load_timings(out) is None


def test_elevenlabs_bad_timestamp_payload_falls_back(tmp_path, monkeypatch):
    def fake_post(url, **kw):
        if url.endswith("/with-timestamps"):
            return _Resp(200, json_data={"unexpected": True})
        return _Resp(200, content=b"PLAIN")

    monkeypatch.setattr(tts.requests, "post", fake_post)
    out = str(tmp_path / "a.mp3")
    tts._elevenlabs("Xin chào", out, "", "+0%", "vi", key="k")
    assert open(out, "rb").read() == b"PLAIN"


def test_elevenlabs_key_error_is_raised_immediately(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(tts.requests, "post",
                        lambda url, **kw: calls.append(url) or _Resp(401, text='{"detail":"invalid_api_key"}'))
    with pytest.raises(tts.ElevenKeyError):
        tts._elevenlabs("x", str(tmp_path / "a.mp3"), "", "+0%", "vi", key="bad")
    assert len(calls) == 1


def test_key_rotation_then_out_of_keys(tmp_path, monkeypatch):
    tts._eleven.reset()
    monkeypatch.setenv("ELEVENLABS_API_KEY", "k1,k2")
    used = []

    def fake(text, out_path, voice, rate, lang, key):
        used.append(key)
        if key == "k1":
            raise tts.ElevenKeyError("HTTP 401: invalid_api_key")
        open(out_path, "wb").write(b"ok")
        return out_path

    monkeypatch.setattr(tts, "_elevenlabs", fake)
    monkeypatch.setattr(tts, "warn", lambda *a, **k: None)
    out = str(tmp_path / "a.mp3")
    assert tts._synthesize_elevenlabs("x", out, "", "+0%", "vi") == out
    assert used == ["k1", "k2"]
    tts._synthesize_elevenlabs("x", out, "", "+0%", "vi")
    assert used == ["k1", "k2", "k2"]    # đã đổi key thì các lần sau dùng luôn key mới

    # hết key: dừng hẳn bằng VoiceError, các lần gọi sau không gọi API nữa
    tts._eleven.reset()
    monkeypatch.setenv("ELEVENLABS_API_KEY", "only")
    monkeypatch.setattr(tts, "_elevenlabs",
                        lambda *a, **k: (_ for _ in ()).throw(tts.ElevenKeyError("HTTP 402: quota_exceeded")))
    with pytest.raises(VoiceError):
        tts._synthesize_elevenlabs("x", out, "", "+0%", "vi")
    with pytest.raises(VoiceError):
        tts._synthesize_elevenlabs("x", out, "", "+0%", "vi")
    tts._eleven.reset()


def test_edge_saves_boundaries(tmp_path, monkeypatch):
    import edge_tts

    class FakeComm:
        def __init__(self, text, voice, **kw):
            self.kw = kw

        async def stream(self):
            yield {"type": "audio", "data": b"AUDIO"}
            yield {"type": "WordBoundary", "offset": 5_000_000, "duration": 3_000_000, "text": "Xin"}
            yield {"type": "WordBoundary", "offset": 8_000_000, "duration": 4_000_000, "text": "chào"}

    monkeypatch.setattr(edge_tts, "Communicate", FakeComm)
    out = str(tmp_path / "a.mp3")
    tts._synthesize_edge("Xin chào", out, "", "+0%", "vi")
    assert open(out, "rb").read() == b"AUDIO"
    assert tts.load_timings(out) == [{"text": "Xin", "start": 0.5, "end": 0.8},
                                     {"text": "chào", "start": 0.8, "end": 1.2}]


def test_edge_without_boundary_support_still_works(tmp_path, monkeypatch):
    import edge_tts

    class OldComm:
        def __init__(self, text, voice, rate="+0%", **kw):
            if "boundary" in kw:
                raise TypeError("unexpected keyword argument 'boundary'")

        async def stream(self):
            yield {"type": "audio", "data": b"AUDIO"}

    monkeypatch.setattr(edge_tts, "Communicate", OldComm)
    out = str(tmp_path / "a.mp3")
    tts._synthesize_edge("Xin chào", out, "", "+0%", "vi")
    assert open(out, "rb").read() == b"AUDIO"
    assert tts.load_timings(out) is None
