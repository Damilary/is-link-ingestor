"""Data models, configuration, and thread-safe in-memory storage."""

from __future__ import annotations

import csv
import io
import os
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

DEFAULT_APP_TITLE = "Link Ingestor"
DEFAULT_ALLOWED_ORIGINS = ("http://localhost:8080", "http://127.0.0.1:8080")
DEFAULT_MAX_INGESTS = 50
DEFAULT_MAX_ITEMS_PER_INGEST = 5000
DEFAULT_MAX_UPLOAD_BYTES = 5 * 1024 * 1024

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def now_utc_iso() -> str:
    """Return an ISO-8601 UTC timestamp with trailing Z."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def normalize_url(raw_url: str) -> str:
    """Normalize scheme/host casing, default ports, and fragments for dedup."""
    parts = urlsplit(raw_url.strip())
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    port = parts.port
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        port = None
    netloc = f"{host}:{port}" if port is not None else host
    if parts.username:
        auth = parts.username
        if parts.password:
            auth = f"{auth}:{parts.password}"
        netloc = f"{auth}@{netloc}"
    path = parts.path or "/"
    return urlunsplit((scheme, netloc, path, parts.query, ""))


def sanitize_csv_cell(value: Any) -> str:
    """Flatten line breaks and neutralize spreadsheet formula prefixes."""
    text = "" if value is None else str(value)
    text = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ").strip()
    if text and text[0] in _FORMULA_PREFIXES:
        return "'" + text
    return text


def csv_from_items(items: list[dict[str, Any]], include_batch_meta: bool = False) -> str:
    """Serialize normalized link items to CSV."""
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    if include_batch_meta:
        writer.writerow(["batch_id", "received_at", "source", "platform", "dateISO", "url", "text"])
        for item in items:
            writer.writerow(
                [
                    sanitize_csv_cell(item.get("batch_id", "")),
                    sanitize_csv_cell(item.get("received_at", "")),
                    sanitize_csv_cell(item.get("source", "")),
                    sanitize_csv_cell(item.get("platform", "")),
                    sanitize_csv_cell(item.get("dateISO", "")),
                    sanitize_csv_cell(item.get("url", "")),
                    sanitize_csv_cell(item.get("text", "")),
                ]
            )
    else:
        writer.writerow(["platform", "dateISO", "url", "text"])
        for item in items:
            writer.writerow(
                [
                    sanitize_csv_cell(item.get("platform", "")),
                    sanitize_csv_cell(item.get("dateISO", "")),
                    sanitize_csv_cell(item.get("url", "")),
                    sanitize_csv_cell(item.get("text", "")),
                ]
            )
    return output.getvalue()


def _parse_int_env(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(minimum, min(maximum, value))


def _parse_origins_env(raw: str) -> tuple[str, ...]:
    if not raw.strip():
        return DEFAULT_ALLOWED_ORIGINS
    origins: list[str] = []
    for entry in raw.split(","):
        cleaned = entry.strip().rstrip("/")
        if not cleaned or cleaned == "*":
            continue
        parsed = urlsplit(cleaned)
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            origins.append(cleaned)
    return tuple(origins) if origins else DEFAULT_ALLOWED_ORIGINS


@dataclass(frozen=True)
class Settings:
    """Runtime settings read from environment variables."""

    app_title: str = DEFAULT_APP_TITLE
    allowed_origins: tuple[str, ...] = DEFAULT_ALLOWED_ORIGINS
    ingest_api_key: str = ""
    max_ingests: int = DEFAULT_MAX_INGESTS
    max_items_per_ingest: int = DEFAULT_MAX_ITEMS_PER_INGEST
    max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES

    @classmethod
    def from_env(cls) -> "Settings":
        app_title = os.getenv("APP_TITLE", "").strip() or DEFAULT_APP_TITLE
        allowed_origins = _parse_origins_env(os.getenv("ALLOWED_ORIGINS", ""))
        ingest_api_key = os.getenv("INGEST_API_KEY", "").strip()
        max_ingests = _parse_int_env("MAX_INGESTS", DEFAULT_MAX_INGESTS, 1, 1000)
        max_items = _parse_int_env(
            "MAX_ITEMS_PER_INGEST", DEFAULT_MAX_ITEMS_PER_INGEST, 1, 50000
        )
        max_upload_bytes = _parse_int_env(
            "MAX_UPLOAD_BYTES", DEFAULT_MAX_UPLOAD_BYTES, 1024, 50 * 1024 * 1024
        )
        return cls(
            app_title=app_title,
            allowed_origins=allowed_origins,
            ingest_api_key=ingest_api_key,
            max_ingests=max_ingests,
            max_items_per_ingest=max_items,
            max_upload_bytes=max_upload_bytes,
        )


class LinkItem(BaseModel):
    """Single social or web link entry."""

    model_config = ConfigDict(str_strip_whitespace=True)

    platform: str = Field(min_length=1, max_length=64)
    dateISO: str | None = Field(default="", max_length=64)
    url: HttpUrl
    text: str | None = Field(default="", max_length=4000)

    @field_validator("platform")
    @classmethod
    def _lowercase_platform(cls, value: str) -> str:
        return value.lower()

    @field_validator("dateISO", "text", mode="before")
    @classmethod
    def _none_to_empty(cls, value: Any) -> str:
        return "" if value is None else str(value)

    def to_record_dict(self) -> dict[str, str]:
        return {
            "platform": self.platform,
            "dateISO": self.dateISO or "",
            "url": normalize_url(str(self.url)),
            "text": (self.text or "").replace("\r\n", " ").replace("\n", " ").strip(),
        }


class IngestPayload(BaseModel):
    """Batch ingestion payload accepted by POST /ingest."""

    model_config = ConfigDict(str_strip_whitespace=True)

    source: str = Field(default="api", min_length=1, max_length=128)
    page: str = Field(default="", max_length=1024)
    platform: str = Field(default="unknown", min_length=1, max_length=64)
    startDate: str = Field(default="", max_length=64)
    endDate: str = Field(default="", max_length=64)
    items: list[LinkItem] = Field(default_factory=list)

    @field_validator("platform")
    @classmethod
    def _lowercase_platform(cls, value: str) -> str:
        return value.lower()


def deduplicate_items(items: list[LinkItem]) -> tuple[list[dict[str, str]], int]:
    """Return unique normalized item dicts and the duplicate count."""
    seen: set[str] = set()
    unique: list[dict[str, str]] = []
    duplicates = 0
    for item in items:
        record = item.to_record_dict()
        url_key = record["url"]
        if url_key in seen:
            duplicates += 1
            continue
        seen.add(url_key)
        unique.append(record)
    return unique, duplicates


class IngestStore:
    """Thread-safe bounded in-memory ring buffer for ingested link batches."""

    def __init__(self, max_ingests: int = DEFAULT_MAX_INGESTS) -> None:
        self.max_ingests = max_ingests
        self._lock = threading.Lock()
        self._records: list[dict[str, Any]] = []

    def add_batch(
        self,
        *,
        source: str,
        page: str,
        platform: str,
        start_date: str,
        end_date: str,
        items: list[dict[str, str]],
        duplicate_count: int = 0,
        skipped_invalid: int = 0,
    ) -> dict[str, Any]:
        record: dict[str, Any] = {
            "id": uuid.uuid4().hex[:12],
            "received_at": now_utc_iso(),
            "source": source,
            "page": page,
            "platform": platform,
            "startDate": start_date,
            "endDate": end_date,
            "count": len(items),
            "duplicate_count": duplicate_count,
            "skipped_invalid": skipped_invalid,
            "items": items,
        }
        with self._lock:
            self._records.insert(0, record)
            if len(self._records) > self.max_ingests:
                del self._records[self.max_ingests :]
        return dict(record)

    def list_records(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r, items=[dict(i) for i in r["items"]]) for r in self._records]

    def get_record(self, ingest_id: str) -> dict[str, Any] | None:
        with self._lock:
            for r in self._records:
                if r["id"] == ingest_id:
                    return dict(r, items=[dict(i) for i in r["items"]])
        return None

    def latest_items(self) -> list[dict[str, str]]:
        with self._lock:
            if not self._records:
                return []
            return [dict(i) for i in self._records[0]["items"]]

    def all_items_flat(self) -> list[dict[str, str]]:
        with self._lock:
            flat: list[dict[str, str]] = []
            for r in self._records:
                for it in r["items"]:
                    flat.append(
                        {
                            "batch_id": r["id"],
                            "received_at": r["received_at"],
                            "source": r["source"],
                            "platform": it.get("platform", r["platform"]),
                            "dateISO": it.get("dateISO", ""),
                            "url": it.get("url", ""),
                            "text": it.get("text", ""),
                        }
                    )
            return flat

    def delete_record(self, ingest_id: str) -> bool:
        with self._lock:
            for idx, r in enumerate(self._records):
                if r["id"] == ingest_id:
                    del self._records[idx]
                    return True
        return False

    def clear(self) -> int:
        with self._lock:
            removed = len(self._records)
            self._records.clear()
            return removed

    def stats(self) -> dict[str, int]:
        with self._lock:
            total_links = sum(r["count"] for r in self._records)
            total_duplicates = sum(r["duplicate_count"] for r in self._records)
            return {
                "batch_count": len(self._records),
                "max_ingests": self.max_ingests,
                "total_links": total_links,
                "total_duplicates": total_duplicates,
            }
