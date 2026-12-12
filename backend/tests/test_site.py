"""One process serves the frontend and the API (site.py), photos on disk (LocalStorage)."""
import pytest
from werkzeug.test import Client

from ashito import storage
from ashito.site import create_site


@pytest.fixture
def site(app, tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html>app</html>")
    (tmp_path / "sw.js").write_text("// worker")
    (tmp_path / "assets" / "index-abc123.js").write_text("console.log(1)")
    return Client(create_site(app, str(tmp_path)))


def test_api_is_under_api(site):
    res = site.get("/api/health")
    assert res.status_code == 200
    assert res.get_json()["status"] == "ok"


def test_root_and_unknown_pages_get_index_html(site):
    for path in ("/", "/trips/some-id"):
        res = site.get(path)
        assert res.status_code == 200
        assert b"app" in res.data
        assert "no-cache" in res.headers["Cache-Control"] or "max-age=0" in res.headers["Cache-Control"]


def test_hashed_assets_are_cached_forever_and_the_rest_revalidated(site):
    assert "immutable" in site.get("/assets/index-abc123.js").headers["Cache-Control"]
    assert "max-age=0" in site.get("/sw.js").headers["Cache-Control"]


def test_security_headers_on_pages_files_and_api(site):
    for path in ("/", "/trips/x", "/assets/index-abc123.js", "/api/health", "/api/nope"):
        h = site.get(path).headers
        assert "script-src 'self';" in h["Content-Security-Policy"], path
        assert "frame-ancestors 'none'" in h["Content-Security-Policy"]
        assert h["X-Content-Type-Options"] == "nosniff"
        assert h["X-Frame-Options"] == "DENY"
        assert h.get_all("X-Content-Type-Options") == ["nosniff"]  # never doubled


def test_offline_helper_may_fetch_tiles_and_photos(site):
    """The service worker downloads map tiles and Wikimedia photos itself (to
    keep them for offline), so they must be allowed connections, not only
    images: else they stay blank behind HTTPS, where the worker runs."""
    for path in ("/", "/sw.js"):
        connect = next(d for d in site.get(path).headers["Content-Security-Policy"].split("; ")
                       if d.startswith("connect-src"))
        for host in ("https://tile.openstreetmap.org", "https://*.wikimedia.org", "https://tiles.openfreemap.org"):
            assert host in connect.split(), (path, host)


def test_only_the_map_worker_may_eval(site):
    """MapLibre's worker runs the right-to-left text plugin with eval();
    that one file gets it, no page does."""
    worker = site.get("/assets/maplibre-gl-worker-AbC12_x.js").headers["Content-Security-Policy"]
    assert "script-src 'self' 'unsafe-eval' 'wasm-unsafe-eval';" in worker
    others = ("/", "/assets/index-abc123.js", "/assets/maplibre-gl-worker-x.js.map",
              "/x/assets/maplibre-gl-worker-a.js")
    for path in others:
        assert "unsafe-eval" not in site.get(path).headers["Content-Security-Policy"], path


def test_unknown_api_path_is_not_index_html(site):
    assert site.get("/api/nope").status_code == 404


def test_metrics_are_not_public(site):
    assert site.get("/api/metrics").status_code == 404


def test_local_storage_round_trip(tmp_path):
    s = storage.LocalStorage(tmp_path / "photos")
    s.put("photos/1/full.jpg", b"jpegdata", "image/jpeg")
    assert s.get("photos/1/full.jpg") == (b"jpegdata", "image/jpeg")
    s.delete("photos/1/full.jpg")
    with pytest.raises(KeyError):
        s.get("photos/1/full.jpg")
    assert not (tmp_path / "photos" / "photos" / "1").exists()  # empty folder removed
    s.delete("photos/1/full.jpg")  # deleting twice is fine


def test_local_storage_refuses_keys_outside_its_folder(tmp_path):
    s = storage.LocalStorage(tmp_path / "photos")
    with pytest.raises(ValueError):
        s.put("../escape.jpg", b"x", "image/jpeg")


def test_photos_dir_selects_local_storage(app, tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "_client", None)
    monkeypatch.setenv("PHOTOS_DIR", str(tmp_path))
    monkeypatch.setenv("S3_BUCKET", "ignored-when-photos-dir-is-set")
    assert isinstance(storage.get_storage(app), storage.LocalStorage)
    monkeypatch.setattr(storage, "_client", None)
