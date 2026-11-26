from src.subtitles import _srt_time, allocate, allocate_timed, split_chunks, write_srt


def test_split_chunks_keeps_sentences_and_limits_length():
    text = "Xin chào các bạn. Hôm nay mình kể một câu chuyện rất dài về một chú mèo đi lạc trong thành phố lớn."
    chunks = split_chunks(text, 40)
    assert len(chunks) >= 3
    assert all(len(c) <= 40 for c in chunks)
    assert " ".join(chunks).replace("  ", " ") == text


def test_split_chunks_does_not_cut_decimals():
    chunks = split_chunks("Giá là 3.5 triệu đồng.", 68)
    assert chunks == ["Giá là 3.5 triệu đồng."]


def test_split_chunks_empty():
    assert split_chunks("", 40) == []
    assert split_chunks("   ", 40) == []


def test_split_chunks_cjk_uses_smaller_chunks():
    text = "今日はとても良い天気です。散歩に行きましょう。公園で花を見ましょう。"
    chunks = split_chunks(text, 40)
    assert len(chunks) >= 2
    assert "".join(chunks) == text


def test_allocate_is_contiguous_and_ends_at_total():
    chunks = ["một hai ba bốn", "năm sáu."]
    times = allocate(chunks, speech=4.0, total=4.5)
    assert times[0][0] == 0.0
    assert times[0][1] == times[1][0]
    assert times[-1][1] == 4.5


def test_allocate_empty():
    assert allocate([], 3.0, 3.5) == []


WORDS = [
    {"text": "Xin", "start": 0.2, "end": 0.5}, {"text": "chào", "start": 0.5, "end": 0.9},
    {"text": "các", "start": 0.9, "end": 1.1}, {"text": "bạn", "start": 1.1, "end": 1.5},
    {"text": "hôm", "start": 1.9, "end": 2.2}, {"text": "nay", "start": 2.2, "end": 2.5},
]


def test_allocate_timed_uses_real_word_times():
    times = allocate_timed(["Xin chào các bạn,", "hôm nay."], WORDS, total=3.0)
    assert times == [(0.0, 1.9), (1.9, 3.0)]


def test_allocate_timed_ignores_punctuation_and_case_differences():
    words = [{"text": "XIN", "start": 0.0, "end": 0.4}, {"text": "chào!", "start": 0.4, "end": 0.8}]
    assert allocate_timed(["Xin", "chào."], words, 1.0) == [(0.0, 0.4), (0.4, 1.0)]


def test_allocate_timed_returns_none_when_text_does_not_match():
    assert allocate_timed(["Xin chào các bạn,", "hôm nay mình kể."], WORDS, 3.0) is None


def test_allocate_timed_returns_none_without_timings():
    assert allocate_timed(["abc"], None, 1.0) is None
    assert allocate_timed(["abc"], [], 1.0) is None
    assert allocate_timed([], WORDS, 1.0) is None


def test_allocate_timed_never_goes_backwards():
    words = [{"text": "a", "start": 2.0, "end": 2.5}, {"text": "b", "start": 1.0, "end": 1.5}]
    times = allocate_timed(["a", "b"], words, 3.0)
    assert times[1][0] >= times[0][0]


def test_srt_time_and_file(tmp_path):
    assert _srt_time(3661.5) == "01:01:01,500"
    assert _srt_time(-1) == "00:00:00,000"
    out = tmp_path / "a.srt"
    write_srt([("Xin chào", 0.0, 1.2), ("Tạm biệt", 1.2, 2.0)], str(out))
    text = out.read_text(encoding="utf-8")
    assert "1\n00:00:00,000 --> 00:00:01,200\nXin chào" in text
    assert "2\n00:00:01,200 --> 00:00:02,000\nTạm biệt" in text
