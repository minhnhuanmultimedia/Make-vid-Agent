import argparse
from pathlib import Path

import pytest

from src import main


def test_slugify_handles_vietnamese_and_empty():
    assert main.slugify("5 thói quen giúp ngủ ngon") == "5-thoi-quen-giup-ngu-ngon"
    assert main.slugify("Đà Lạt mùa hoa!") == "da-lat-mua-hoa"
    assert main.slugify("???") == "video"
    assert len(main.slugify("a" * 200)) <= 50


def test_scenes_arg():
    assert main.scenes_arg("auto") == "auto"
    assert main.scenes_arg("6") == "6"
    for bad in ("0", "-1", "abc", ""):
        with pytest.raises(argparse.ArgumentTypeError):
            main.scenes_arg(bad)


def test_load_dotenv_keeps_existing_skips_empty_and_strips_quotes(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text(
        '# ghi chú\nA_KEY="quoted value"\nB_KEY=\nC_KEY=plain\nEXISTING=from_file\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EXISTING", "from_env")
    for k in ("A_KEY", "B_KEY", "C_KEY"):
        monkeypatch.delenv(k, raising=False)
    main.load_dotenv_if_present()
    import os
    assert os.environ["A_KEY"] == "quoted value"
    assert "B_KEY" not in os.environ
    assert os.environ["C_KEY"] == "plain"
    assert os.environ["EXISTING"] == "from_env"
    for k in ("A_KEY", "C_KEY"):
        monkeypatch.delenv(k, raising=False)


SCENE = {"narration": "Xin chào các bạn. Hôm nay mình kể chuyện.", "on_screen_text": "Tiêu đề", "heading": "H"}


def test_plan_captions_modes():
    assert main.plan_captions(SCENE, "16:9", "none", 3.0, 3.5) == []
    assert main.plan_captions(SCENE, "16:9", "title", 3.0, 3.5) == [("Tiêu đề", 0.0, 3.5)]
    subs = main.plan_captions(SCENE, "16:9", "sub", 3.0, 3.5)
    assert subs and subs[0][1] == 0.0 and subs[-1][2] == 3.5


def test_plan_captions_hides_emotion_tags():
    scene = dict(SCENE, narration="[excited] Xin chào các bạn!")
    subs = main.plan_captions(scene, "16:9", "sub", 2.0, 2.5)
    assert all("[" not in text for text, _, _ in subs)


def test_plan_captions_prefers_real_timings(tmp_path):
    audio = str(tmp_path / "s01.mp3")
    from src.tts import timing_path
    import json
    words = [{"text": w, "start": i * 0.5, "end": i * 0.5 + 0.5}
             for i, w in enumerate("Xin chào các bạn Hôm nay mình kể chuyện".split())]
    Path(timing_path(audio)).write_text(json.dumps(words), encoding="utf-8")
    subs = main.plan_captions(SCENE, "16:9", "sub", 4.5, 5.0, audio)
    # Câu thứ hai bắt đầu đúng lúc từ "Hôm" được đọc (2,0 giây), không phải mốc ước lượng theo độ dài chữ
    assert subs == [("Xin chào các bạn.", 0.0, 2.0), ("Hôm nay mình kể chuyện.", 2.0, 5.0)]


def test_assign_media_keeps_choice_and_spreads_rest(tmp_path):
    files = [tmp_path / n for n in ("a.jpg", "b.jpg", "sub/c.png")]
    script = {"scenes": [{"media": "B.JPG"}, {"media": ""}, {"media": "khong-co.jpg"}, {"media": ""}]}
    from src.media import assign_media
    assign_media(script, files, tmp_path)
    assert script["scenes"][0]["media"] == "b.jpg"
    # cảnh chưa có media (kể cả tên không tồn tại) nhận file chưa dùng trước, hết thì quay vòng từ đầu
    assert [sc["media"] for sc in script["scenes"][1:]] == ["a.jpg", "sub/c.png", "a.jpg"]


def test_assign_media_without_files_clears_media():
    from src.media import assign_media
    script = {"scenes": [{"media": "x.jpg"}]}
    assign_media(script, [], "unused")
    assert script["scenes"][0]["media"] == ""
