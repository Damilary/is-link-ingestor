"""Link Ingestor: lightweight FastAPI utility for collecting and exporting links."""

from .app import app, create_app
from .models import IngestPayload, LinkItem, Settings

__all__ = ["app", "create_app", "IngestPayload", "LinkItem", "Settings"]
__version__ = "2.0.0"
