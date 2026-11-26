"""Video tham khảo: lấy video từ link (YouTube, Google Drive, Dropbox, link trực tiếp), nhờ Gemini xem cả hình lẫn lời nói
rồi trả về bản phân tích có cấu trúc để viết kịch bản mới theo cùng phong cách.

Video tham khảo CHỈ để phân tích: không nằm trong video đầu ra, không
lên Artifacts/Release. File tải về nằm trong thư mục tạm và bị xóa ngay khi xong, bản đã tải
lên Gemini cũng được xóa.
"""
import mimetypes
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

from google import genai
from google.genai import types

from . import media
from .errors import ReferenceVideoError, warn
from .generate_script import (
    DEFAULT_MODEL, FALLBACK_MODELS, MAX_ATTEMPTS, PERMANENT_ERRORS, TRANSIENT_ERRORS, _extract_json,
)

MAX_MINUTES = 20                 # chỉ phân tích tối đa chừng này phút đầu của video
MIN_SCENES, MAX_SCENES = 3, 12   # khoảng số cảnh khi để AI tự chọn
PROCESS_TIMEOUT = 600            # chờ Gemini xử lý file video tối đa 10 phút (giây)
CALL_TIMEOUT_MS = 300_000        # một lần Gemini xem video có thể lâu hơn lần viết kịch bản
YOUTUBE_HOSTS = ("youtube.com", "youtu.be", "youtube-nocookie.com")

ANALYSIS_PROMPT = """Bạn là biên tập viên video giàu kinh nghiệm.
Hãy xem kỹ video này (cả hình ảnh lẫn lời nói) rồi phân tích để người khác có thể viết một kịch bản MỚI
theo cùng phong cách. Viết toàn bộ phần phân tích bằng tiếng Việt, diễn đạt bằng lời của bạn,
không chép nguyên văn những đoạn lời thoại dài.

Chỉ trả về JSON hợp lệ theo đúng cấu trúc sau, không thêm giải thích:
{{
  "topic": "chủ đề chính của video, một cụm từ ngắn gọn dùng làm đề bài (tối đa 12 từ)",
  "language": "ngôn ngữ lời nói chính trong video",
  "summary": "tóm tắt nội dung video trong 2-4 câu",
  "main_points": ["ý chính 1", "ý chính 2"],
  "structure": [
    {{"part": "tên phần, ví dụ Mở đầu", "purpose": "phần này làm gì, kể theo cách nào"}}
  ],
  "tone": "giọng điệu người nói (thân mật, nghiêm túc, hài hước, truyền cảm hứng...)",
  "visual_style": "phong cách hình ảnh: loại cảnh quay, màu sắc, chữ trên hình, cách chuyển cảnh",
  "pacing": "nhịp độ: nhanh hay chậm, độ dài mỗi đoạn, cách giữ chân người xem",
  "suggested_scenes": {min_scenes}
}}
Trong đó "main_points" có 3-8 ý, "structure" liệt kê các phần theo đúng thứ tự trong video,
"suggested_scenes" là số nguyên từ {min_scenes} đến {max_scenes} cho số cảnh hợp lý nếu dựng lại video này.
"""


def is_youtube(url: str) -> bool:
    host = urlparse(url).netloc.lower().split(":")[0]
    return any(host == h or host.endswith("." + h) for h in YOUTUBE_HOSTS)


def _short(url: str) -> str:
    return url if len(url) <= 70 else url[:67] + "..."


def _video_duration(path: Path) -> float | None:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, timeout=60,
        )
        return float(out.stdout.strip())
    except Exception:
        return None


def _download(url: str, dest: Path) -> Path:
    """Tải video tham khảo về thư mục tạm. Lỗi thì dừng hẳn và báo nguyên nhân."""
    try:
        if "drive.google.com" in url or "docs.google.com" in url:
            path = media.download_gdrive(url, dest)
        else:
            path = media.download_http(url, dest, 1)
    except Exception as exc:
        low = str(exc).lower()
        if "drive.google.com" in url or "docs.google.com" in url:
            raise ReferenceVideoError(
                "Không tải được video tham khảo từ Google Drive",
                f"Link {_short(url)}: mở file trên Drive, bấm Chia sẻ, chọn 'Bất kỳ ai có đường liên kết' "
                "rồi chạy lại.", str(exc)[:200]) from exc
        if "404" in low:
            raise ReferenceVideoError("Link video tham khảo không tồn tại (404)",
                                      f"Link {_short(url)}: kiểm tra lại đường dẫn.") from exc
        if "403" in low or "401" in low:
            raise ReferenceVideoError("Link video tham khảo bị chặn",
                                      f"Link {_short(url)}: link cần đăng nhập hoặc không cho tải trực tiếp, "
                                      "hãy dùng link công khai.") from exc
        if "không phải ảnh/video" in low:
            raise ReferenceVideoError("Link không phải video trực tiếp",
                                      f"Link {_short(url)}: dán link YouTube, link Drive/Dropbox của file "
                                      "hoặc link thẳng tới file .mp4.") from exc
        raise ReferenceVideoError("Không tải được video tham khảo",
                                  f"Link {_short(url)}: kiểm tra link còn dùng được không.",
                                  str(exc)[:200]) from exc
    is_drive = "drive.google.com" in url or "docs.google.com" in url
    if not path and is_drive:
        # gdown trả về rỗng khi file Drive chưa chia sẻ công khai
        raise ReferenceVideoError(
            "Không tải được video tham khảo từ Google Drive",
            f"Link {_short(url)}: mở file trên Drive, bấm Chia sẻ, chọn 'Bất kỳ ai có đường liên kết' "
            "rồi chạy lại.")
    if not path or media.kind_of(path) != "video":
        raise ReferenceVideoError(
            "Link không phải video",
            f"Link {_short(url)}: cần một video (.mp4 .mov .mkv .webm .m4v .avi). "
            "Với Google Drive, hãy kiểm tra file đã chia sẻ 'Bất kỳ ai có đường liên kết'.")
    print(f"[reference] Đã tải {path.name} ({path.stat().st_size / 1e6:.1f} MB)")
    return path


def _explain_gemini(exc: Exception, youtube: bool) -> ReferenceVideoError:
    msg = str(exc)
    low = msg.lower()
    if any(k in low for k in ("api_key_invalid", "api key not valid", "unauthenticated")):
        return ReferenceVideoError("Key Gemini sai hoặc bị khóa",
                                   "Tạo key mới tại https://aistudio.google.com/apikey rồi cập nhật secret GEMINI_API_KEY.")
    if any(k in low for k in ("resource_exhausted", "429", "quota")):
        return ReferenceVideoError("Hết hạn mức Gemini khi xem video tham khảo",
                                   "Xem video tốn hạn mức hơn viết chữ. Đợi vài phút rồi chạy lại, "
                                   "dùng key khác, hoặc dùng video ngắn hơn.")
    if youtube and any(k in low for k in ("permission_denied", "403", "400", "invalid_argument", "private")):
        return ReferenceVideoError("Gemini không xem được video YouTube này",
                                   "Video có thể ở chế độ riêng tư, bị giới hạn độ tuổi hoặc không cho nhúng. "
                                   "Dùng video công khai, hoặc tải video lên Google Drive rồi dán link Drive.")
    if any(k in low for k in ("503", "unavailable", "overloaded", "timed out", "timeout", "deadline")):
        return ReferenceVideoError("Gemini đang quá tải khi xem video",
                                   "Đã thử cả model dự phòng và chờ thử lại vài phút mà Google vẫn quá tải. "
                                   "Đợi 10-15 phút rồi chạy lại.")
    if any(k in low for k in ("not_found", "404")):
        return ReferenceVideoError("Model Gemini không xem được video",
                                   "Đặt biến GEMINI_MODEL (Settings > Variables) thành model hỗ trợ video, "
                                   "ví dụ dòng flash mới nhất.", msg[:200])
    return ReferenceVideoError("Gemini không phân tích được video tham khảo",
                               "Thử chạy lại. Nếu vẫn lỗi, thử video khác hoặc ngắn hơn.", msg[:300])


def _wait_active(client, file) -> object:
    """Chờ Gemini xử lý xong file video đã tải lên."""
    start = time.time()
    while True:
        state = str(getattr(file.state, "name", file.state) or "")
        if state == "ACTIVE":
            return file
        if state == "FAILED":
            raise ReferenceVideoError("Gemini không đọc được file video",
                                      "File có thể hỏng hoặc định dạng lạ. Xuất lại thành .mp4 rồi thử lại.")
        if time.time() - start > PROCESS_TIMEOUT:
            raise ReferenceVideoError("Gemini xử lý video quá lâu",
                                      "Thử video ngắn hơn hoặc nhẹ hơn.")
        time.sleep(5)
        file = client.files.get(name=file.name)


def _validate_analysis(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError("Phân tích không phải JSON object.")
    structure = [s for s in (data.get("structure") or []) if isinstance(s, dict) and s.get("part")]
    if not data.get("summary") or not structure:
        raise ValueError("Phân tích thiếu 'summary' hoặc 'structure'.")
    points = [str(p) for p in (data.get("main_points") or []) if str(p).strip()]
    try:
        n = int(data.get("suggested_scenes"))
    except (TypeError, ValueError):
        n = len(structure)
    summary = str(data["summary"]).strip()
    topic = " ".join(str(data.get("topic") or "").split())
    if not topic:   # Gemini quên trường topic: lấy câu đầu của tóm tắt làm chủ đề
        topic = re.split(r"(?<=[.!?。])\s", summary, maxsplit=1)[0][:120]
    return {
        "topic": topic,
        "language": str(data.get("language") or "").strip(),
        "summary": summary,
        "main_points": points,
        "structure": [{"part": str(s["part"]).strip(), "purpose": str(s.get("purpose") or "").strip()}
                      for s in structure],
        "tone": str(data.get("tone") or "").strip(),
        "visual_style": str(data.get("visual_style") or "").strip(),
        "pacing": str(data.get("pacing") or "").strip(),
        "suggested_scenes": max(MIN_SCENES, min(MAX_SCENES, n)),
    }


RETRY_WAIT = 10   # giây chờ giữa các lần thử lại khi Google quá tải
RETRYABLE_ERRORS = TRANSIENT_ERRORS + ("429", "RESOURCE_EXHAUSTED")


def _is_retryable(msg: str) -> bool:
    return any(m in msg for m in RETRYABLE_ERRORS)


def _is_permanent(msg: str) -> bool:
    return any(m in msg for m in PERMANENT_ERRORS)


def _analyze(client, video_part: types.Part, youtube: bool) -> dict:
    prompt = ANALYSIS_PROMPT.format(min_scenes=MIN_SCENES, max_scenes=MAX_SCENES)
    contents = [types.Content(parts=[video_part, types.Part(text=prompt)])]
    models = list(dict.fromkeys([os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL, *FALLBACK_MODELS]))
    last_error = None
    # Tối đa MAX_ATTEMPTS lần gọi tất cả: mỗi lần lỗi thì đổi sang model kế tiếp, hết lượt thì dừng báo lỗi.
    for attempt in range(1, MAX_ATTEMPTS + 1):
        model = models[(attempt - 1) % len(models)]
        try:
            response = client.models.generate_content(
                model=model, contents=contents,
                config={"response_mime_type": "application/json", "temperature": 0.3},
            )
            print(f"[reference] Gemini ({model}) đã xem xong video")
            return _validate_analysis(_extract_json(response.text))
        except Exception as exc:
            last_error = exc
            msg = str(exc)
            print(f"[reference] {model}, lần thử {attempt}/{MAX_ATTEMPTS} thất bại: {msg[:300]}")
            if _is_permanent(msg):
                raise _explain_gemini(exc, youtube) from exc   # key sai: thử lại vô ích
            if attempt < MAX_ATTEMPTS and _is_retryable(msg):
                time.sleep(RETRY_WAIT)
    raise _explain_gemini(last_error, youtube)


def analyze_reference(reference_url: str = "") -> dict | None:
    """Trả về bản phân tích video tham khảo, hoặc None nếu người dùng không cung cấp video.
    Có video mà lỗi thì ném ReferenceVideoError (dừng hẳn, không dựng video)."""
    urls = media.parse_urls(reference_url or "")
    if (reference_url or "").strip() and not urls:
        raise ReferenceVideoError("Link video tham khảo không hợp lệ",
                                  "Link phải bắt đầu bằng http:// hoặc https://. Kiểm tra lại ô 'Link video tham khảo'.")
    if len(urls) > 1:
        warn("Chỉ dùng được một video tham khảo",
             f"Bạn dán {len(urls)} link: đã dùng link đầu tiên, bỏ qua phần còn lại.")

    if not urls:
        return None

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Thiếu GEMINI_API_KEY. Hãy thêm vào GitHub Secrets (hoặc file .env khi chạy local).")
    client = genai.Client(api_key=api_key, http_options={"timeout": CALL_TIMEOUT_MS})
    limit = f"{MAX_MINUTES * 60}s"

    tmp = None
    uploaded = None
    try:
        if urls and is_youtube(urls[0]):
            youtube = True
            print(f"==> Gemini đang xem video YouTube tham khảo (tối đa {MAX_MINUTES} phút đầu)")
            part = types.Part(file_data=types.FileData(file_uri=urls[0]),
                              video_metadata=types.VideoMetadata(end_offset=limit))
        else:
            youtube = False
            tmp = Path(tempfile.mkdtemp(prefix="reference_"))
            print("==> Đang tải video tham khảo từ link")
            path = _download(urls[0], tmp)
            dur = _video_duration(path)
            if dur and dur > MAX_MINUTES * 60:
                warn("Video tham khảo dài hơn giới hạn",
                     f"Video dài {dur / 60:.0f} phút, chỉ phân tích {MAX_MINUTES} phút đầu.")
            print("==> Đang tải video tham khảo lên Gemini để phân tích")
            mime = mimetypes.guess_type(path.name)[0] or "video/mp4"
            try:
                uploaded = client.files.upload(file=str(path), config={"mime_type": mime})
                uploaded = _wait_active(client, uploaded)
            except ReferenceVideoError:
                raise
            except Exception as exc:
                raise _explain_gemini(exc, False) from exc
            part = types.Part(file_data=types.FileData(file_uri=uploaded.uri, mime_type=uploaded.mime_type or mime),
                              video_metadata=types.VideoMetadata(end_offset=limit))
        return _analyze(client, part, youtube)
    finally:
        if uploaded is not None:
            try:
                client.files.delete(name=uploaded.name)
            except Exception as exc:
                print(f"[reference] Không xóa được file trên Gemini: {exc}")
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)


def format_for_prompt(analysis: dict) -> str:
    """Biến phân tích thành đoạn chữ đưa vào prompt viết kịch bản."""
    lines = [f"  Ngôn ngữ video mẫu: {analysis['language'] or 'không rõ'}",
             f"  Tóm tắt: {analysis['summary']}"]
    if analysis["main_points"]:
        lines.append("  Ý chính: " + "; ".join(analysis["main_points"]))
    lines.append("  Cấu trúc theo thứ tự:")
    lines += [f"    {i}. {s['part']}: {s['purpose']}" for i, s in enumerate(analysis["structure"], 1)]
    for key, label in (("tone", "Giọng điệu"), ("visual_style", "Phong cách hình ảnh"), ("pacing", "Nhịp độ")):
        if analysis[key]:
            lines.append(f"  {label}: {analysis[key]}")
    return "\n".join(lines)


def to_markdown(analysis: dict) -> str:
    """Phân tích dưới dạng Markdown cho trang tóm tắt của GitHub Actions."""
    out = [f"- **Chủ đề:** {analysis['topic']}",
           f"- **Ngôn ngữ video mẫu:** {analysis['language'] or 'không rõ'}",
           f"- **Tóm tắt:** {analysis['summary']}"]
    if analysis["main_points"]:
        out.append("- **Ý chính:**")
        out += [f"  - {p}" for p in analysis["main_points"]]
    out.append("- **Cấu trúc:**")
    out += [f"  {i}. **{s['part']}**: {s['purpose']}" for i, s in enumerate(analysis["structure"], 1)]
    for key, label in (("tone", "Giọng điệu"), ("visual_style", "Phong cách hình ảnh"), ("pacing", "Nhịp độ")):
        if analysis[key]:
            out.append(f"- **{label}:** {analysis[key]}")
    out.append(f"- **Số cảnh AI gợi ý:** {analysis['suggested_scenes']}")
    return "\n".join(out)
