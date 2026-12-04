"""Count-only grant operations on the caller's owned SQLite transaction."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from .ocr_contracts import OcrError
from .sqlite_driver import SqliteConnection

if TYPE_CHECKING:
    from .config import OcrCloudReaderSettings


def grant_bounds(grant: OcrCloudReaderSettings) -> tuple[str, str]:
    return (
        grant.window_start.isoformat(timespec="microseconds"),
        grant.window_end.isoformat(timespec="microseconds"),
    )


def reserve_ocr_count(
    db: SqliteConnection, provider: str, grant: OcrCloudReaderSettings, now: datetime
) -> None:
    if not grant.window_start <= now < grant.window_end:
        raise OcrError("reader_budget_exhausted")
    start, end = grant_bounds(grant)
    key = (provider, grant.window_id)
    db.execute(
        """CREATE TABLE IF NOT EXISTS ocr_windows (
        provider TEXT NOT NULL, window_id TEXT NOT NULL, starts TEXT NOT NULL,
        ends TEXT NOT NULL, cap INTEGER NOT NULL, used INTEGER NOT NULL,
        PRIMARY KEY (provider, window_id))"""
    )
    window = db.execute(
        "SELECT starts, ends, cap FROM ocr_windows WHERE provider=? AND window_id=?", key
    ).fetchone()
    if window is None:
        overlap = db.execute(
            "SELECT 1 FROM ocr_windows WHERE provider=? AND starts < ? AND ends > ?",
            (provider, end, start),
        ).fetchone()
        if overlap is not None:
            raise OcrError("setup_refused")
        db.execute(
            "INSERT INTO ocr_windows VALUES (?, ?, ?, ?, ?, 0)", (*key, start, end, grant.max_calls)
        )
    elif window != (start, end, grant.max_calls):
        raise OcrError("setup_refused")
    updated = db.execute(
        "UPDATE ocr_windows SET used=used+1 WHERE provider=? AND window_id=? AND used<cap", key
    )
    if updated.rowcount != 1:
        raise OcrError("reader_budget_exhausted")
