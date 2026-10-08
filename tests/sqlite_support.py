"""Explicit test-owned legacy SQLite policy; never a production default."""

from image_correction.sqlite_driver import SqlitePolicy

TEST_SQLITE_POLICY = SqlitePolicy(
    "stdlib", "3.51.3", "CPU legacy-driver regression only; not release qualification"
)
