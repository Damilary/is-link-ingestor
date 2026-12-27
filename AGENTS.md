# AGENTS.md - Link Ingestor

Project instructions for AI coding agents working on `is-link-ingestor`.

## Architecture

- Application factory: `create_app(settings=None)` in `src/link_ingestor/app.py`.
- Data models, URL validation, deduplication, CSV export, and thread-safe in-memory buffer: `src/link_ingestor/models.py`.
- Static dashboard: `src/link_ingestor/static/` (`index.html`, `app.js`, `styles.css`). No frontend build step is required.
- Operational skill: `.agents/skills/link-ingestion-ops/SKILL.md`.

## Security invariants

1. **XSS-safe static DOM:** Always use `textContent` and `createElement` in `src/link_ingestor/static/app.js`. Never use `innerHTML`, `outerHTML`, `insertAdjacentHTML`, or inline event handlers.
2. **Strict CSP and security headers:** Preserve `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy` in `add_security_headers`.
3. **No wildcard CORS:** Parse `ALLOWED_ORIGINS` strictly and ignore `*`. Keep `allow_credentials=False`.
4. **Constant-time API key check:** When `INGEST_API_KEY` is set, protect all data, upload, manual, delete, and CSV export routes via `require_api_key` using `hmac.compare_digest`. Keep `/`, `/static/*`, `/health`, and `/api/config` public so the UI can load and prompt for a tab-scoped key.
5. **Safe CSV exports:** Keep spreadsheet formula prefix escaping in `csv_from_items`.
6. **URL validation:** Only accept `http` and `https` URLs. Enforce `max_items_per_ingest` and `max_upload_bytes` limits.

## Dependencies

- Keep runtime dependencies pinned identically in `requirements.txt` and `pyproject.toml`.
- Keep dev dependencies (`pytest`, `httpx`) pinned in `pyproject.toml` under `[project.optional-dependencies].dev`.
- Target Python 3.11+.

## Verification

Run the test suite before finishing any change:

```sh
pytest
```

Also verify no secrets, API keys, or local machine paths are added to tracked files.
