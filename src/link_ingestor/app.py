"""FastAPI application factory and HTTP routes for Link Ingestor."""

from __future__ import annotations

import hmac
import html
import json
import logging
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from .models import (
    IngestPayload,
    IngestStore,
    LinkItem,
    Settings,
    csv_from_items,
    deduplicate_items,
    now_utc_iso,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
logger = logging.getLogger("link_ingestor")

_CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "frame-ancestors 'none'"
)


def _extract_presented_key(request: Request) -> str:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    api_key_header = request.headers.get("X-API-Key", "")
    return api_key_header.strip()


def _log_ingest(record: dict[str, Any]) -> None:
    logger.info(
        json.dumps(
            {
                "event": "ingest",
                "id": record["id"],
                "source": record["source"],
                "platform": record["platform"],
                "count": record["count"],
                "duplicate_count": record["duplicate_count"],
                "skipped_invalid": record["skipped_invalid"],
                "received_at": record["received_at"],
            }
        )
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create a configured FastAPI application instance."""
    cfg = settings if settings is not None else Settings.from_env()
    store = IngestStore(max_ingests=cfg.max_ingests)

    application = FastAPI(title=cfg.app_title, version="2.0.0")
    application.state.settings = cfg
    application.state.store = store

    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.allowed_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "X-API-Key"],
    )

    @application.middleware("http")
    async def add_security_headers(request: Request, call_next: Any) -> Response:
        response: Response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if request.url.path == "/" or response.headers.get("content-type", "").startswith(
            "text/html"
        ):
            response.headers.setdefault("Content-Security-Policy", _CSP_HEADER)
        return response

    def require_api_key(request: Request) -> None:
        if not cfg.ingest_api_key:
            return
        presented = _extract_presented_key(request)
        if not presented or not hmac.compare_digest(presented, cfg.ingest_api_key):
            raise HTTPException(
                status_code=401,
                detail="Valid API key required via Authorization: Bearer or X-API-Key header.",
                headers={"WWW-Authenticate": "Bearer"},
            )

    if STATIC_DIR.is_dir():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @application.get("/", response_class=HTMLResponse)
    def home() -> HTMLResponse:
        template_path = STATIC_DIR / "index.html"
        raw_html = template_path.read_text(encoding="utf-8")
        safe_title = html.escape(cfg.app_title, quote=True)
        rendered = raw_html.replace("{{APP_TITLE}}", safe_title)
        return HTMLResponse(content=rendered)

    @application.get("/health")
    def health() -> dict[str, Any]:
        return {
            "ok": True,
            "service": cfg.app_title,
            "time_utc": now_utc_iso(),
        }

    @application.get("/api/config")
    def api_config() -> dict[str, Any]:
        return {
            "app_title": cfg.app_title,
            "max_ingests": cfg.max_ingests,
            "max_items_per_ingest": cfg.max_items_per_ingest,
            "max_upload_bytes": cfg.max_upload_bytes,
            "auth_required": bool(cfg.ingest_api_key),
            "time_utc": now_utc_iso(),
        }

    @application.get("/ingest", response_class=PlainTextResponse)
    def ingest_help() -> PlainTextResponse:
        return PlainTextResponse(
            "Link Ingestor API endpoint.\n\n"
            "Send POST /ingest with a JSON payload containing source, page, platform, "
            "startDate, endDate, and items.\n"
            "Open / in a browser for the web dashboard.\n"
        )

    @application.post("/ingest", dependencies=[Depends(require_api_key)])
    async def ingest(payload: IngestPayload) -> dict[str, Any]:
        if len(payload.items) > cfg.max_items_per_ingest:
            raise HTTPException(
                status_code=413,
                detail=f"Batch exceeds max_items_per_ingest ({cfg.max_items_per_ingest}).",
            )
        unique_items, duplicate_count = deduplicate_items(payload.items)
        record = store.add_batch(
            source=payload.source,
            page=payload.page,
            platform=payload.platform,
            start_date=payload.startDate,
            end_date=payload.endDate,
            items=unique_items,
            duplicate_count=duplicate_count,
            skipped_invalid=0,
        )
        _log_ingest(record)
        return {
            "status": "ok",
            "id": record["id"],
            "count": record["count"],
            "duplicate_count": record["duplicate_count"],
        }

    @application.get("/api/ingests", dependencies=[Depends(require_api_key)])
    def api_ingests() -> dict[str, Any]:
        records = store.list_records()
        stats = store.stats()
        return {
            "count": stats["batch_count"],
            "max": stats["max_ingests"],
            "total_links": stats["total_links"],
            "total_duplicates": stats["total_duplicates"],
            "ingests": records,
        }

    @application.delete("/api/ingests", dependencies=[Depends(require_api_key)])
    def clear_ingests() -> dict[str, Any]:
        removed = store.clear()
        return {"status": "ok", "removed": removed}

    @application.delete("/api/ingests/{ingest_id}", dependencies=[Depends(require_api_key)])
    def delete_ingest(ingest_id: str) -> dict[str, Any]:
        if not store.delete_record(ingest_id):
            raise HTTPException(status_code=404, detail="Ingest batch not found.")
        return {"status": "ok", "id": ingest_id}

    @application.get("/download/latest.csv", dependencies=[Depends(require_api_key)])
    def download_latest_csv() -> Response:
        csv_text = csv_from_items(store.latest_items())
        return Response(
            content=csv_text,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="latest.csv"'},
        )

    @application.get("/download/all.csv", dependencies=[Depends(require_api_key)])
    def download_all_csv() -> Response:
        csv_text = csv_from_items(store.all_items_flat(), include_batch_meta=True)
        return Response(
            content=csv_text,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="all-links.csv"'},
        )

    @application.get("/download/{ingest_id}.csv", dependencies=[Depends(require_api_key)])
    def download_batch_csv(ingest_id: str) -> Response:
        record = store.get_record(ingest_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Ingest batch not found.")
        csv_text = csv_from_items(record["items"])
        safe_id = "".join(ch for ch in ingest_id if ch.isalnum()) or "batch"
        return Response(
            content=csv_text,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="batch-{safe_id}.csv"'},
        )

    @application.post("/upload", dependencies=[Depends(require_api_key)])
    async def upload_json(file: UploadFile = File(...)) -> JSONResponse:
        raw = await file.read(cfg.max_upload_bytes + 1)
        if len(raw) > cfg.max_upload_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"File exceeds maximum size ({cfg.max_upload_bytes} bytes).",
            )
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid UTF-8 JSON file.") from exc

        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON root must be an object.")

        raw_items = payload.get("items", [])
        if not isinstance(raw_items, list):
            raise HTTPException(status_code=400, detail="Field 'items' must be a JSON array.")
        if len(raw_items) > cfg.max_items_per_ingest:
            raise HTTPException(
                status_code=413,
                detail=f"Batch exceeds max_items_per_ingest ({cfg.max_items_per_ingest}).",
            )

        platform = str(payload.get("platform") or payload.get("sourcePlatform") or "unknown").strip()
        platform = (platform or "unknown").lower()[:64]
        page = str(payload.get("page") or "uploaded-file").strip()[:1024]
        source = str(payload.get("source") or "upload").strip()[:128] or "upload"
        start_date = str(payload.get("startDate") or "").strip()[:64]
        end_date = str(payload.get("endDate") or "").strip()[:64]

        validated: list[LinkItem] = []
        skipped_invalid = 0
        for entry in raw_items:
            if not isinstance(entry, dict):
                skipped_invalid += 1
                continue
            candidate = {
                "platform": entry.get("platform") or platform,
                "dateISO": entry.get("dateISO", ""),
                "url": entry.get("url", ""),
                "text": entry.get("text", ""),
            }
            try:
                validated.append(LinkItem.model_validate(candidate))
            except ValidationError:
                skipped_invalid += 1

        unique_items, duplicate_count = deduplicate_items(validated)
        record = store.add_batch(
            source=source,
            page=page,
            platform=platform,
            start_date=start_date,
            end_date=end_date,
            items=unique_items,
            duplicate_count=duplicate_count,
            skipped_invalid=skipped_invalid,
        )
        _log_ingest(record)
        return JSONResponse(
            status_code=200,
            content={
                "status": "ok",
                "id": record["id"],
                "count": record["count"],
                "duplicate_count": record["duplicate_count"],
                "skipped_invalid": record["skipped_invalid"],
            },
        )

    @application.post("/manual", dependencies=[Depends(require_api_key)])
    async def manual_links(
        platform: str = Form(...),
        dateISO: str = Form(""),
        urls: str = Form(...),
        source: str = Form("manual"),
    ) -> JSONResponse:
        lines = [ln.strip() for ln in (urls or "").splitlines() if ln.strip()]
        if not lines:
            raise HTTPException(status_code=400, detail="Provide at least one URL.")
        if len(lines) > cfg.max_items_per_ingest:
            raise HTTPException(
                status_code=413,
                detail=f"Batch exceeds max_items_per_ingest ({cfg.max_items_per_ingest}).",
            )

        clean_platform = platform.strip().lower()[:64] or "unknown"
        clean_date = dateISO.strip()[:64]
        clean_source = source.strip()[:128] or "manual"

        validated: list[LinkItem] = []
        invalid_urls: list[str] = []
        for line in lines:
            try:
                validated.append(
                    LinkItem(platform=clean_platform, dateISO=clean_date, url=line, text="")
                )
            except ValidationError:
                invalid_urls.append(line)

        if not validated:
            raise HTTPException(
                status_code=400,
                detail="No valid http/https URLs were found in the submitted lines.",
            )

        unique_items, duplicate_count = deduplicate_items(validated)
        record = store.add_batch(
            source=clean_source,
            page="manual-input",
            platform=clean_platform,
            start_date=clean_date,
            end_date=clean_date,
            items=unique_items,
            duplicate_count=duplicate_count,
            skipped_invalid=len(invalid_urls),
        )
        _log_ingest(record)
        return JSONResponse(
            status_code=200,
            content={
                "status": "ok",
                "id": record["id"],
                "count": record["count"],
                "duplicate_count": record["duplicate_count"],
                "skipped_invalid": record["skipped_invalid"],
            },
        )

    return application


app = create_app()
