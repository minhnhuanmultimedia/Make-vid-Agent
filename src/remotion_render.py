"""Cầu nối sang Remotion: ghi props.json rồi gọi `npx remotion render` để dựng video.

Python vẫn lo kịch bản, giọng đọc, tải media và thời gian phụ đề. Remotion chỉ nhận kết quả đó
(props.json + thư mục public chứa ảnh nền, video nền, file giọng đọc) và xuất ra file mp4.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

from .build_video import FPS, PAD

REMOTION_DIR = Path(__file__).resolve().parent.parent / "remotion"
RENDER_TIMEOUT = 18 * 60   # giây; workflow cho cả bước tạo video tối đa 20 phút


def check_installed() -> None:
    """Báo lỗi sớm (trước khi tốn tiền gọi Gemini/ElevenLabs) nếu chưa cài Remotion."""
    if not shutil.which("npx"):
        raise RuntimeError("Chưa có Node.js (lệnh npx) nên không dùng được renderer Remotion. "
                           "Cài Node.js 18 trở lên, hoặc bỏ --renderer remotion để dùng ffmpeg.")
    if not (REMOTION_DIR / "node_modules").exists():
        raise RuntimeError("Chưa cài thư viện Remotion. Chạy: cd remotion && npm ci "
                           "(hoặc bỏ --renderer remotion để dùng ffmpeg).")


def scene_seconds(total: float) -> float:
    """Độ dài cảnh sau khi làm tròn theo khung hình, đúng như Remotion tính (toFrames trong timing.ts)."""
    return max(1, round(total * FPS)) / FPS


def transition_frames(kind: str, seconds: float, totals: list[float]) -> int:
    """Số khung hình của mỗi lần chuyển cảnh (0 nếu không chuyển). Đây là nơi duy nhất tính con số này:
    Python dùng nó để canh file .srt, còn Remotion nhận đúng số này qua props.json (transition.frames).
    Kẹp trong 0,1 giây tới PAD để chuyển cảnh chỉ chồng lên đoạn lặng cuối cảnh (giọng đọc hai cảnh không
    đè nhau), và không dài hơn nửa cảnh ngắn nhất. totals: thời lượng từng cảnh (giây)."""
    if kind == "none" or len(totals) < 2:
        return 0
    wanted = max(1, round(min(max(seconds, 0.1), PAD) * FPS))
    shortest = min(max(1, round(t * FPS)) for t in totals)
    return min(wanted, shortest // 2)


def transition_seconds(kind: str, seconds: float, totals: list[float]) -> float:
    """Như transition_frames nhưng tính bằng giây."""
    return transition_frames(kind, seconds, totals) / FPS


def scene_step(total: float, transition: float) -> float:
    """Mỗi cảnh đẩy mốc thời gian của cảnh sau đi bao nhiêu giây (chuyển cảnh làm hai cảnh chồng nhau)."""
    return scene_seconds(total) - transition


def write_props(scenes: list[dict], size: tuple[int, int], path: Path,
                transition: tuple[str, float] = ("fade", 0.3), caption_style: str = "fade",
                camera: str = "zoom", polish: bool = False, light_leak: bool = False) -> Path:
    """scenes: mỗi phần tử có heading, audio, duration, speech, background, captions (xem remotion/src/types.ts)."""
    kind, seconds = transition   # seconds: kết quả của transition_seconds()
    props = {"width": size[0], "height": size[1], "fps": FPS,
             "transition": {"type": kind, "seconds": seconds, "frames": round(seconds * FPS)},
             "captionStyle": caption_style,
             "camera": camera, "polish": polish, "lightLeak": light_leak,
             "scenes": scenes}
    path.write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def render(props_path: Path, public_dir: Path, out_path: Path, concurrency: int = 2) -> Path:
    """Dựng video bằng Remotion. Đường dẫn đưa vào đều đổi sang tuyệt đối vì lệnh chạy trong thư mục remotion/."""
    check_installed()
    cmd = [
        "npx", "remotion", "render", "src/index.ts", "Main", str(out_path.resolve()),
        f"--props={props_path.resolve()}",
        f"--public-dir={public_dir.resolve()}",
        f"--concurrency={max(1, concurrency)}",
        "--log=warn",
    ]
    # Máy không tải được Chrome của Remotion (mạng hạn chế) thì chỉ định trình duyệt có sẵn
    browser = os.environ.get("REMOTION_BROWSER_EXECUTABLE", "").strip()
    if browser:
        cmd.append(f"--browser-executable={browser}")
    try:
        result = subprocess.run(cmd, cwd=REMOTION_DIR, text=True, timeout=RENDER_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Remotion dựng quá {RENDER_TIMEOUT // 60} phút nên bị dừng. "
                           "Thử ít cảnh hơn, hoặc dùng --renderer ffmpeg (nhanh hơn).")
    if result.returncode != 0:
        raise RuntimeError(f"Remotion dựng video lỗi (mã {result.returncode}). Xem log phía trên để biết chi tiết.")
    if not out_path.exists():
        raise RuntimeError("Remotion báo xong nhưng không thấy file video.")
    return out_path
