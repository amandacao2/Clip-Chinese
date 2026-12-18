"""Opaque keyset cursors."""

import base64
import json
import uuid
from datetime import datetime

from app.core.errors import ValidationFailedError


def encode_cursor(ts: datetime, id_: uuid.UUID) -> str:
    raw = json.dumps([ts.isoformat(), str(id_)]).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> tuple[datetime, uuid.UUID] | None:
    if not cursor:
        return None
    try:
        pad = "=" * (-len(cursor) % 4)
        ts, id_ = json.loads(base64.urlsafe_b64decode(cursor + pad))
        return datetime.fromisoformat(ts), uuid.UUID(id_)
    except (ValueError, TypeError) as exc:
        raise ValidationFailedError("Invalid cursor") from exc
