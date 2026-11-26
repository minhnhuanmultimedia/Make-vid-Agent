"""Nhập media của bạn (ảnh/video, kể cả file nặng): quét thư mục, tải từ link, gán cho từng cảnh."""
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

import requests

from .errors import explain_media, warn

MAX_DOWNLOAD_MB = 500   # file tải qua link lớn hơn mức này bị bỏ qua (tránh đầy ổ đĩa và treo workflow)

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}

AUDIO_EXT = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".oga", ".opus", ".flac"}

AUDIO_CONTENT_TYPE_EXT = {
    "audio/mpeg": ".mp3", "audio/mp3": ".mp3", "audio/mp4": ".m4a", "audio/x-m4a": ".m4a",
    "audio/aac": ".aac", "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/ogg": ".ogg",
    "audio/opus": ".opus", "audio/flac": ".flac",
}

CONTENT_TYPE_EXT = {
    "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp",
    "video/mp4": ".mp4", "video/quicktime": ".mov", "video/webm": ".webm",
    "video/x-matroska": ".mkv",
}


def kind_of(path) -> str | None:
    ext = Path(path).suffix.lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    return None


def is_audio(path) -> bool:
    return Path(path).suffix.lower() in AUDIO_EXT


def scan(media_dir) -> list[Path]:
    """Liệt kê ảnh/video trong thư mục (kể cả thư mục con), bỏ qua file ẩn."""
    root = Path(media_dir)
    if not root.exists():
        return []
    files = [
        p for p in root.rglob("*")
        if p.is_file() and kind_of(p)
        and not any(part.startswith(".") for part in p.relative_to(root).parts)
    ]
    return sorted(files)


def rel_names(files: list[Path], media_dir) -> list[str]:
    root = Path(media_dir)
    return [f.relative_to(root).as_posix() for f in files]


def parse_urls(text: str) -> list[str]:
    """Tách danh sách link, ngăn cách bằng khoảng trắng, xuống dòng hoặc dấu phẩy."""
    return [u for u in re.split(r"[\s,]+", text or "") if u.lower().startswith(("http://", "https://"))]


def _safe_name(name: str) -> str:
    return re.sub(r"[^\w.\- ]", "_", name).strip() or "media"


def download_gdrive(url: str, dest_dir: Path) -> Path | None:
    import gdown  # chỉ cần khi có link Google Drive

    # gdown 6.x đã bỏ tham số fuzzy -> tự tách ID file rồi tải bằng id=
    m = re.search(r"/d/([\w-]+)", url) or re.search(r"[?&]id=([\w-]+)", url)
    if not m:
        raise ValueError("không tách được ID file từ link Google Drive")
    out = gdown.download(id=m.group(1), output=str(dest_dir) + "/", quiet=True)
    return Path(out) if out else None


def download_http(url: str, dest_dir: Path, index: int, audio: bool = False) -> Path:
    host = urlparse(url).netloc.lower()
    if "dropbox.com" in host:
        url = url.replace("dl=0", "dl=1") if "dl=0" in url else url + ("&" if "?" in url else "?") + "dl=1"

    headers = {"User-Agent": "Mozilla/5.0 (video-workflow)"}
    with requests.get(url, stream=True, timeout=(15, 120), allow_redirects=True, headers=headers) as r:
        r.raise_for_status()
        limit = MAX_DOWNLOAD_MB * 1024 * 1024
        declared = r.headers.get("Content-Length", "")
        if declared.isdigit() and int(declared) > limit:
            raise ValueError(f"file quá lớn ({int(declared) / 1e6:.0f} MB, tối đa {MAX_DOWNLOAD_MB} MB)")
        name = ""
        cd = r.headers.get("Content-Disposition", "")
        m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)\"?", cd)
        if m:
            name = unquote(m.group(1))
        if not name:
            name = unquote(Path(urlparse(r.url).path).name)
        supported = is_audio if audio else kind_of
        if not supported(name):
            table = AUDIO_CONTENT_TYPE_EXT if audio else CONTENT_TYPE_EXT
            ext = table.get(r.headers.get("Content-Type", "").split(";")[0].strip().lower())
            if not ext:
                raise ValueError("link không phải file nhạc trực tiếp" if audio
                                 else "link không phải ảnh/video trực tiếp")
            name = f"{'music' if audio else 'media'}_{index}{ext}"
        path = dest_dir / _safe_name(name)
        written = 0
        try:
            with open(path, "wb") as f:
                for chunk in r.iter_content(chunk_size=1024 * 1024):
                    written += len(chunk)
                    if written > limit:   # máy chủ không báo dung lượng trước: dừng khi vượt mức
                        raise ValueError(f"file quá lớn (tối đa {MAX_DOWNLOAD_MB} MB)")
                    f.write(chunk)
        except ValueError:
            path.unlink(missing_ok=True)
            raise
    return path


def download_urls(urls: list[str], dest_dir) -> list[Path]:
    """Tải media từ link (Google Drive, Dropbox hoặc link trực tiếp). Link lỗi chỉ bị bỏ qua."""
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    saved = []
    for i, url in enumerate(urls, start=1):
        try:
            if "drive.google.com" in url or "docs.google.com" in url:
                path = download_gdrive(url, dest)
            else:
                path = download_http(url, dest, i)
            if path and kind_of(path):
                print(f"[media] Đã tải {path.name} ({path.stat().st_size / 1e6:.1f} MB)")
                saved.append(path)
            else:
                # gdown trả về rỗng khi Drive chưa chia sẻ công khai; link thường thì sai định dạng
                print(f"[media] Bỏ qua {url}: không phải ảnh/video được hỗ trợ")
                warn(*explain_media(url, ValueError("không phải ảnh/video được hỗ trợ")))
        except Exception as exc:
            print(f"[media] Bỏ qua {url}: {exc}")
            warn(*explain_media(url, exc))
    return saved


def download_music(url: str, dest_dir) -> Path | None:
    """Tải 1 file nhạc nền (mp3/m4a/wav... qua Google Drive, Dropbox hoặc link trực tiếp).
    Lỗi thì cảnh báo và trả về None: video vẫn được dựng, chỉ là không có nhạc."""
    url = (url or "").strip()
    if not url:
        return None
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    short = url if len(url) <= 70 else url[:67] + "..."
    host = urlparse(url).netloc.lower()
    if any(h in host for h in ("youtube.com", "youtu.be", "spotify.com", "soundcloud.com", "tiktok.com")):
        warn("Link nhạc không dùng được",
             f"Link {short}: YouTube/Spotify/SoundCloud không tải được trực tiếp (và thường có bản quyền). "
             "Hãy dùng file .mp3 để trên Google Drive (Anyone with the link), Dropbox hoặc link mp3 trực tiếp. "
             "Lần này video không có nhạc nền.")
        return None
    try:
        if "drive.google.com" in url or "docs.google.com" in url:
            path = download_gdrive(url, dest)
        else:
            path = download_http(url, dest, 1, audio=True)
        if path and is_audio(path):
            print(f"[nhạc] Đã tải {path.name} ({path.stat().st_size / 1e6:.1f} MB)")
            return path
        warn("Link nhạc không phải file âm thanh",
             f"Link {short}: cần file .mp3/.m4a/.wav. Với Google Drive hãy chia sẻ 'Bất kỳ ai có đường liên kết'. "
             "Lần này video không có nhạc nền.")
    except Exception as exc:
        print(f"[nhạc] Bỏ qua {url}: {exc}")
        warn("Không tải được nhạc nền",
             f"Link {short}: kiểm tra link còn dùng được và để chế độ công khai. Lần này video không có nhạc nền.")
    return None


def assign_media(script: dict, files: list[Path], media_dir) -> None:
    """Giữ media mà Gemini chọn cho cảnh; cảnh nào chưa có thì chia đều file còn lại, hết thì quay vòng."""
    names = rel_names(files, media_dir)
    if not names:
        for scene in script["scenes"]:
            scene["media"] = ""
        return

    by_lower = {n.lower(): n for n in names}
    by_base = {Path(n).name.lower(): n for n in names}

    def resolve(value: str) -> str:
        value = (value or "").strip()
        return by_lower.get(value.lower()) or by_base.get(Path(value).name.lower(), "") if value else ""

    used = set()
    for scene in script["scenes"]:
        scene["media"] = resolve(scene.get("media", ""))
        if scene["media"]:
            used.add(scene["media"])

    unused = [n for n in names if n not in used]
    cycle = 0
    for scene in script["scenes"]:
        if scene["media"]:
            continue
        if unused:
            scene["media"] = unused.pop(0)
        else:
            scene["media"] = names[cycle % len(names)]
            cycle += 1
