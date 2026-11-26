"""Ghép ảnh/video + giọng đọc + phụ đề thành video bằng ffmpeg."""
import subprocess
from pathlib import Path

FPS = 30
PAD = 0.5   # khoảng lặng ngắn ở cuối mỗi cảnh (giây)
# Mọi đoạn dùng chung timescale để nối bằng concat -c copy không bị lệch
ENCODE_ARGS = [
    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-video_track_timescale", "15360",
    "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
    "-movflags", "+faststart",
]


def _run(cmd):
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Lệnh chạy quá 5 phút nên bị dừng: {' '.join(cmd[:3])} ...")
    if result.returncode != 0:
        raise RuntimeError(f"Lệnh lỗi: {' '.join(cmd)}\n{result.stderr[-2000:]}")
    return result.stdout


def audio_duration(path: str) -> float:
    out = _run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", path,
    ])
    return float(out.strip())


def _caption_filters(base: str, captions, first_input: int):
    """Chồng lần lượt các ảnh phụ đề (PNG trong suốt, đã cắt gọn) lên luồng `base`.
    captions: [(png, bắt đầu, kết thúc, x, y)]; mỗi ảnh chỉ hiện trong khoảng (bắt đầu, kết thúc) của nó.
    Trả về (các filter, nhãn luồng cuối)."""
    parts, label = [], base
    for k, (_, start, end, x, y) in enumerate(captions):
        out = f"c{k}"
        parts.append(
            f"[{label}][{first_input + k}:v]overlay={x}:{y}:format=auto:"
            f"enable='between(t,{start:.3f},{end:.3f})'[{out}]"
        )
        label = out
    return parts, label


def _run_segment(first_inputs: list[str], base_filter: str, captions, audio: str,
                 out_path: str, duration: float, pad: float) -> str:
    """Chạy ffmpeg cho một cảnh: luồng nền + các phụ đề + giọng đọc."""
    cmd = ["ffmpeg", "-y", *first_inputs]
    for png, *_ in captions:
        cmd += ["-loop", "1", "-i", png]
    cmd += ["-i", audio]
    audio_index = len(captions) + 1

    chain = [base_filter]
    parts, last = _caption_filters("bg", captions, 1)
    chain += parts
    chain.append(f"[{last}]format=yuv420p[v]")

    cmd += [
        "-filter_complex", ";".join(chain),
        "-map", "[v]", "-map", f"{audio_index}:a",
        "-af", f"apad=pad_dur={pad}",
        "-t", f"{duration:.3f}",
        *ENCODE_ARGS, out_path,
    ]
    _run(cmd)
    return out_path


def _cover_filter(size) -> str:
    """Phóng nguồn phủ kín khung rồi cắt giữa, đặt nhãn luồng nền là [bg]."""
    w, h = size
    return (f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
            f"fps={FPS},setsar=1[bg]")


def make_segment(image: str, audio: str, out_path: str, size, captions=(), pad: float = PAD) -> str:
    """Một cảnh = ảnh tĩnh (không zoom) + giọng đọc + phụ đề [(png, bắt đầu, kết thúc, x, y)] + khoảng lặng cuối."""
    duration = audio_duration(audio) + pad
    return _run_segment(["-loop", "1", "-i", image], _cover_filter(size), list(captions), audio,
                        out_path, duration, pad)


def make_video_segment(video: str, audio: str, out_path: str, size, captions=(),
                       pad: float = PAD) -> str:
    """Một cảnh = video của bạn (lặp/cắt theo độ dài giọng đọc, bỏ tiếng gốc) + phụ đề + giọng đọc."""
    duration = audio_duration(audio) + pad
    return _run_segment(["-stream_loop", "-1", "-i", video], _cover_filter(size), list(captions), audio,
                        out_path, duration, pad)


def concat_segments(segments: list[str], out_path: str) -> str:
    list_file = Path(out_path).with_suffix(".txt")
    list_file.write_text("".join(f"file '{Path(s).resolve()}'\n" for s in segments), encoding="utf-8")
    _run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(list_file),
        "-c", "copy", "-movflags", "+faststart", out_path,
    ])
    list_file.unlink(missing_ok=True)
    return out_path


def mix_music(video: str, music: str, out_path: str, volume: float = 0.12, fade: float = 2.0) -> str:
    """Trộn nhạc nền vào video đã ghép: nhạc tự lặp cho đủ dài, nhỏ hơn giọng đọc (volume 0-1),
    vào dần ở đầu và nhỏ dần ở cuối. Hình giữ nguyên (-c:v copy), chỉ mã hóa lại âm thanh."""
    total = audio_duration(video)
    fade = min(fade, total / 2)
    graph = (
        f"[1:a]volume={volume},afade=t=in:st=0:d=1.5,"
        f"afade=t=out:st={max(0.0, total - fade):.3f}:d={fade:.3f}[m];"
        "[0:a][m]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]"
    )
    _run([
        "ffmpeg", "-y", "-i", video, "-stream_loop", "-1", "-i", music,
        "-filter_complex", graph,
        "-map", "0:v", "-map", "[a]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-t", f"{total:.3f}", "-movflags", "+faststart", out_path,
    ])
    return out_path
