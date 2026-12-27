---
name: link-ingestion-ops
description: Run, configure, extend, test, and deploy is-link-ingestor safely with strict security defaults, XSS-safe DOM updates, and CSV export verification.
---

# Link Ingestion Ops

Use this skill when working on `is-link-ingestor` (FastAPI link collection service and static dashboard).

## 1. Local startup

Requires Python 3.11+.

```sh
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
PYTHONPATH=src uvicorn link_ingestor.app:app --reload --port 8080
```

On Windows PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:PYTHONPATH = "src"
uvicorn link_ingestor.app:app --reload --port 8080
```

Verify the server is healthy:

```sh
curl http://127.0.0.1:8080/health
curl http://127.0.0.1:8080/api/config
```

## 2. Environment configuration

| Variable | Default | Notes |
| --- | --- | --- |
| `APP_TITLE` | `Link Ingestor` | Escaped with `html.escape(..., quote=True)` before rendering into `index.html`. |
| `ALLOWED_ORIGINS` | `http://localhost:8080,http://127.0.0.1:8080` | Comma-separated origin allowlist. Wildcards (`*`) are ignored. |
| `INGEST_API_KEY` | empty | Optional secret protecting `/ingest`, `/upload`, `/manual`, `/api/ingests*`, and `/download/*`. Accepts `Authorization: Bearer <key>` or `X-API-Key: <key>`. |
| `MAX_INGESTS` | `50` | Clamped to `1..1000` in-memory batches. |
| `MAX_ITEMS_PER_INGEST` | `5000` | Rejects oversized batches with HTTP 413. |
| `MAX_UPLOAD_BYTES` | `5242880` | Rejects oversized uploads with HTTP 413 (5 MB default). |

Never commit real `INGEST_API_KEY` values or `.env` files.

## 3. Extending safely

- **Routes:** Add endpoints inside `create_app()` in `src/link_ingestor/app.py`. Attach `dependencies=[Depends(require_api_key)]` to any endpoint that reads, writes, exports, or deletes ingested data.
- **Validation and storage:** Keep URL validation (`http`/`https` only), normalization, deduplication, and CSV formula escaping in `src/link_ingestor/models.py`. If durable storage is requested, replace `IngestStore` behind its existing method interface (`add_batch`, `list_records`, `get_record`, `delete_record`, `clear`, `stats`, `latest_items`, `all_items_flat`).
- **Dashboard UI:** Edit `src/link_ingestor/static/app.js` using safe DOM APIs (`document.createElement`, `textContent`, `replaceChildren`). Do not introduce `innerHTML`, inline `<script>` tags, or external CDN scripts that violate the CSP header.
- **Dependencies:** Update versions identically in both `requirements.txt` and `pyproject.toml`.

## 4. Testing and verification

```sh
pip install -e ".[dev]"
pytest
```

Test coverage expectations when modifying behavior:
- Ingestion paths (`POST /ingest`, `POST /upload`, `POST /manual`) and invalid input rejection.
- Deduplication and URL normalization.
- Auth enforcement (HTTP 401 without key, HTTP 200 with Bearer or `X-API-Key` when `INGEST_API_KEY` is set).
- Security headers (`Content-Security-Policy`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`).
- CSV export escaping for cells starting with `=`, `+`, `-`, or `@`.

## 5. Container deployment

```sh
docker build -t link-ingestor:local .
docker run --rm -p 8080:8080 \
  -e APP_TITLE="Link Ingestor" \
  -e ALLOWED_ORIGINS="https://your-domain.example" \
  -e INGEST_API_KEY="replace-with-a-strong-random-key" \
  link-ingestor:local
```

The container runs as a non-root user and binds to `$PORT` (default `8080`), ready for Cloud Run or similar managed platforms. Because `IngestStore` is process-local memory, avoid multi-instance horizontal scaling unless you swap in shared persistent storage.
