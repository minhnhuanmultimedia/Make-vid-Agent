import pytest
from PIL import Image

from src import media, visuals


def test_query_variants_counts_repeats_case_insensitively():
    assert visuals.query_variants(["Sunset beach", "city", "sunset  beach", "SUNSET BEACH", "city"]) == [0, 0, 1, 2, 1]
    assert visuals.query_variants([]) == []


def test_render_slide_gradient_has_requested_size(tmp_path, monkeypatch):
    monkeypatch.delenv("PEXELS_API_KEY", raising=False)
    out = tmp_path / "s.png"
    visuals.render_slide("", "anything", 1, str(out), "9:16")
    with Image.open(out) as img:
        assert img.size == visuals.SIZES["9:16"]


def test_render_overlay_is_cropped_transparent_png(tmp_path):
    path, x, y = visuals.render_overlay("Xin chào các bạn", str(tmp_path / "c.png"), "16:9")
    with Image.open(path) as img:
        assert img.mode == "RGBA"
        assert img.width < visuals.SIZES["16:9"][0] and img.height < visuals.SIZES["16:9"][1]
    assert x > 0 and y > 0


def test_pexels_picks_photo_by_variant(monkeypatch):
    monkeypatch.setenv("PEXELS_API_KEY", "k")
    picked = []

    class R:
        def __init__(self, data=None, content=b""):
            self._d, self.content = data, content

        def raise_for_status(self):
            pass

        def json(self):
            return self._d

    def fake_get(url, **kw):
        if "api.pexels.com" in url:
            assert kw["params"]["per_page"] == 8
            return R({"photos": [{"src": {"large2x": f"https://img/{i}.jpg"}} for i in range(3)]})
        picked.append(url)
        import io
        buf = io.BytesIO()
        Image.new("RGB", (4, 4)).save(buf, "PNG")
        return R(content=buf.getvalue())

    monkeypatch.setattr(visuals.requests, "get", fake_get)
    for variant in (0, 1, 4):
        assert visuals._fetch_pexels("beach", (100, 100), variant) is not None
    assert picked == ["https://img/0.jpg", "https://img/1.jpg", "https://img/1.jpg"]   # 4 % 3 = 1


def test_parse_urls():
    assert media.parse_urls("https://a.com/x.jpg, http://b.com/y.png\nftp://no  text") == [
        "https://a.com/x.jpg", "http://b.com/y.png"]
    assert media.parse_urls("") == []


def test_kind_of_and_scan(tmp_path):
    for name in ("a.JPG", "b.mp4", "c.txt", ".hidden/d.png", "sub/e.webp"):
        f = tmp_path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x")
    found = media.rel_names(media.scan(tmp_path), tmp_path)
    assert found == ["a.JPG", "b.mp4", "sub/e.webp"]
    assert media.kind_of("x.mov") == "video" and media.kind_of("x.doc") is None


class _Stream:
    def __init__(self, headers, chunks):
        self.headers, self._chunks = headers, chunks
        self.url = "https://example.com/big.jpg"

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        yield from self._chunks


def test_download_rejects_declared_oversize(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "MAX_DOWNLOAD_MB", 1)
    monkeypatch.setattr(media.requests, "get",
                        lambda *a, **k: _Stream({"Content-Length": str(5 * 1024 * 1024)}, [b"x"]))
    with pytest.raises(ValueError, match="quá lớn"):
        media.download_http("https://example.com/big.jpg", tmp_path, 1)
    assert list(tmp_path.iterdir()) == []


def test_download_stops_when_stream_exceeds_limit_and_cleans_up(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "MAX_DOWNLOAD_MB", 1)
    chunks = [b"x" * (600 * 1024)] * 3
    monkeypatch.setattr(media.requests, "get", lambda *a, **k: _Stream({}, chunks))
    with pytest.raises(ValueError, match="quá lớn"):
        media.download_http("https://example.com/big.jpg", tmp_path, 1)
    assert list(tmp_path.iterdir()) == []


def test_download_small_file_ok(tmp_path, monkeypatch):
    monkeypatch.setattr(media.requests, "get", lambda *a, **k: _Stream({}, [b"abc"]))
    path = media.download_http("https://example.com/big.jpg", tmp_path, 1)
    assert path.read_bytes() == b"abc" and path.name == "big.jpg"
