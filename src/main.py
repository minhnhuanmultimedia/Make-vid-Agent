"""Điểm vào: chủ đề -> kịch bản Gemini -> giọng đọc -> hình/video -> video mp4.

Ví dụ:
    python -m src.main --topic "5 thói quen giúp ngủ ngon"
    python -m src.main --topic "Du lịch Đà Lạt" --media-urls "https://..."
    python -m src.main --script-file examples/sample_script.json   # bỏ qua Gemini
"""
import argparse
import json
import os
import re
import shutil
import sys
import traceback
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import dotenv_values

from . import remotion_render
from .errors import ReferenceVideoError, report_fatal, reset_warnings, warn
from .build_video import (PAD, audio_duration, concat_segments, make_segment, make_video_segment,
                          mix_music)
from .generate_script import STYLES, generate_script, _validate as validate_script
from .media import assign_media, download_music, download_urls, kind_of, parse_urls, rel_names, scan
from .stages import lap, reset_laps, write_report
from .reference import MAX_SCENES, MIN_SCENES, analyze_reference, format_for_prompt, to_markdown
from .subtitles import MAX_CHARS, allocate, allocate_timed, split_chunks, write_srt
from .tts import (AUDIO_TAG_MODELS, ELEVEN_DEFAULT_MODEL, default_voice, load_timings, resolve_provider, strip_tags,
                  synthesize)
from .visuals import SIZES, query_variants, render_overlay, render_slide

LANGUAGE_NAMES = {
    "vi": "Tiếng Việt",
    "en": "English",
    "ja": "日本語 (Japanese)",
    "ko": "한국어 (Korean)",
    "zh": "中文 (Chinese)",
    "fr": "Français (French)",
    "de": "Deutsch (German)",
    "es": "Español (Spanish)",
}


def slugify(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")   # NFKD không tách được chữ đ
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text[:50] or "video"


def load_dotenv_if_present():
    """Đọc file .env (nếu có). Bỏ qua giá trị rỗng và không đè biến môi trường đã đặt sẵn."""
    env = Path(".env")
    if not env.exists():
        return
    for k, v in dotenv_values(env, encoding="utf-8").items():
        if v and v.strip():
            os.environ.setdefault(k, v.strip())


def scenes_arg(value: str) -> str:
    """--scenes nhận số cảnh hoặc 'auto' (AI tự chọn theo video tham khảo)."""
    if value == "auto":
        return value
    if value.isdigit() and int(value) > 0:
        return value
    raise argparse.ArgumentTypeError("phải là số cảnh (vd 6) hoặc 'auto'")


def plan_captions(scene, aspect, text_mode, speech, total, audio=None):
    """Danh sách [(chữ, bắt đầu, kết thúc)] theo thời gian của cảnh.
    sub = phụ đề theo lời đọc, title = một dòng chữ tóm ý cả cảnh, none = không chữ."""
    if text_mode == "sub":
        chunks = split_chunks(strip_tags(scene["narration"]), MAX_CHARS[aspect])   # phụ đề không hiện thẻ cảm xúc
        # Có mốc thời gian thật từ giọng đọc thì dùng, không thì ước lượng theo độ dài chữ
        times = allocate_timed(chunks, load_timings(audio), total) if audio else None
        return [(c, s, e) for c, (s, e) in zip(chunks, times or allocate(chunks, speech, total))]
    if text_mode == "title":
        return [(scene["on_screen_text"], 0.0, total)]
    return []


def render_background(scene, i, out_png, aspect, media_path, kind, variant=0):
    """Ảnh nền cho một cảnh: ảnh của bạn nếu dùng được; không có hoặc lỗi thì ảnh Pexels / nền gradient."""
    if kind == "image":
        try:
            return render_slide("", scene["image_query"], i, out_png, aspect,
                                media_path=str(media_path), variant=variant)
        except Exception as exc:
            print(f"[media] Không dùng được ảnh {media_path.name}: {exc}")
    return render_slide("", scene["image_query"], i, out_png, aspect, variant=variant)


def scene_media(scene, media_dir):
    """(đường dẫn, loại) media của cảnh; (None, None) nếu cảnh không có media."""
    media = scene.get("media") or ""
    if not media or not media_dir:
        return None, None
    path = media_dir / media
    return path, kind_of(path)


def build_scene(scene, i, work, speak, aspect, size, media_dir, text_mode="sub", variant=0):
    """Dựng một cảnh. Có media thì dùng, lỗi media thì tự rơi về nền gradient/Pexels.
    Trả về (file đoạn video, thời lượng cảnh, danh sách phụ đề)."""
    audio = speak(scene["narration"], str(work / f"s{i:02d}.mp3"))
    out = str(work / f"s{i:02d}.mp4")
    speech = audio_duration(audio)
    total = speech + PAD

    subs = plan_captions(scene, aspect, text_mode, speech, total, audio)
    captions = []
    for k, (text, start, end) in enumerate(subs):
        png, x, y = render_overlay(text, str(work / f"s{i:02d}_c{k:02d}.png"), aspect)
        captions.append((png, start, end, x, y))

    media_path, kind = scene_media(scene, media_dir)
    if kind == "video":
        try:
            return make_video_segment(str(media_path), audio, out, size, captions), total, subs
        except Exception as exc:
            print(f"[media] Không dùng được video {scene['media']}: {exc}")

    image = render_background(scene, i, str(work / f"s{i:02d}.png"), aspect, media_path, kind, variant)
    return make_segment(image, audio, out, size, captions), total, subs


def build_scene_remotion(scene, i, public, speak, aspect, text_mode="sub", media_dir=None, variant=0):
    """Chuẩn bị một cảnh cho Remotion: giọng đọc, nền, thời gian phụ đề, tất cả nằm trong thư mục `public`.
    Không dựng video ở đây (Remotion dựng một lần cho cả video). Trả về (mô tả cảnh, thời lượng, phụ đề)."""
    audio = speak(scene["narration"], str(public / f"s{i:02d}.mp3"))
    speech = audio_duration(audio)
    total = speech + PAD
    subs = plan_captions(scene, aspect, text_mode, speech, total, audio)

    media_path, kind = scene_media(scene, media_dir)
    background = None
    if kind == "video":
        try:
            name = f"s{i:02d}_bg{media_path.suffix.lower()}"
            shutil.copyfile(media_path, public / name)
            background = {"type": "video", "file": name,
                          "videoDuration": audio_duration(str(media_path))}
        except Exception as exc:
            print(f"[media] Không dùng được video {scene['media']}: {exc}")

    if background is None:   # ảnh của bạn, hoặc không có media / media lỗi: ảnh Pexels hoặc nền gradient
        render_background(scene, i, str(public / f"s{i:02d}_bg.png"), aspect, media_path, kind, variant)
        background = {"type": "image", "file": f"s{i:02d}_bg.png"}

    record = {
        "heading": scene["heading"],
        "audio": f"s{i:02d}.mp3",
        "duration": total,
        "speech": speech,
        "background": background,
        "captions": [{"text": t, "start": s, "end": e} for t, s, e in subs],
    }
    return record, total, subs


def run():
    load_dotenv_if_present()
    reset_warnings()
    p = argparse.ArgumentParser(description="Tạo video tự động bằng Gemini + edge-tts + ffmpeg")
    p.add_argument("--topic", help="Chủ đề video")
    p.add_argument("--script-file", help="Dùng kịch bản JSON có sẵn thay vì gọi Gemini")
    p.add_argument("--lang", default="vi", choices=list(LANGUAGE_NAMES))
    p.add_argument("--scenes", type=scenes_arg, default="6",
                   help="Số cảnh, hoặc 'auto' để AI tự chọn theo cấu trúc video tham khảo")
    p.add_argument("--style", choices=["auto", *STYLES], default="auto",
                   help="Phong cách kịch bản: auto (theo video tham khảo nếu có) hoặc " + ", ".join(STYLES))
    p.add_argument("--reference", default="",
                   help="Link video tham khảo (YouTube, Google Drive, Dropbox, link trực tiếp). "
                        "AI xem video rồi viết kịch bản mới theo cùng cấu trúc và phong cách")
    p.add_argument("--words", type=int, default=40, help="Số từ thuyết minh mỗi cảnh")
    p.add_argument("--aspect", default="16:9", choices=list(SIZES))
    p.add_argument("--text-mode", default="sub", choices=["sub", "title", "none"],
                   help="Chữ trên video: sub = phụ đề theo lời đọc (kèm file .srt), "
                        "title = dòng chữ tóm ý ngắn, none = không hiện chữ")
    p.add_argument("--tts", default="auto", choices=["auto", "elevenlabs", "edge"],
                   help="Nguồn giọng đọc: auto = ElevenLabs nếu có ELEVENLABS_API_KEY, không thì edge-tts")
    p.add_argument("--emotion-tags", default="auto", choices=["auto", "on", "off"],
                   help="Thẻ cảm xúc [excited]... trong lời đọc: auto = bật khi dùng ElevenLabs v3/v4")
    p.add_argument("--voice-gender", default="female", choices=["female", "male"],
                   help="Giọng nữ hoặc nam của giọng miễn phí (edge-tts). ElevenLabs thì chọn giọng bằng ELEVENLABS_VOICE_ID")
    p.add_argument("--rate", default="+0%", help="Tốc độ đọc, ví dụ +10%% hoặc -10%%")
    p.add_argument("--media-urls", default="",
                   help="Link tải ảnh/video (Google Drive, Dropbox, link trực tiếp), cách nhau bằng khoảng trắng/dấu phẩy")
    p.add_argument("--no-media", action="store_true", help="Không dùng media của bạn")
    p.add_argument("--music-url", default="",
                   help="Link nhạc nền (file mp3/m4a/wav qua Google Drive, Dropbox hoặc link trực tiếp)")
    p.add_argument("--music-volume", type=float, default=0.12,
                   help="Âm lượng nhạc nền so với gốc, 0-1 (mặc định 0.12 để không lấn giọng đọc)")
    p.add_argument("--workers", type=int, default=3,
                   help="Số cảnh dựng song song (mặc định 3, vừa đủ nhanh mà không vượt giới hạn đồng thời của ElevenLabs)")
    p.add_argument("--renderer", default="ffmpeg", choices=["ffmpeg", "remotion"],
                   help="Cách dựng video: ffmpeg (nhanh, ảnh tĩnh) hoặc remotion "
                        "(zoom nhẹ cho ảnh nền, cần Node.js và `cd remotion && npm ci`)")
    p.add_argument("--transition", default="fade", choices=["none", "fade", "slide", "wipe", "flash", "push", "zoom", "iris", "dip",
                            "cube", "door", "lift", "cover", "spin", "defocus", "slit", "diamond", "shutter", "mix"],
                   help="Chuyển cảnh khi dùng --renderer remotion (ffmpeg nối thẳng, không chuyển cảnh). "
                        "flash = chớp trắng, push = đẩy ngang nhanh có mờ chuyển động, zoom = lao xuyên cảnh, "
                        "iris = nở từ giữa thành hình tròn, dip = tối về đen rồi sáng lên, "
                        "cube/door = 3D, lift/cover = đẩy hoặc đè, spin = xoáy, defocus = mất nét, "
                        "slit/diamond/shutter = mở theo hình, mix = xoay vòng nhiều kiểu êm mắt")
    p.add_argument("--caption-style", default="fade", choices=["fade", "pop", "karaoke", "words", "blur",
                            "rise", "fill", "type", "marker"],
                   help="Hiệu ứng phụ đề khi dùng --renderer remotion: fade (mờ dần), pop (bật ra), "
                        "karaoke (từng từ sáng vàng theo giọng đọc), words (từng từ hiện dần), "
                        "blur (từng từ nổi lên từ vùng mờ), rise (từng từ trồi lên từ đường cắt), "
                        "fill (màu quét trong từng từ đúng nhịp đọc), type (gõ từng chữ có con trỏ), "
                        "marker (từ khóa có bút dạ quang quét dưới)")
    p.add_argument("--camera", default="zoom", choices=["zoom", "auto", "mix", "punch", "tilt", "glide", "pullback", "handheld",
                            "rack", "orbit"],
                   help="Chuyển động máy khi dùng --renderer remotion: zoom = zoom chậm như cũ, "
                        "auto = xen kẽ push-in, pan, pull-out mỗi cảnh một kiểu, mix = xoay vòng 10 kiểu êm mắt, "
                        "punch = crash zoom đàn hồi, tilt = ngẩng lên bật thẳng, "
                        "glide = trang ảnh trượt ở góc xiên, pullback = lùi xa từ cận cảnh, handheld = cầm tay, "
                        "rack = kéo nét, orbit = quay vòng 3D")
    p.add_argument("--polish", default="off", choices=["off", "on", "leak"],
                   help="Khi dùng --renderer remotion: on = phủ vignette và hạt phim cho ra chất điện ảnh, "
                        "leak = như on, thêm vệt sáng ấm (light leak) quét qua đầu mỗi cảnh")
    p.add_argument("--transition-seconds", type=float, default=0.3,
                   help="Độ dài mỗi lần chuyển cảnh, 0,1 tới 0,5 giây (tối đa bằng khoảng lặng cuối cảnh)")
    p.add_argument("--remotion-concurrency", type=int, default=2,
                   help="Số khung hình Remotion dựng song song (mặc định 2, hợp runner 2 nhân)")
    p.add_argument("--out-dir", default="output")
    args = p.parse_args()
    reset_laps()

    # Kiểm tra Remotion sớm, trước khi tốn lượt gọi Gemini/ElevenLabs
    if args.renderer == "remotion":
        remotion_render.check_installed()

    # Không có --topic vẫn chạy được nếu có video tham khảo (AI tự rút chủ đề); kiểm tra ở bước 1

    # 0. Media của bạn: chỉ nhận qua link, tải vào thư mục tạm trong output/ và xóa khi xong
    out_dir = Path(args.out_dir)
    media_dir = out_dir / "media"
    files = []
    if not args.no_media:
        urls = parse_urls(args.media_urls or os.environ.get("MEDIA_URLS", ""))
        if urls:
            print(f"==> Đang tải {len(urls)} file media từ link")
            download_urls(urls, media_dir)
            files = scan(media_dir)
            print(f"==> Có {len(files)} file media dùng được")

    # 0b. Nhạc nền (không bắt buộc): lỗi thì chỉ cảnh báo, video vẫn dựng bình thường
    music_dir = out_dir / "music"
    music = download_music(args.music_url or os.environ.get("MUSIC_URL", ""), music_dir)
    lap("Tải media và nhạc")

    # 1. Kịch bản
    model = os.environ.get("ELEVENLABS_MODEL") or ELEVEN_DEFAULT_MODEL
    use_tags = args.emotion_tags == "on" or (
        args.emotion_tags == "auto" and resolve_provider(args.tts) == "elevenlabs"
        and model in AUDIO_TAG_MODELS
    )
    analysis = None
    if args.script_file:
        # Cùng bước kiểm tra như kịch bản của Gemini: tự điền trường còn thiếu thay vì lỗi KeyError giữa chừng
        script = validate_script(json.loads(Path(args.script_file).read_text(encoding="utf-8")))
    else:
        # Video tham khảo (nếu có): lỗi ở đây dừng hẳn, không dựng video không đúng ý
        analysis = analyze_reference(args.reference or os.environ.get("REFERENCE_URL", ""))
        topic = (args.topic or "").strip()
        topic_from_video = not topic
        if topic_from_video:
            if not analysis:
                raise ReferenceVideoError(
                    "Chưa có chủ đề và cũng không có video tham khảo",
                    "Điền ô '1) Chủ đề', hoặc dán link vào ô '2) Link video tham khảo' "
                    "để AI tự rút chủ đề từ video.")
            topic = analysis["topic"]
            print(f"==> Chủ đề tự rút ra từ video tham khảo: {topic}", flush=True)
        if analysis:
            print("==> Phân tích video tham khảo:\n" + to_markdown(analysis), flush=True)
        scenes = None
        if args.scenes == "auto":
            if analysis:
                print(f"==> AI tự chọn số cảnh theo video tham khảo (gợi ý {analysis['suggested_scenes']})")
            else:
                warn("Chưa có video tham khảo nên dùng 6 cảnh",
                     "Bạn chọn 'Theo video tham khảo' ở ô độ dài nhưng không đưa video nào. "
                     "Đã dùng 6 cảnh thay thế.")
                scenes = 6
        else:
            scenes = int(args.scenes)
        reference_text = format_for_prompt(analysis) if analysis else ""
        if topic_from_video:
            reference_text += ("\n  Lưu ý: chủ đề được rút ra từ chính video tham khảo. Hãy tự phát triển ý tưởng, "
                               "ví dụ, chi tiết và cách diễn đạt riêng, đừng lặp lại những chi tiết đặc thù "
                               "hay câu chữ của video tham khảo.")
        if args.style != "auto":
            print(f"==> Phong cách kịch bản: {STYLES[args.style][0]}", flush=True)
        print(f"==> Gemini đang viết kịch bản: {topic}")
        script = generate_script(
            topic, LANGUAGE_NAMES[args.lang], scenes, args.words,
            media_files=rel_names(files, media_dir), emotion_tags=use_tags,
            reference_text=reference_text,
            scene_range=(MIN_SCENES, MAX_SCENES),
            suggested_scenes=analysis["suggested_scenes"] if analysis else 6,
            style=args.style,
        )
        if analysis:
            script["reference_analysis"] = analysis
    assign_media(script, files, media_dir)
    lap("Viết kịch bản (Gemini, video tham khảo)")

    name = slugify(script["title"])
    work = out_dir / "work"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    (out_dir / f"{name}.script.json").write_text(
        json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"==> Tiêu đề: {script['title']} ({len(script['scenes'])} cảnh)")

    # 2. Giọng đọc + hình/video + từng đoạn
    print(f"==> Giọng đọc: {resolve_provider(args.tts)}")

    voice = default_voice(args.lang, args.voice_gender)

    def speak(text, path):
        return synthesize(text, path, voice, args.rate, args.lang, args.tts)

    size = SIZES[args.aspect]
    n_scenes = len(script["scenes"])

    use_remotion = args.renderer == "remotion"
    public = work / "public"   # Remotion đọc ảnh nền, video nền, giọng đọc từ thư mục này
    if use_remotion:
        public.mkdir(parents=True)

    variants = query_variants([sc["image_query"] for sc in script["scenes"]])

    def run_scene(item):
        i, scene = item
        variant = variants[i - 1]
        label = f" [{scene['media']}]" if scene.get("media") else ""
        print(f"==> Cảnh {i}/{n_scenes}: {scene['heading']}{label}", flush=True)
        if use_remotion:
            return build_scene_remotion(scene, i, public, speak, args.aspect, args.text_mode, media_dir, variant)
        return build_scene(scene, i, work, speak, args.aspect, size, media_dir, args.text_mode, variant)

    # Các cảnh độc lập nhau nên dựng song song; map giữ đúng thứ tự cảnh để ghép video và phụ đề không lệch.
    workers = max(1, min(args.workers, n_scenes))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(run_scene, enumerate(script["scenes"], start=1)))
    lap("Giọng đọc, ảnh nền, ghép từng cảnh")

    # Remotion: chuyển cảnh chồng hai cảnh lên nhau nên mốc cảnh sau sớm hơn một khoảng bằng độ dài chuyển cảnh
    transition = (remotion_render.transition_seconds(args.transition, args.transition_seconds,
                                                     [total for _, total, _ in results])
                  if use_remotion else 0.0)
    parts, srt_entries, offset = [], [], 0.0
    for n, (part, total, subs) in enumerate(results):
        if use_remotion and transition and n < len(results) - 1:
            # Phụ đề cảnh cũ tắt trước khi chuyển cảnh bắt đầu, khỏi chồng lên phụ đề cảnh mới (video và .srt cùng cắt)
            limit = remotion_render.scene_seconds(total) - transition
            subs = [(t, s, min(e, limit)) for t, s, e in subs]
            for c in part["captions"]:
                c["end"] = min(c["end"], limit)
        parts.append(part)   # ffmpeg: file đoạn video; remotion: mô tả cảnh
        srt_entries += [(text, offset + s, offset + e) for text, s, e in subs]
        offset += remotion_render.scene_step(total, transition) if use_remotion else total

    # 3. Ghép video (+ file phụ đề .srt để đăng YouTube/Facebook nếu muốn)
    final = out_dir / f"{name}.mp4"
    if use_remotion:
        print("==> Remotion đang dựng video", flush=True)
        props = remotion_render.write_props(parts, size, work / "props.json",
                                            (args.transition, transition), args.caption_style,
                                            args.camera, args.polish != "off", args.polish == "leak")
        remotion_render.render(props, public, final, args.remotion_concurrency)
    else:
        concat_segments(parts, str(final))
    lap("Dựng và ghép video cuối")
    if music:
        print("==> Đang trộn nhạc nền", flush=True)
        mixed = out_dir / f"{name}.mixed.mp4"
        try:
            mix_music(str(final), str(music), str(mixed), volume=max(0.0, min(args.music_volume, 1.0)))
            mixed.replace(final)
        except Exception as exc:
            mixed.unlink(missing_ok=True)
            print(f"[nhạc] Không trộn được nhạc: {exc}")
            warn("Không trộn được nhạc nền",
                 "File nhạc có thể bị hỏng hoặc định dạng lạ. Video vẫn xong nhưng không có nhạc nền.")
    if music:
        lap("Trộn nhạc nền")
    if args.text_mode == "sub" and srt_entries:
        write_srt(srt_entries, str(out_dir / f"{name}.srt"))
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(media_dir, ignore_errors=True)
    shutil.rmtree(music_dir, ignore_errors=True)
    write_report(out_dir / "timings.md")
    print(f"==> Xong: {final}")


def main():
    try:
        run()
    except Exception as exc:   # SystemExit (argparse) và Ctrl+C không bị bắt ở đây
        report_fatal(exc)
        traceback.print_exc()   # vẫn giữ log kỹ thuật đầy đủ bên dưới lời nhắn dễ hiểu
        sys.exit(1)


if __name__ == "__main__":
    main()
