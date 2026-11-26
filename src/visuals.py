"""Tạo hình nền cho từng cảnh: ảnh của bạn, ảnh Pexels (tùy chọn) hoặc gradient, kèm chữ bằng Pillow."""
import colorsys
import io
import os
import random
import re

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

# Cho phép ảnh rất nặng / độ phân giải cực lớn (ảnh do chính bạn cung cấp)
Image.MAX_IMAGE_PIXELS = None

SIZES = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
}

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/opentype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]


# Font cho tiếng Nhật/Hàn/Trung (cài bằng gói fonts-noto-cjk). Mỗi file .ttc chứa nhiều biến thể:
# 0 = Nhật, 1 = Hàn, 2 = Trung giản thể
CJK_FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "C:/Windows/Fonts/msyh.ttc",
]
_HANGUL = re.compile(r"[\u1100-\u11ff\uac00-\ud7af]")
_KANA = re.compile(r"[\u3040-\u30ff]")
_HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
# Ký tự Nhật/Trung (không dùng dấu cách giữa các từ) -> ngắt dòng theo từng ký tự
_NOSPACE = re.compile(r"[\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff00-\uffef]")


def _cjk_face(text: str) -> int | None:
    """Chọn biến thể font CJK theo chữ trong câu; None = không có chữ CJK."""
    if _HANGUL.search(text):
        return 1
    if _KANA.search(text):
        return 0
    if _HAN.search(text):
        return 2
    return None


def _load_font(size: int, text: str = "") -> ImageFont.FreeTypeFont:
    face = _cjk_face(text)
    if face is not None:
        for path in CJK_FONT_CANDIDATES:
            if os.path.exists(path):
                try:
                    return ImageFont.truetype(path, size, index=face)
                except Exception:
                    return ImageFont.truetype(path, size)
        print("[visuals] Không tìm thấy font CJK (cài fonts-noto-cjk), chữ Nhật/Hàn/Trung có thể bị ô vuông.")
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    print("[visuals] Không tìm thấy font hỗ trợ tiếng Việt, dùng font mặc định (có thể lỗi dấu).")
    return ImageFont.load_default()


def _gradient(size, seed: int) -> Image.Image:
    rng = random.Random(seed)
    hue = rng.random()
    c1 = tuple(int(v * 255) for v in colorsys.hsv_to_rgb(hue, 0.65, 0.55))
    c2 = tuple(int(v * 255) for v in colorsys.hsv_to_rgb((hue + 0.12) % 1, 0.75, 0.2))
    w, h = size
    base = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / (h - 1)
        base.putpixel((0, y), tuple(int(c1[i] * (1 - t) + c2[i] * t) for i in range(3)))
    return base.resize((w, h))


def query_variants(queries: list[str]) -> list[int]:
    """Với mỗi cảnh: đây là lần thứ mấy (từ 0) cùng từ khóa ảnh xuất hiện, để các cảnh trùng từ khóa
    lấy ảnh Pexels khác nhau thay vì cùng một ảnh."""
    seen: dict[str, int] = {}
    out = []
    for q in queries:
        key = " ".join((q or "").lower().split())
        out.append(seen.get(key, 0))
        seen[key] = seen.get(key, 0) + 1
    return out


def _fetch_pexels(query: str, size, variant: int = 0) -> Image.Image | None:
    key = os.environ.get("PEXELS_API_KEY")
    if not key:
        return None
    try:
        orientation = "portrait" if size[1] > size[0] else "landscape"
        r = requests.get(
            "https://api.pexels.com/v1/search",
            headers={"Authorization": key},
            params={"query": query, "orientation": orientation, "per_page": 8},
            timeout=20,
        )
        r.raise_for_status()
        photos = r.json().get("photos", [])
        if not photos:
            return None
        img = requests.get(photos[variant % len(photos)]["src"]["large2x"], timeout=30)
        img.raise_for_status()
        return Image.open(io.BytesIO(img.content)).convert("RGB")
    except Exception as exc:
        print(f"[pexels] Bỏ qua ảnh cho '{query}': {exc}")
        return None


def _cover(img: Image.Image, size) -> Image.Image:
    """Phóng/thu ảnh phủ kín khung rồi cắt giữa."""
    w, h = size
    scale = max(w / img.width, h / img.height)
    nw, nh = max(w, round(img.width * scale)), max(h, round(img.height * scale))
    img = img.resize((nw, nh), Image.LANCZOS, reducing_gap=2.0)
    left = (img.width - w) // 2
    top = (img.height - h) // 2
    return img.crop((left, top, left + w, top + h))


def load_image_cover(path, size) -> Image.Image:
    """Mở ảnh của người dùng (kể cả ảnh rất nặng), xoay đúng chiều EXIF, thu về đúng khung."""
    with Image.open(path) as img:
        img.draft("RGB", (size[0] * 2, size[1] * 2))  # JPEG: giải mã nhanh ở độ phân giải thấp hơn
        img = ImageOps.exif_transpose(img).convert("RGB")
    return _cover(img, size)


def _wrap_chars(draw, text, font, max_width):
    """Ngắt dòng theo từng ký tự (tiếng Nhật/Trung không có dấu cách giữa các từ)."""
    lines, line = [], ""
    for ch in text:
        trial = line + ch
        if not line or draw.textlength(trial, font=font) <= max_width:
            line = trial
        else:
            lines.append(line.strip())
            line = ch.lstrip()
    if line.strip():
        lines.append(line.strip())
    return lines


def _wrap(draw, text, font, max_width):
    letters = [c for c in text if not c.isspace()]
    if letters and sum(1 for c in letters if _NOSPACE.match(c)) / len(letters) > 0.3:
        return _wrap_chars(draw, text, font, max_width)
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= max_width:
            line = trial
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def _wrap_balanced(draw, text, font, max_width):
    """Ngắt dòng như _wrap nhưng cân bằng độ dài các dòng, tránh dòng cuối chỉ còn một chữ lẻ."""
    lines = _wrap(draw, text, font, max_width)
    if len(lines) < 2:
        return lines
    n = len(lines)
    lo, hi = int(max_width / 2), int(max_width)
    while lo < hi:   # tìm bề rộng nhỏ nhất mà vẫn chỉ cần n dòng
        mid = (lo + hi) // 2
        if len(_wrap(draw, text, font, mid)) <= n:
            hi = mid
        else:
            lo = mid + 1
    return _wrap(draw, text, font, hi)


# ---- Kiểu phụ đề: chỉnh các số này để đổi cỡ chữ / vị trí ----
CAPTION_SIZE = {"landscape": 0.032, "portrait": 0.048}   # cỡ chữ theo chiều rộng khung (nhỏ hơn = chữ nhỏ hơn)
CAPTION_BOTTOM = {"landscape": 0.07, "portrait": 0.16}   # khoảng cách từ đáy lên, theo chiều cao khung
CAPTION_BOX_ALPHA = 150                                  # độ đậm nền mờ sau chữ (0-255), 0 = không có nền


def _text_layer(text: str, size, dim: float) -> Image.Image:
    """Lớp RGBA trong suốt: phủ tối nhẹ (dim) + phụ đề trắng có bóng, nằm gần đáy khung."""
    w, h = size
    layer = Image.new("RGBA", size, (0, 0, 0, int(255 * dim)))
    draw = ImageDraw.Draw(layer)
    mode = "portrait" if h >= w else "landscape"   # khung vuông dùng cỡ chữ của khung dọc
    font_size = int(w * CAPTION_SIZE[mode])
    font = _load_font(font_size, text)

    margin = int(w * 0.08)
    lines = _wrap_balanced(draw, text, font, w - 2 * margin)
    if not lines:
        return layer
    line_h = int(font_size * 1.35)
    block_h = line_h * len(lines)
    # Khung dọc (TikTok/Shorts/Reels) chừa nhiều hơn ở đáy vì có nút và tên kênh đè lên
    y = h - int(h * CAPTION_BOTTOM[mode]) - block_h

    widths = [draw.textlength(line, font=font) for line in lines]
    if CAPTION_BOX_ALPHA:
        pad_x, pad_y = int(font_size * 0.7), int(font_size * 0.35)
        max_w = max(widths)
        draw.rounded_rectangle(
            [(w - max_w) / 2 - pad_x, y - pad_y, (w + max_w) / 2 + pad_x, y + block_h + pad_y],
            radius=int(font_size * 0.4), fill=(0, 0, 0, CAPTION_BOX_ALPHA),
        )

    shadow = max(2, font_size // 28)
    for line, tw in zip(lines, widths):
        x = (w - tw) / 2
        draw.text((x + shadow, y + shadow), line, font=font, fill=(0, 0, 0, 255))   # bóng chữ
        draw.text((x, y), line, font=font, fill=(255, 255, 255, 255))
        y += line_h
    return layer


def render_slide(text: str, query: str, index: int, out_path: str, aspect: str = "16:9",
                 media_path: str | None = None, variant: int = 0) -> str:
    """Ảnh nền (ưu tiên: ảnh của bạn > Pexels > gradient) + chữ."""
    size = SIZES[aspect]

    if media_path:
        bg, dim = load_image_cover(media_path, size), 0.1
    else:
        photo = _fetch_pexels(query, size, variant)
        if photo is not None:
            bg, dim = _cover(photo, size).filter(ImageFilter.GaussianBlur(2)), 0.15
        else:
            bg, dim = _gradient(size, seed=index * 7919), 0.0

    out = Image.alpha_composite(bg.convert("RGBA"), _text_layer(text, size, dim)).convert("RGB")
    out.save(out_path, "PNG", compress_level=1)   # file trung gian: lưu nhanh quan trọng hơn lưu nhỏ
    return out_path


def render_overlay(text: str, out_path: str, aspect: str = "16:9",
                   dim: float = 0.0) -> tuple[str, int, int]:
    """PNG trong suốt chỉ chứa phụ đề, để ffmpeg chồng lên ảnh/video nền.
    Chỉ lưu vùng có chữ (không lưu cả khung hình) nên ffmpeg giải mã và trộn ít điểm ảnh hơn nhiều.
    Trả về (đường dẫn, x, y): vị trí góc trên trái của vùng đó trong khung hình."""
    layer = _text_layer(text, SIZES[aspect], dim=dim)
    box = layer.getbbox()
    if box is None:   # không có gì để vẽ: một điểm ảnh trong suốt
        layer, box = Image.new("RGBA", (1, 1), (0, 0, 0, 0)), (0, 0, 1, 1)
    else:
        layer = layer.crop(box)
    layer.save(out_path, "PNG", compress_level=1)
    return out_path, box[0], box[1]
