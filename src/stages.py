"""Đo thời gian từng bước của một lần chạy để biết bước nào chậm.

Cách dùng: reset_laps() ở đầu, lap("tên bước") sau mỗi bước xong, write_report(đường dẫn) ở cuối.
Bảng được in ra log và ghi thành file Markdown để src.summary đưa lên trang tóm tắt của GitHub Actions.
"""
import time
from pathlib import Path

_laps: list[tuple[str, float]] = []
_last = time.monotonic()


def reset_laps() -> None:
    global _last
    _laps.clear()
    _last = time.monotonic()


def lap(name: str) -> None:
    """Ghi lại thời gian từ lần lap trước (hoặc từ lúc reset) tới giờ cho bước `name`."""
    global _last
    now = time.monotonic()
    _laps.append((name, now - _last))
    _last = now


def _fmt(seconds: float) -> str:
    return f"{seconds:.0f} giây" if seconds < 90 else f"{seconds / 60:.1f} phút"


def write_report(path: Path) -> None:
    if not _laps:
        return
    total = sum(sec for _, sec in _laps)
    rows = [f"| {name} | {_fmt(sec)} |" for name, sec in _laps]
    table = "\n".join(["| Bước | Thời gian |", "|---|---|", *rows, f"| **Tổng bước tạo video** | **{_fmt(total)}** |"])
    print("==> Thời gian từng bước:\n" + table, flush=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(table + "\n", encoding="utf-8")
