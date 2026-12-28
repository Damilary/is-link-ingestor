# Link Ingestor

A lightweight FastAPI service and web dashboard for collecting social and web links from browser scripts, JSON uploads, or manual paste batches, deduplicating URLs, and exporting clean CSV files.

It runs locally or inside a container with a bounded in-memory buffer and optional API key protection.

## Origin story

In February 2026, Inside Success digital operations needed to pull post links published between January 1 and February 13 across twelve regional social accounts on X, Instagram, Facebook, and TikTok (NG, UK, and GH channels). Gathering those links manually across single-page feeds was slow and easy to miss entries.

To solve the immediate reporting task and build reusable tooling, I paired a browser userscript (OrangeMonkey) that collected post links and captions while scrolling with a small FastAPI receiver deployed on Cloud Run (`link-ingestor`). This v2 release generalizes the service into a configurable utility with a rebuilt dashboard, stricter security defaults, automated tests, and container packaging.

## Quick start

Requires Python 3.11+. Clone and run locally:

```sh
git clone https://github.com/Damilary/link-ingestor.git
cd link-ingestor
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

Open `http://127.0.0.1:8080` to use the web dashboard. Load the built-in sample payload or post `examples/sample-payload.json`:

```sh
curl -X POST http://127.0.0.1:8080/ingest \
  -H "Content-Type: application/json" \
  -d @examples/sample-payload.json
```

## Features

- Responsive web dashboard built with plain HTML, CSS, and JavaScript using safe DOM APIs (`textContent` and `createElement`, no `innerHTML`).
- Three ingestion paths: JSON API (`POST /ingest`), file upload (`POST /upload`), and multi-line manual URL entry (`POST /manual`).
- URL validation (HTTP and HTTPS only) and per-batch deduplication with normalized scheme, host, default port, and fragment handling.
- Live search and platform filtering across all stored links and ingest batches.
- CSV export for the latest batch, a single batch ID, or every stored batch combined, with spreadsheet formula prefix escaping.
- Configurable app title via `APP_TITLE`, strict CORS via `ALLOWED_ORIGINS`, and optional API key gating via `INGEST_API_KEY`.
- Strict Content Security Policy and standard security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`).

## Configuration

Copy `.env.example` or set these environment variables directly:

| Variable | Default | Purpose |
| --- | --- | --- |
| `APP_TITLE` | `Link Ingestor` | Display title shown in the UI header, HTML title, and OpenAPI schema. |
| `ALLOWED_ORIGINS` | `http://localhost:8080,http://127.0.0.1:8080` | Comma-separated origins allowed for CORS. Wildcards (`*`) are ignored. |
| `INGEST_API_KEY` | empty | Optional secret key protecting API reads, writes, exports, and deletes via `Authorization: Bearer <key>` or `X-API-Key: <key>`. Leave blank for local development. |
| `MAX_INGESTS` | `50` | Maximum number of recent batches held in memory (clamped to `1..1000`). |
| `MAX_ITEMS_PER_INGEST` | `5000` | Maximum number of items accepted in one batch. |
| `MAX_UPLOAD_BYTES` | `5242880` | Maximum upload size in bytes for `/upload` (5 MB default). |

When `INGEST_API_KEY` is set, `/`, `/static/*`, `/health`, and `/api/config` stay public so the dashboard can load and prompt for a session key stored in `sessionStorage` for that browser tab only. All other endpoints return HTTP 401 without a matching key.

## API endpoints

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/` | Web dashboard. |
| `GET` | `/health` | Service status and current UTC timestamp. |
| `GET` | `/api/config` | Public runtime metadata (`app_title`, limits, `auth_required`). |
| `GET` | `/ingest` | Plain-text usage hint for browser visits. |
| `POST` | `/ingest` | Ingest a JSON payload matching `examples/sample-payload.json`. |
| `POST` | `/upload` | Upload a JSON file (supports userscript export format). |
| `POST` | `/manual` | Submit form data (`platform`, optional `dateISO`, `source`, newline-delimited `urls`). |
| `GET` | `/api/ingests` | List stored batches and summary counters. |
| `DELETE` | `/api/ingests/{id}` | Delete a single stored batch. |
| `DELETE` | `/api/ingests` | Clear all stored batches. |
| `GET` | `/download/latest.csv` | Export the most recent batch as CSV. |
| `GET` | `/download/{id}.csv` | Export one batch as CSV. |
| `GET` | `/download/all.csv` | Export every stored batch combined with batch metadata columns. |

## Docker

```sh
docker build -t link-ingestor:local .
docker run --rm -p 8080:8080 \
  -e APP_TITLE="Link Ingestor" \
  -e ALLOWED_ORIGINS="http://localhost:8080" \
  -e INGEST_API_KEY="replace-with-a-strong-random-key" \
  link-ingestor:local
```

The container runs as a non-root user and honors the `PORT` environment variable (default `8080`), which matches Cloud Run and similar managed platforms.

## Storage note

Records live in a thread-safe in-memory ring buffer scoped to a single process. Restarting the server or scaling across multiple container instances resets or splits the stored list. If you need durable shared storage, swap `IngestStore` in `src/link_ingestor/models.py` for SQLite, Postgres, or Firestore.

## Tests

```sh
pip install -e ".[dev]"
pytest
```

## Author and license

Built by Abdulrahman Damilare Jimoh. Licensed under Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
