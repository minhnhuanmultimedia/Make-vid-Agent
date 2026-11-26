"""Dùng Gemini để viết kịch bản video dạng JSON."""
import json
import os
import re
import time

from google import genai

DEFAULT_MODEL = "gemini-3.8-flash"
FALLBACK_MODELS = ["gemini-3.6-flash", "gemini-3.5-flash-lite"]
# Lỗi tạm thời phía Google (quá tải, timeout): chờ chút rồi thử lại, hết lượt thì qua model khác
TRANSIENT_ERRORS = ("503", "UNAVAILABLE", "500", "INTERNAL", "504", "DEADLINE", "timed out", "Timeout")
# Lỗi do key (sai, bị khóa): thử lại hay đổi model đều vô ích nên dừng ngay
PERMANENT_ERRORS = ("API_KEY_INVALID", "API key not valid", "UNAUTHENTICATED")
MAX_ATTEMPTS = 5           # tổng số lần gọi Gemini khi viết kịch bản trước khi dừng báo lỗi
RETRY_WAITS = (5, 10, 15, 20)   # giây chờ sau lần lỗi thứ 1, 2, 3, 4 (lỗi quá tải thường kéo dài vài chục giây)

PROMPT_TEMPLATE = """Bạn là biên kịch video ngắn chuyên nghiệp.
Hãy viết kịch bản video về chủ đề: "{topic}"

Yêu cầu:
- Ngôn ngữ lời thuyết minh và chữ trên màn hình: {language}
- Gồm {scenes_text}, mạch lạc: mở đầu thu hút, phần thân rõ ràng, kết thúc có lời kêu gọi.
- Mỗi cảnh có lời thuyết minh khoảng {words} từ, tự nhiên, dễ đọc thành tiếng, không dùng emoji hay ký hiệu lạ.
- "on_screen_text" là dòng chữ ngắn (tối đa 10 từ) hiện trên màn hình.
- "image_query" là từ khóa tiếng Anh (2-4 từ) mô tả hình nền phù hợp cảnh đó.
{style_block}{reference_block}{tags_block}{media_block}
Chỉ trả về JSON hợp lệ theo đúng cấu trúc sau, không thêm giải thích:
{{
  "title": "Tiêu đề video",
  "scenes": [
    {{
      "heading": "Tên cảnh ngắn",
      "narration": "Lời thuyết minh của cảnh",
      "on_screen_text": "Chữ hiện trên màn hình",
      "image_query": "english keywords",
      "media": ""
    }}
  ]
}}
"""

TAGS_BLOCK = """- Lời thuyết minh được đọc bởi giọng AI hiểu thẻ cảm xúc. Hãy chèn thẻ cảm xúc bằng TIẾNG ANH trong ngoặc vuông
  ở đầu câu khi phù hợp, ví dụ [excited], [whispering], [calm], [curious], [serious], [laughing], [sighs].
  Tối đa 1 thẻ mỗi câu, khoảng 1-3 thẻ mỗi cảnh, thẻ phải hợp với nội dung câu và không tính vào số từ.
  Chỉ đặt thẻ trong "narration", tuyệt đối không đặt trong "title", "heading" hay "on_screen_text".
  Đây là ngoại lệ duy nhất của quy tắc không dùng ký hiệu lạ.
"""

MEDIA_BLOCK_TEMPLATE = """- Người dùng đã có sẵn các file ảnh/video sau (đoán nội dung qua tên file):
{names}
  Với mỗi cảnh, nếu có file phù hợp thì điền ĐÚNG tên file đó vào "media" (mỗi file nên dùng cho ít nhất một cảnh);
  nếu không file nào hợp thì để "media" là chuỗi rỗng.
"""


# Phong cách kịch bản: mã -> (tên hiển thị, hướng dẫn cho Gemini). "auto" = không ép phong cách.
STYLES = {
    "serious": ("Nghiêm túc",
                "Giọng điềm đạm, chững chạc, dùng từ chính xác, câu rõ ràng, không đùa cợt, không cảm thán thừa."),
    "enthusiastic": ("Hứng thú",
                     "Giọng sôi nổi, năng lượng cao, câu ngắn có nhịp, cảm xúc tích cực, hay đặt câu hỏi gợi tò mò, "
                     "nhưng không quá lố."),
    "humorous": ("Hài hước",
                 "Dí dỏm, mỗi cảnh có ít nhất một câu đùa, so sánh bất ngờ hoặc chơi chữ nhẹ nhàng, tự nhiên; "
                 "không chê bai ai, không dùng nội dung nhạy cảm."),
    "playful": ("Vui nhộn",
                "Tinh nghịch, tươi vui, ngôn ngữ trẻ trung gần gũi như bạn bè trò chuyện, hình ảnh sinh động."),
    "inspiring": ("Truyền cảm hứng",
                  "Ấm áp, tích cực, khích lệ hành động, câu có sức nặng, kể bằng hình ảnh và ví dụ truyền động lực, "
                  "kết bằng lời thúc giục."),
    "warm": ("Ấm áp, tâm tình",
             "Như người thân kể chuyện: nhẹ nhàng, chân thành, xưng hô thân mật, nhịp chậm rãi."),
    "dramatic": ("Kịch tính, hồi hộp",
                 "Tạo căng thẳng và tò mò, câu ngắn, ngắt nhịp, giữ bí mật đến gần cuối, đẩy lên cao trào rồi mới giải đáp."),
    "educational": ("Giáo dục, dễ hiểu",
                    "Giải thích từng bước như người thầy tận tâm, ví dụ đời thường, giải nghĩa thuật ngữ khi dùng, "
                    "nhắc lại ý chính ở cuối."),
}

STYLE_BLOCK_TEMPLATE = """- Phong cách kịch bản: {label}. {guidance}
  Áp dụng cho cả lời thuyết minh lẫn chữ trên màn hình, nhưng nội dung vẫn phải chính xác, không bịa số liệu.
{override}"""

STYLE_OVERRIDE_REFERENCE = """  Phong cách này ƯU TIÊN hơn mục "Giọng điệu" trong phần phân tích video tham khảo bên dưới:
  chỉ mượn cấu trúc, nhịp độ và phong cách hình ảnh của video đó.
"""

REFERENCE_BLOCK_TEMPLATE = """- Người dùng cung cấp một video tham khảo. Đây là phần phân tích của video đó:
{analysis}
  Hãy viết kịch bản MỚI về chủ đề trên, đi theo cùng cấu trúc các phần, giọng điệu, nhịp độ và phong cách
  hình ảnh (thể hiện qua "image_query") của video tham khảo.
  Nội dung phải hoàn toàn mới theo chủ đề; tuyệt đối không chép lại câu chữ, ví dụ hay số liệu riêng của video tham khảo.
  Nếu chủ đề khác hẳn video tham khảo thì chỉ mượn cách kể chuyện, không mượn nội dung.
  Lời thuyết minh vẫn viết bằng ngôn ngữ đã yêu cầu ở trên, bất kể video tham khảo nói tiếng gì.
"""

_TAG_RE = re.compile(r"\[[^\]]{1,60}\]")


def _no_tags(text: str) -> str:
    return " ".join(_TAG_RE.sub(" ", text or "").split())


def _extract_json(text: str) -> dict:
    text = text.strip()
    # Phòng trường hợp model bọc trong ```json ... ```
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    return json.loads(text)


def _validate(script: dict, scene_range: tuple[int, int] | None = None) -> dict:
    if not isinstance(script, dict) or not script.get("scenes"):
        raise ValueError("Kịch bản từ Gemini không có danh sách 'scenes'.")
    if scene_range and not scene_range[0] <= len(script["scenes"]) <= scene_range[1]:
        # Ném lỗi để vòng thử lại bên dưới xin Gemini viết lại
        raise ValueError(f"Kịch bản có {len(script['scenes'])} cảnh, ngoài khoảng "
                         f"{scene_range[0]}-{scene_range[1]} cảnh cho phép.")
    script["title"] = _no_tags(script.get("title") or "") or "Video"
    for i, scene in enumerate(script["scenes"], start=1):
        if not scene.get("narration"):
            raise ValueError(f"Cảnh {i} thiếu 'narration'.")
        scene["heading"] = _no_tags(scene.get("heading") or "") or f"Cảnh {i}"
        # Thẻ cảm xúc chỉ được nằm trong lời đọc, không hiện lên màn hình
        scene["on_screen_text"] = _no_tags(scene.get("on_screen_text") or "") or scene["heading"]
        scene.setdefault("image_query", "abstract background")
        scene.setdefault("media", "")
    return script


def generate_script(topic: str, language: str = "Tiếng Việt", scenes: int | None = 6,
                    words_per_scene: int = 40, media_files: list[str] | None = None,
                    emotion_tags: bool = False, reference_text: str = "",
                    scene_range: tuple[int, int] = (3, 12), suggested_scenes: int = 6,
                    style: str = "auto") -> dict:
    """scenes=None nghĩa là để AI tự chọn số cảnh (trong scene_range) theo video tham khảo."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError(
            "Thiếu GEMINI_API_KEY. Hãy thêm vào GitHub Secrets (hoặc file .env khi chạy local)."
        )
    # Google hay đổi/ngừng model, nên có danh sách dự phòng: model nào báo không tồn tại
    # hoặc hết hạn mức thì tự thử model tiếp theo.
    models = list(dict.fromkeys([os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL, *FALLBACK_MODELS]))
    # Timeout 35 giây (đơn vị ms): một lần gọi bị treo thì bỏ sớm để qua model khác, không làm đứng workflow
    client = genai.Client(api_key=api_key, http_options={"timeout": 35_000})

    media_block = ""
    if media_files:
        names = "\n".join(f"    - {n}" for n in media_files[:60])
        media_block = MEDIA_BLOCK_TEMPLATE.format(names=names)

    if scenes is None:
        scenes_text = (f"số cảnh phù hợp với cấu trúc video tham khảo, từ {scene_range[0]} đến "
                       f"{scene_range[1]} cảnh (gợi ý khoảng {suggested_scenes} cảnh)")
        accepted = scene_range
    else:
        scenes_text = f"đúng {scenes} cảnh"
        accepted = None   # giữ hành vi cũ: không ép số cảnh
    reference_block = REFERENCE_BLOCK_TEMPLATE.format(analysis=reference_text) if reference_text else ""
    style_block = ""
    if style != "auto":
        if style not in STYLES:
            raise ValueError(f"Phong cách '{style}' không có trong danh sách: auto, {', '.join(STYLES)}")
        label, guidance = STYLES[style]
        style_block = STYLE_BLOCK_TEMPLATE.format(
            label=label, guidance=guidance, override=STYLE_OVERRIDE_REFERENCE if reference_text else "")

    prompt = PROMPT_TEMPLATE.format(
        topic=topic, language=language, scenes_text=scenes_text, words=words_per_scene,
        media_block=media_block, tags_block=TAGS_BLOCK if emotion_tags else "",
        reference_block=reference_block, style_block=style_block,
    )

    # Tối đa MAX_ATTEMPTS lần gọi tất cả: mỗi lần lỗi thì đổi sang model kế tiếp, xoay vòng qua model chính
    # rồi các model dự phòng. Hết lượt thì dừng và báo lỗi; key sai thì dừng ngay từ lần đầu.
    last_error = None
    tried = []
    low_thinking = True   # viết kịch bản không cần suy nghĩ sâu: giảm thinking để Gemini trả lời nhanh hơn nhiều
    attempt = 0
    while attempt < MAX_ATTEMPTS:
        attempt += 1
        model = models[(attempt - 1) % len(models)]
        tried.append(model)
        config = {"response_mime_type": "application/json", "temperature": 0.8}
        if low_thinking:
            config["thinking_config"] = {"thinking_level": "LOW"}
        try:
            response = client.models.generate_content(model=model, contents=prompt, config=config)
            print(f"[gemini] Dùng model {model}")
            return _validate(_extract_json(response.text), accepted)
        except Exception as exc:  # JSON lỗi hoặc API lỗi: thử lại bằng model kế tiếp
            last_error = exc
            msg = str(exc)
            print(f"[gemini] {model}, lần thử {attempt}/{MAX_ATTEMPTS} thất bại: {msg[:300]}")
            if any(m in msg for m in PERMANENT_ERRORS):
                raise RuntimeError(f"Key Gemini sai hoặc bị khóa, nên dừng ngay: {msg[:200]}") from exc
            if low_thinking and "thinking" in msg.lower():
                low_thinking = False   # model không nhận tùy chọn này: gọi lại như cũ, không tính là một lần thử
                attempt -= 1
                tried.pop()
                continue
            if attempt < MAX_ATTEMPTS and any(m in msg for m in TRANSIENT_ERRORS):
                time.sleep(RETRY_WAITS[attempt - 1])   # quá tải: chờ giãn dần rồi thử model khác
    raise RuntimeError(f"Không tạo được kịch bản sau {MAX_ATTEMPTS} lần thử (model: {', '.join(tried)}): {last_error}")
