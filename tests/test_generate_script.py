import pytest

from src import generate_script as gs


def test_extract_json_plain_and_fenced():
    assert gs._extract_json('{"a": 1}') == {"a": 1}
    assert gs._extract_json('```json\n{"a": 2}\n```') == {"a": 2}


def test_validate_fills_missing_fields_and_strips_tags_from_screen_text():
    script = gs._validate({"scenes": [{"narration": "[excited] Xin chào", "on_screen_text": "[excited] Chào"}]})
    scene = script["scenes"][0]
    assert script["title"] == "Video"
    assert scene["heading"] == "Cảnh 1"
    assert scene["on_screen_text"] == "Chào"
    assert scene["image_query"] == "abstract background"
    assert scene["media"] == ""
    assert scene["narration"].startswith("[excited]")   # thẻ chỉ được ở lời đọc


@pytest.mark.parametrize("bad", [None, {}, {"scenes": []}, {"scenes": [{"heading": "x"}]}])
def test_validate_rejects_bad_scripts(bad):
    with pytest.raises(ValueError):
        gs._validate(bad)


def test_validate_scene_range():
    scenes = {"scenes": [{"narration": "a"}] * 2}
    with pytest.raises(ValueError):
        gs._validate(scenes, (3, 12))
    assert gs._validate({"scenes": [{"narration": "a"}] * 3}, (3, 12))


class _FakeModels:
    def __init__(self, errors):
        self.calls = 0
        self.errors = errors

    def generate_content(self, **kwargs):
        self.calls += 1
        raise RuntimeError(self.errors)


class _FakeClient:
    def __init__(self, errors):
        self.models = _FakeModels(errors)


def test_invalid_key_stops_after_first_call(monkeypatch):
    client = _FakeClient("400 INVALID_ARGUMENT. API key not valid. Please pass a valid API key.")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(gs.genai, "Client", lambda **kw: client)
    monkeypatch.setattr(gs.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError, match="Key Gemini sai"):
        gs.generate_script("chủ đề")
    assert client.models.calls == 1


def test_transient_errors_retry_until_attempts_run_out(monkeypatch):
    client = _FakeClient("503 UNAVAILABLE")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(gs.genai, "Client", lambda **kw: client)
    monkeypatch.setattr(gs.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError, match="Không tạo được kịch bản"):
        gs.generate_script("chủ đề")
    assert client.models.calls == gs.MAX_ATTEMPTS


def test_missing_api_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        gs.generate_script("chủ đề")
