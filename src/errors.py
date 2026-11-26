"""Biến lỗi kỹ thuật thành lời nhắn tiếng Việt: nguyên nhân + cách sửa.

- explain(exc): lỗi làm dừng cả quy trình (report_fatal in ra log, ghi vào trang tóm tắt của GitHub).
- warn(...): cảnh báo, quy trình vẫn chạy tiếp (link media hỏng, ElevenLabs lỗi rồi chuyển giọng...).
  Cảnh báo được gom vào output/warnings.md để workflow đưa lên trang tóm tắt.
"""
import os
from pathlib import Path

WARNINGS_FILE = Path(os.environ.get("WARNINGS_FILE", "output/warnings.md"))
ON_GITHUB = os.environ.get("GITHUB_ACTIONS") == "true"


class ReferenceVideoError(RuntimeError):
    """Lỗi khi lấy hoặc phân tích video tham khảo. Đã có sẵn tiêu đề + cách sửa tiếng Việt,
    quy trình dừng hẳn (không dựng video khi người dùng đã yêu cầu bám theo video mẫu)."""

    def __init__(self, title: str, advice: str, detail: str = ""):
        super().__init__(f"{title}. {advice} {detail}".strip())
        self.title = title
        self.advice = advice


class VoiceError(RuntimeError):
    """ElevenLabs không đọc được (hết key, key sai, lỗi kéo dài). Đã có sẵn tiêu đề + cách sửa tiếng Việt;
    quy trình dừng hẳn, không tự đổi sang giọng khác để video không bị lẫn hai giọng."""

    def __init__(self, title: str, advice: str, detail: str = ""):
        super().__init__(f"{title}. {advice} {detail}".strip())
        self.title = title
        self.advice = advice


def _esc(text: str, prop: bool = False) -> str:
    """Thoát ký tự đặc biệt theo định dạng annotation của GitHub Actions."""
    text = str(text).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return text.replace(":", "%3A").replace(",", "%2C") if prop else text


def _annotate(level: str, title: str, message: str) -> None:
    if ON_GITHUB:
        print(f"::{level} title={_esc(title, True)}::{_esc(message)}", flush=True)
    else:
        print(f"[{'LỖI' if level == 'error' else 'LƯU Ý'}] {title}: {message}", flush=True)


def reset_warnings() -> None:
    WARNINGS_FILE.unlink(missing_ok=True)


def warn(title: str, advice: str) -> None:
    """Cảnh báo không làm dừng quy trình."""
    _annotate("warning", title, advice)
    WARNINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(WARNINGS_FILE, "a", encoding="utf-8") as f:
        f.write(f"- ⚠️ **{title}.** {advice}\n")


def explain(exc: Exception) -> tuple[str, str]:
    """(tiêu đề, cách sửa) bằng tiếng Việt cho lỗi làm dừng quy trình."""
    if isinstance(exc, (ReferenceVideoError, VoiceError)):
        return exc.title, exc.advice

    low = str(exc).lower()

    if "thiếu gemini_api_key" in low:
        return ("Chưa có key Gemini",
                "Vào Settings > Secrets and variables > Actions, thêm secret GEMINI_API_KEY "
                "(lấy key tại https://aistudio.google.com/apikey) rồi chạy lại.")

    if "không tạo được kịch bản" in low:
        if any(k in low for k in ("api_key_invalid", "api key not valid", "permission_denied",
                                  "unauthenticated")):
            return ("Key Gemini sai hoặc bị khóa",
                    "Tạo key mới tại https://aistudio.google.com/apikey rồi cập nhật secret GEMINI_API_KEY.")
        if any(k in low for k in ("resource_exhausted", "429", "quota")):
            return ("Hết hạn mức Gemini",
                    "Key Gemini đã dùng hết hạn mức (bản miễn phí giới hạn theo phút và theo ngày). "
                    "Đợi vài phút rồi chạy lại, hoặc dùng key khác.")
        if any(k in low for k in ("503", "unavailable", "overloaded", "timed out", "timeout", "deadline")):
            return ("Gemini đang quá tải",
                    "Google đang quá tải, đã thử cả model dự phòng mà vẫn không được. "
                    "Đợi vài phút rồi bấm Run workflow lại, thường là qua.")
        return ("Gemini không viết được kịch bản",
                "Thử chạy lại. Nếu vẫn lỗi, đổi chủ đề cho rõ hơn hoặc xem chi tiết kỹ thuật bên dưới.")

    if "edge-tts" in low:
        return ("Giọng đọc miễn phí (edge-tts) không phản hồi",
                "Dịch vụ đọc của Microsoft đang lỗi tạm thời. Chạy lại sau ít phút, "
                "hoặc chọn ElevenLabs ở ô giọng đọc.")

    if "lệnh" in low and ("lỗi" in low or "quá 5 phút" in low):
        return ("Ghép video bằng ffmpeg bị lỗi",
                "Thường do ảnh/video của bro bị hỏng hoặc định dạng lạ. Thử chạy lại không kèm link media; "
                "nếu vẫn lỗi thì gửi phần chi tiết kỹ thuật bên dưới cho người hỗ trợ.")

    return ("Lỗi chưa rõ nguyên nhân",
            "Mở log của bước 'Tạo video', kéo xuống cuối xem dòng lỗi, rồi gửi cho người hỗ trợ.")


def explain_media(url: str, exc: Exception | None = None) -> tuple[str, str]:
    """(tiêu đề, cách sửa) cho một link media không tải được."""
    low = str(exc or "").lower()
    short = url if len(url) <= 70 else url[:67] + "..."
    if "drive.google.com" in url or "docs.google.com" in url:
        return ("Không tải được file từ Google Drive",
                f"Link {short}: mở file trên Drive, bấm Chia sẻ, chọn quyền truy cập chung là "
                "'Bất kỳ ai có đường liên kết' rồi chạy lại. Lần này video dùng ảnh nền thay thế.")
    if "404" in low:
        return ("Link media không tồn tại (404)", f"Link {short}: kiểm tra lại đường dẫn. Lần này video dùng ảnh nền thay thế.")
    if "403" in low or "401" in low:
        return ("Link media bị chặn", f"Link {short}: link cần đăng nhập hoặc không cho tải trực tiếp, "
                "hãy dùng link công khai. Lần này video dùng ảnh nền thay thế.")
    if "quá lớn" in low:
        return ("File media quá lớn", f"Link {short}: {exc}. Hãy nén bớt hoặc cắt ngắn file. "
                "Lần này video dùng ảnh nền thay thế.")
    if "không phải ảnh/video" in low:
        return ("Link không phải ảnh hoặc video trực tiếp",
                f"Link {short}: dán link thẳng tới file .jpg/.png/.mp4, hoặc link Drive/Dropbox của file. "
                "Lần này video dùng ảnh nền thay thế.")
    return ("Không tải được media từ link", f"Link {short}: kiểm tra link còn dùng được không. "
            "Lần này video dùng ảnh nền thay thế.")


def explain_eleven(exc: Exception) -> tuple[str, str]:
    """(tiêu đề, cách sửa) khi ElevenLabs lỗi và quy trình dừng lại."""
    low = str(exc).lower()
    if "401" in low or "invalid_api_key" in low:
        return ("Key ElevenLabs sai, video đã dừng",
                "Kiểm tra lại secret ELEVENLABS_API_KEY rồi chạy lại. Muốn dùng giọng miễn phí "
                "thì chọn 'edge' ở ô giọng đọc.")
    if "quota" in low or "402" in low or "429" in low:
        return ("ElevenLabs hết hạn mức, video đã dừng",
                "Hết ký tự trong gói ElevenLabs hoặc đang bị giới hạn tốc độ. Chờ sang kỳ mới, nạp thêm, "
                "thêm key khác vào secret ELEVENLABS_API_KEY, hoặc chọn 'edge' ở ô giọng đọc.")
    return ("ElevenLabs gặp lỗi, video đã dừng",
            f"Đã thử lại nhiều lần vẫn không được. Chạy lại sau ít phút. Chi tiết: {str(exc)[:200]}")


def report_fatal(exc: Exception) -> None:
    """In lỗi dễ hiểu ra log, tạo annotation đỏ và ghi vào trang tóm tắt của GitHub."""
    title, advice = explain(exc)
    detail = f"{type(exc).__name__}: {str(exc)[:500]}"
    print(f"\n[LỖI] {title}\n  Cách sửa: {advice}\n  Chi tiết kỹ thuật: {detail}\n", flush=True)
    _annotate("error", title, advice)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(f"## ❌ Dựng video thất bại\n\n**{title}**\n\n{advice}\n\n"
                    f"<details><summary>Chi tiết kỹ thuật</summary>\n\n```\n{detail}\n```\n\n</details>\n")
