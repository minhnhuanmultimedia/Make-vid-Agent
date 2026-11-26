"""Phụ đề theo lời đọc: chia lời thoại thành các đoạn ngắn, tính thời điểm hiện từng đoạn, xuất .srt.

Thời điểm được ước lượng theo độ dài chữ (có tính thêm nhịp nghỉ ở dấu câu) trải đều trên thời lượng
giọng đọc của cảnh, nên dùng được với cả edge-tts lẫn ElevenLabs.
"""
import math
import re

# Số ký tự tối đa mỗi đoạn phụ đề (hiển thị tối đa 2 dòng), tùy hướng khung hình
MAX_CHARS = {"16:9": 68, "1:1": 44, "9:16": 40}
MIN_CHARS = 14
CJK_SCALE = 0.5      # chữ Hàn/Nhật/Trung rộng gấp ~2 chữ Latin nên mỗi đoạn chứa ít ký tự hơn
CJK_MIN_CHARS = 6

# Ký tự "rộng" (Hangul, Kana, Hán, dấu câu CJK) và nhóm không dùng dấu cách giữa các từ (Nhật, Trung)
_WIDE = re.compile(r"[\u1100-\u11ff\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff00-\uffef]")
_NOSPACE = re.compile(r"[\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff00-\uffef]")


def _ratio(s: str, rx) -> float:
    letters = [c for c in s if not c.isspace()]
    return sum(1 for c in letters if rx.match(c)) / len(letters) if letters else 0.0


def _is_wide(s: str) -> bool:
    return _ratio(s, _WIDE) > 0.3


def _is_nospace(s: str) -> bool:
    return _ratio(s, _NOSPACE) > 0.3


def _join(a: str, b: str) -> str:
    """Nối hai đoạn: tiếng Nhật/Trung không chèn dấu cách, các ngôn ngữ khác thì có."""
    if not a:
        return b
    if _NOSPACE.match(a[-1]) or _NOSPACE.match(b[0]):
        return a + b
    return f"{a} {b}"


def _split_chars(s: str, max_chars: int) -> list[str]:
    """Chia chuỗi không có dấu cách (Nhật, Trung) thành các đoạn đều nhau theo số ký tự."""
    n = math.ceil(len(s) / max_chars)
    size = math.ceil(len(s) / n)
    return [s[i:i + size] for i in range(0, len(s), size)]


def _split_words(s: str, max_chars: int) -> list[str]:
    """Chia câu dài thành các đoạn có độ dài gần bằng nhau, cắt ở ranh giới từ."""
    if len(s) <= max_chars:
        return [s]
    if _is_nospace(s):
        return _split_chars(s, max_chars)
    n = math.ceil(len(s) / max_chars)
    target = len(s) / n
    out, cur = [], []
    for w in s.split():
        if cur and (len(" ".join(cur)) >= target or len(" ".join(cur + [w])) > max_chars):
            out.append(" ".join(cur))
            cur = []
        cur.append(w)
    if cur:
        out.append(" ".join(cur))
    return out


def _split_long(s: str, max_chars: int) -> list[str]:
    """Ưu tiên cắt ở dấu phẩy / chấm phẩy / hai chấm, rồi mới cắt theo từ."""
    if len(s) <= max_chars:
        return [s]
    pieces = [p.strip() for p in re.findall(r"[^,;:，；：、]+[,;:，；：、]?", s) if p.strip()]
    groups, cur = [], ""
    for p in pieces:
        if cur and len(_join(cur, p)) > max_chars:
            groups.append(cur)
            cur = p
        else:
            cur = _join(cur, p).strip()
    if cur:
        groups.append(cur)
    out = []
    for g in groups:
        out.extend(_split_words(g, max_chars))
    return out


def _merge_short(chunks: list[str], max_chars: int, min_chars: int = MIN_CHARS) -> list[str]:
    """Gộp đoạn quá ngắn vào đoạn kề bên để phụ đề không nhấp nháy."""
    out: list[str] = []
    for c in chunks:
        if out and (len(c) < min_chars or len(out[-1]) < min_chars) and len(_join(out[-1], c)) <= max_chars:
            out[-1] = _join(out[-1], c)
        else:
            out.append(c)
    return out


def split_chunks(text: str, max_chars: int) -> list[str]:
    text = " ".join((text or "").split())
    if not text:
        return []
    min_chars = MIN_CHARS
    if _is_wide(text):
        max_chars, min_chars = max(12, int(max_chars * CJK_SCALE)), CJK_MIN_CHARS
    chunks = []
    # Tách câu ở dấu chấm/hỏi/than có khoảng trắng phía sau (không cắt số thập phân như 3.5);
    # dấu câu Nhật/Trung (。！？) không cần khoảng trắng
    for sentence in re.split(r"(?<=[.!?…])\s+|(?<=[。！？])(?![」』）”’])\s*", text):
        sentence = (sentence or "").strip()
        if sentence:
            chunks.extend(_split_long(sentence, max_chars))
    return _merge_short(chunks, max_chars, min_chars)


def _weight(chunk: str) -> float:
    """Độ dài 'thời gian đọc' ước lượng: số ký tự + nhịp nghỉ ở cuối đoạn."""
    w = float(len(chunk))
    if re.search(r"[.!?…。！？]$", chunk):
        w += 8
    elif re.search(r"[,;:，；：、]$", chunk):
        w += 4
    return w


def allocate(chunks: list[str], speech: float, total: float) -> list[tuple[float, float]]:
    """Chia thời lượng lời đọc cho các đoạn. Đoạn nọ hiện liền sau đoạn kia, đoạn cuối giữ tới hết cảnh."""
    if not chunks:
        return []
    weights = [_weight(c) for c in chunks]
    total_w = sum(weights)
    times, t = [], 0.0
    for i, wt in enumerate(weights):
        start = t
        t += speech * wt / total_w
        end = total if i == len(chunks) - 1 else t
        times.append((start, end))
    return times


def _core(text: str) -> str:
    """Chỉ giữ chữ và số (bỏ dấu cách, dấu câu) để so khớp lời đọc với mốc thời gian dù dấu câu khác nhau."""
    return "".join(c for c in text if c.isalnum()).casefold()


def allocate_timed(chunks: list[str], words: list[dict] | None, total: float) -> list[tuple[float, float]] | None:
    """Chia thời gian cho các đoạn phụ đề theo mốc thời gian THẬT của giọng đọc (words: [{text, start, end}] giây).
    Trả về None nếu không có mốc, hoặc chữ trong mốc không khớp với chữ phụ đề (khi đó dùng allocate() ước lượng).
    Đoạn nọ hiện liền sau đoạn kia: đoạn đầu bắt đầu ở 0, mỗi đoạn kết thúc đúng lúc đoạn sau bắt đầu,
    đoạn cuối giữ tới hết cảnh. Trong một từ, thời gian chia đều theo ký tự."""
    if not chunks or not words:
        return None
    # Thời điểm bắt đầu của từng ký tự (chữ/số) trong toàn bộ lời đọc
    char_times: list[float] = []
    spoken = ""
    for w in words:
        core = _core(str(w.get("text", "")))
        if not core:
            continue
        try:
            start, end = float(w["start"]), float(w["end"])
        except (KeyError, TypeError, ValueError):
            return None
        for k in range(len(core)):
            char_times.append(start + (end - start) * k / len(core))
        spoken += core
    if not spoken or spoken != "".join(_core(c) for c in chunks):
        return None

    starts, pos = [], 0
    for c in chunks:
        # Đoạn đầu bắt đầu từ 0; các đoạn sau bắt đầu đúng lúc ký tự đầu tiên của chúng được đọc
        starts.append(0.0 if not starts else char_times[min(pos, len(char_times) - 1)])
        pos += len(_core(c))
    starts = [min(max(t, 0.0), total) for t in starts]
    for i in range(1, len(starts)):   # phòng mốc lệch: thời gian không được đi lùi
        starts[i] = max(starts[i], starts[i - 1])
    return [(starts[i], starts[i + 1] if i + 1 < len(chunks) else total) for i in range(len(chunks))]


def _srt_time(t: float) -> str:
    ms = round(max(t, 0) * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def write_srt(entries: list[tuple[str, float, float]], path: str) -> str:
    """entries: [(chữ, bắt đầu, kết thúc)] theo thời gian của cả video."""
    blocks = [
        f"{i}\n{_srt_time(start)} --> {_srt_time(end)}\n{text}\n"
        for i, (text, start, end) in enumerate(entries, start=1)
    ]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(blocks))
    return path
