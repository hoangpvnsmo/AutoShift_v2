"""A fresh clone must explain missing frontend assets while keeping the API usable."""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient

from autoshift_web.api import create_app


@pytest.mark.parametrize("empty_dist", [False, True])
def test_missing_frontend_explains_setup_instead_of_404(tmp_path, monkeypatch, empty_dist):
    monkeypatch.setattr("autoshift_web.api.ROOT", tmp_path)
    if empty_dist:
        (tmp_path / "frontend/dist").mkdir(parents=True)
    app = create_app(tmp_path / "web.sqlite3", bootstrap=False, run_workers=False)
    with TestClient(app) as client:
        response = client.get("/")
        assert response.status_code == 503
        assert "python setup_web.py" in response.text
        assert "python run_web.py" in response.text
        assert "text/html" in response.headers["content-type"]
        assert client.get("/api/health").json()["status"] == "ok"
        assert client.get("/api/auth/state").json()["setup_required"]


def test_built_frontend_serves_login_and_static_assets(tmp_path, monkeypatch):
    monkeypatch.setattr("autoshift_web.api.ROOT", tmp_path)
    dist = tmp_path / "frontend/dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text('<div id="app">AutoShift</div>', encoding="utf-8")
    (dist / "assets/app.js").write_text("console.log('AutoShift')", encoding="utf-8")
    app = create_app(tmp_path / "web.sqlite3", bootstrap=False, run_workers=False)
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        assert 'id="app"' in client.get("/").text
        assert client.get("/assets/app.js").status_code == 200
        assert client.get("/api/health").json()["status"] == "ok"
