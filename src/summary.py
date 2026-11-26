"""Tóm tắt kết quả cho trang chạy GitHub Actions: in Markdown ra stdout.

Workflow gọi: python -m src.summary >> "$GITHUB_STEP_SUMMARY"
Đọc DOWNLOAD_URL và RELEASE_URL từ biến môi trường (có khi Release đã tạo xong, không có khi dùng Artifacts dự phòng).
"""
import glob
import json
import os
from pathlib import Path


def main(out_dir: str = "output") -> None:
    download, release = os.environ.get("DOWNLOAD_URL"), os.environ.get("RELEASE_URL")
    warnings = Path(out_dir) / "warnings.md"

    for path in glob.glob(f"{out_dir}/*.script.json"):
        script = json.load(open(path, encoding="utf-8"))
        print(f"## Video xong: {script['title']}\n")
        if download:
            print(f"### [⬇️ Tải video (.mp4)]({download})\n")
            print("Bấm link trên là tải thẳng, không cần giải nén (phụ đề đã gắn sẵn trong video). "
                  f"File phụ đề `.srt` để đăng YouTube/Facebook nằm ở [trang Release]({release}).\n")
        else:
            print("**Cách tải:** kéo xuống cuối trang này, mục **Artifacts**, bấm vào `video`. "
                  "Tải về rồi giải nén là có file .mp4 (phụ đề đã gắn sẵn trong video) "
                  "và file .srt dùng khi đăng YouTube/Facebook.\n")
        if warnings.exists():
            print("### Lưu ý\n")
            print(warnings.read_text(encoding="utf-8"))
        timings = Path(out_dir) / "timings.md"
        if timings.exists():
            print("### Thời gian từng bước\n")
            print(timings.read_text(encoding="utf-8"))
        if script.get("reference_analysis"):
            from .reference import to_markdown
            print("### Phân tích video tham khảo\n")
            print("AI đã xem video tham khảo và rút ra những điều dưới đây để viết kịch bản. "
                  "Đọc qua để kiểm tra AI có hiểu đúng không.\n")
            print(to_markdown(script["reference_analysis"]) + "\n")
        print("### Kịch bản\n")
        for i, scene in enumerate(script["scenes"], 1):
            media = f" (media: `{scene['media']}`)" if scene.get("media") else ""
            print(f"{i}. **{scene['heading']}**{media}: {scene['narration']}")


if __name__ == "__main__":
    main()
