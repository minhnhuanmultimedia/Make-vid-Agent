import json

from src import remotion_render as rr
from src.build_video import FPS, PAD


def test_transition_frames_none_or_single_scene():
    assert rr.transition_frames("none", 0.3, [5.0, 5.0]) == 0
    assert rr.transition_frames("fade", 0.3, [5.0]) == 0


def test_transition_frames_clamped_to_pad_and_minimum():
    assert rr.transition_frames("fade", 0.3, [5.0, 5.0]) == round(0.3 * FPS)
    assert rr.transition_frames("fade", 5.0, [5.0, 5.0]) == round(PAD * FPS)    # không dài hơn khoảng lặng cuối
    assert rr.transition_frames("fade", 0.0, [5.0, 5.0]) == round(0.1 * FPS)    # tối thiểu 0,1 giây


def test_transition_frames_not_longer_than_half_of_shortest_scene():
    # cảnh ngắn nhất 0,4 giây = 12 khung -> chuyển cảnh tối đa 6 khung
    assert rr.transition_frames("fade", 0.5, [5.0, 0.4]) == 6


def test_scene_step_matches_frames():
    frames = rr.transition_frames("fade", 0.3, [5.0, 5.0])
    seconds = rr.transition_seconds("fade", 0.3, [5.0, 5.0])
    assert seconds == frames / FPS
    assert rr.scene_step(5.0, seconds) == rr.scene_seconds(5.0) - seconds


def test_write_props_includes_frames(tmp_path):
    out = rr.write_props([], (1920, 1080), tmp_path / "props.json", ("fade", 0.3))
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["transition"] == {"type": "fade", "seconds": 0.3, "frames": round(0.3 * FPS)}
    assert data["fps"] == FPS
