import pytest

from app.config import _secret


def test_index_page_is_served_with_csp(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "CampusFlow" in response.text
    csp = response.headers["content-security-policy"]
    assert "script-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert response.headers["x-frame-options"] == "DENY"


def test_static_assets_are_served(client):
    script = client.get("/static/app.js")
    assert script.status_code == 200
    assert "javascript" in script.headers["content-type"]
    assert client.get("/static/styles.css").status_code == 200


def test_static_path_traversal_is_blocked(client):
    assert client.get("/static/../config.py").status_code in {404, 400}
    assert client.get("/static/%2e%2e/config.py").status_code in {404, 400}


def test_api_responses_are_not_cacheable_and_have_no_page_csp(client):
    response = client.get("/health")
    assert response.headers["cache-control"] == "no-store"
    assert "content-security-policy" not in response.headers


def test_app_script_never_writes_html_from_data():
    from pathlib import Path

    source = (Path(__file__).parent.parent / "app" / "static" / "app.js").read_text()
    assert "innerHTML" not in source
    assert "outerHTML" not in source
    assert "document.write" not in source
    assert "eval(" not in source


def test_production_requires_a_secret_key(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(RuntimeError):
        _secret()
    monkeypatch.setenv("SECRET_KEY", "x" * 40)
    assert _secret() == "x" * 40
