"""Contract tests for Link Ingestor FastAPI service and dashboard assets."""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

from link_ingestor.app import create_app
from link_ingestor.models import Settings, normalize_url, sanitize_csv_cell


def make_client(**overrides) -> TestClient:
    settings = Settings(**overrides)
    return TestClient(create_app(settings))


def sample_payload(items=None, **extra):
    base = {
        "source": "browser-userscript",
        "page": "https://example.org/feed",
        "platform": "x",
        "startDate": "2026-01-01",
        "endDate": "2026-02-13",
        "items": items
        if items is not None
        else [
            {
                "platform": "X",
                "dateISO": "2026-01-12T10:30:00Z",
                "url": "https://X.COM/example/status/1#fragment",
                "text": "First post\nwith newline",
            },
            {
                "platform": "instagram",
                "dateISO": "2026-01-19T14:15:00Z",
                "url": "https://www.instagram.com:443/p/EXAMPLE001/",
                "text": "Second post",
            },
        ],
    }
    base.update(extra)
    return base


def test_health_and_config_defaults():
    client = make_client()
    health = client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["ok"] is True
    assert body["service"] == "Link Ingestor"
    assert body["time_utc"].endswith("Z")
    parsed = datetime.fromisoformat(body["time_utc"].replace("Z", "+00:00"))
    assert parsed.tzinfo is not None

    cfg = client.get("/api/config")
    assert cfg.status_code == 200
    assert cfg.json()["app_title"] == "Link Ingestor"
    assert cfg.json()["auth_required"] is False
    assert cfg.json()["max_ingests"] == 50


def test_app_title_override_and_xss_escaping():
    malicious_title = '<script>alert("xss")</script> Team Links'
    client = make_client(app_title=malicious_title)

    res = client.get("/")
    assert res.status_code == 200
    assert "<script>alert" not in res.text
    assert "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt; Team Links" in res.text
    assert "InsideSuccess" not in res.text
    assert "Content-Security-Policy" in res.headers
    assert "default-src 'self'" in res.headers["Content-Security-Policy"]
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "DENY"


def test_static_frontend_has_no_unsafe_dom_sinks():
    static_dir = Path(__file__).resolve().parents[1] / "src" / "link_ingestor" / "static"
    js_text = (static_dir / "app.js").read_text(encoding="utf-8")
    html_text = (static_dir / "index.html").read_text(encoding="utf-8")

    for forbidden in ("innerHTML", "outerHTML", "document.write", "eval(", "new Function"):
        assert forbidden not in js_text
    assert "<script>" not in html_text
    assert "style=" not in html_text
    assert "InsideSuccess" not in html_text
    assert "InsideSuccess" not in js_text


def test_public_docs_exclude_client_specific_names():
    repo_root = Path(__file__).resolve().parents[1]
    public_docs = [repo_root / "README.md"]
    docs_dir = repo_root / "docs"
    if docs_dir.is_dir():
        public_docs.extend(
            path
            for path in sorted(docs_dir.rglob("*"))
            if path.is_file() and path.suffix.lower() in {".md", ".rst", ".txt"}
        )

    for doc_path in public_docs:
        content = doc_path.read_text(encoding="utf-8")
        for forbidden in ("InsideSuccess", "Inside Success"):
            assert forbidden not in content, (
                f"{doc_path.relative_to(repo_root)} contains a client-specific reference"
            )


def test_ingest_deduplicates_and_normalizes_urls():
    client = make_client()
    payload = sample_payload(
        items=[
            {
                "platform": "X",
                "dateISO": "2026-01-12T10:30:00Z",
                "url": "https://X.COM:443/example/status/1#top",
                "text": "Original caption",
            },
            {
                "platform": "x",
                "dateISO": "2026-01-12T10:31:00Z",
                "url": "https://x.com/example/status/1",
                "text": "Duplicate entry",
            },
            {
                "platform": "web",
                "dateISO": "2026-01-15T08:00:00Z",
                "url": "http://example.org:80/post?id=7",
                "text": "Keep query param",
            },
        ]
    )

    res = client.post("/ingest", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["count"] == 2
    assert data["duplicate_count"] == 1

    listed = client.get("/api/ingests").json()
    assert listed["count"] == 1
    assert listed["total_links"] == 2
    assert listed["total_duplicates"] == 1
    stored_items = listed["ingests"][0]["items"]
    assert stored_items[0]["url"] == "https://x.com/example/status/1"
    assert stored_items[0]["platform"] == "x"
    assert stored_items[1]["url"] == "http://example.org/post?id=7"


def test_ingest_rejects_javascript_urls_and_respects_item_limit():
    client = make_client(max_items_per_ingest=2)

    bad = sample_payload(
        items=[{"platform": "web", "url": "javascript:alert(1)", "text": "bad"}]
    )
    assert client.post("/ingest", json=bad).status_code == 422

    too_many = sample_payload(
        items=[
            {"platform": "web", "url": f"https://example.org/{i}", "text": ""}
            for i in range(3)
        ]
    )
    assert client.post("/ingest", json=too_many).status_code == 413


def test_buffer_capacity_rolls_off_oldest_batches():
    client = make_client(max_ingests=2)
    ids = []
    for idx in range(3):
        res = client.post(
            "/ingest",
            json=sample_payload(
                items=[{"platform": "web", "url": f"https://example.org/p{idx}", "text": str(idx)}]
            ),
        )
        assert res.status_code == 200
        ids.append(res.json()["id"])

    listed = client.get("/api/ingests").json()
    assert listed["count"] == 2
    assert [r["id"] for r in listed["ingests"]] == [ids[2], ids[1]]


def test_csv_exports_and_formula_injection_protection():
    client = make_client()
    client.post(
        "/ingest",
        json=sample_payload(
            items=[
                {
                    "platform": "x",
                    "dateISO": "2026-02-01T00:00:00Z",
                    "url": "https://x.com/example/status/10",
                    "text": "=cmd|' /C calc'!A0\nline2",
                },
                {
                    "platform": "tiktok",
                    "dateISO": "2026-02-02T00:00:00Z",
                    "url": "https://www.tiktok.com/@example/video/20",
                    "text": "+SUM(A1:A2)",
                },
            ]
        ),
    )

    latest = client.get("/download/latest.csv")
    assert latest.status_code == 200
    assert "text/csv" in latest.headers["content-type"]
    rows = list(csv.reader(io.StringIO(latest.text)))
    assert rows[0] == ["platform", "dateISO", "url", "text"]
    assert rows[1][3].startswith("'=cmd|")
    assert "\n" not in rows[1][3]
    assert rows[2][3] == "'+SUM(A1:A2)"

    batch_id = client.get("/api/ingests").json()["ingests"][0]["id"]
    batch_csv = client.get(f"/download/{batch_id}.csv")
    assert batch_csv.status_code == 200
    assert len(list(csv.reader(io.StringIO(batch_csv.text)))) == 3

    all_csv = client.get("/download/all.csv")
    assert all_csv.status_code == 200
    all_rows = list(csv.reader(io.StringIO(all_csv.text)))
    assert all_rows[0] == ["batch_id", "received_at", "source", "platform", "dateISO", "url", "text"]
    assert len(all_rows) == 3

    assert sanitize_csv_cell("@SUM(1,2)") == "'@SUM(1,2)"
    assert normalize_url("HTTPS://Example.COM:443/path#sec") == "https://example.com/path"


def test_upload_json_handles_valid_duplicate_and_invalid_entries():
    client = make_client()
    export_obj = {
        "exportedAt": "2026-02-13T12:00:00Z",
        "sourcePlatform": "instagram",
        "page": "https://www.instagram.com/example/",
        "startDate": "2026-01-01",
        "endDate": "2026-02-13",
        "items": [
            {"url": "https://www.instagram.com/p/ABC123/", "text": "<b>hello</b>"},
            {"url": "https://www.instagram.com/p/ABC123/", "text": "dup"},
            {"url": "javascript:alert(1)", "text": "xss attempt"},
            "not-an-object",
        ],
    }

    res = client.post(
        "/upload",
        files={"file": ("export.json", json.dumps(export_obj), "application/json")},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["count"] == 1
    assert body["duplicate_count"] == 1
    assert body["skipped_invalid"] == 2

    bad_json = client.post(
        "/upload",
        files={"file": ("bad.json", b"{not json", "application/json")},
    )
    assert bad_json.status_code == 400


def test_manual_links_validation_and_delete_routes():
    client = make_client()
    res = client.post(
        "/manual",
        data={
            "platform": "instagram",
            "dateISO": "2026-02-13T12:00:00Z",
            "source": "ops-manual",
            "urls": "\n".join(
                [
                    "https://www.instagram.com/p/ONE/",
                    "https://www.instagram.com/p/ONE/",
                    "not-a-url",
                    "https://www.instagram.com/p/TWO/",
                ]
            ),
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["count"] == 2
    assert body["duplicate_count"] == 1
    assert body["skipped_invalid"] == 1

    batch_id = body["id"]
    assert client.delete(f"/api/ingests/{batch_id}").status_code == 200
    assert client.delete(f"/api/ingests/{batch_id}").status_code == 404

    only_bad = client.post(
        "/manual",
        data={"platform": "web", "urls": "javascript:alert(1)\nftp://example.org/file"},
    )
    assert only_bad.status_code == 400

    client.post("/ingest", json=sample_payload())
    cleared = client.delete("/api/ingests")
    assert cleared.status_code == 200
    assert cleared.json()["removed"] == 1


def test_cors_origins_configured_without_wildcard():
    client = make_client(allowed_origins=("https://app.example.org",))

    allowed = client.options(
        "/ingest",
        headers={
            "Origin": "https://app.example.org",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert allowed.headers.get("access-control-allow-origin") == "https://app.example.org"

    blocked = client.options(
        "/ingest",
        headers={
            "Origin": "https://evil.example.net",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert blocked.headers.get("access-control-allow-origin") is None


def test_env_ignores_wildcard_cors(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", "*, https://trusted.example.org/")
    monkeypatch.setenv("APP_TITLE", "Custom Ops Collector")
    cfg = Settings.from_env()
    assert cfg.app_title == "Custom Ops Collector"
    assert cfg.allowed_origins == ("https://trusted.example.org",)


def test_optional_api_key_protects_endpoints():
    client = make_client(ingest_api_key="test-secret-key")

    # Public shell and health stay reachable
    assert client.get("/health").status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/api/config").json()["auth_required"] is True

    # Missing or wrong key fails closed
    assert client.get("/api/ingests").status_code == 401
    assert client.post("/ingest", json=sample_payload()).status_code == 401
    assert client.get("/download/latest.csv").status_code == 401
    assert (
        client.get("/api/ingests", headers={"Authorization": "Bearer wrong-key"}).status_code
        == 401
    )

    # Bearer token and X-API-Key both work
    res = client.post(
        "/ingest",
        json=sample_payload(),
        headers={"Authorization": "Bearer test-secret-key"},
    )
    assert res.status_code == 200

    listed = client.get("/api/ingests", headers={"X-API-Key": "test-secret-key"})
    assert listed.status_code == 200
    assert listed.json()["count"] == 1

    csv_res = client.get(
        "/download/latest.csv", headers={"Authorization": "Bearer test-secret-key"}
    )
    assert csv_res.status_code == 200


def test_ingest_help_and_upload_size_limit():
    client = make_client(max_upload_bytes=1024)
    help_res = client.get("/ingest")
    assert help_res.status_code == 200
    assert "POST /ingest" in help_res.text

    oversized = b'{"items": []}' + (b" " * 2048)
    upload_res = client.post(
        "/upload",
        files={"file": ("big.json", oversized, "application/json")},
    )
    assert upload_res.status_code == 413
