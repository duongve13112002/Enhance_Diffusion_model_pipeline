"""Shared staging contracts: Windows release or checked POSIX retention.

This helper only lets dependency-free consumer tests finish a successful body
after asserting the defensive teardown refusal. Live preflight is never bypassed.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from image_correction.e3_file_cleanup import RetainingFileOwner


def adapt_staging(runner: Any) -> Any:
    original = runner.staged_input
    runner.retaining = isinstance(runner.file_owner(), RetainingFileOwner)
    runner.retention_reports = []
    if not runner.retaining:
        return runner

    @contextmanager
    def checked(root: Path, relative: str, data: bytes) -> Iterator[Path]:
        body_error: BaseException | None = None
        try:
            with original(root, relative, data) as path:
                assert path.read_bytes() == data
                try:
                    yield path
                except BaseException as error:
                    body_error = error
                    raise
        except BaseException as error:
            records = runner.failure_reason(error).get("retained_files", [])[-2:]
            complete = False
            if records:
                assert all(r["reason"] == "shared_namespace_binding_unavailable" for r in records)
                assert len(records) == 2
                assert records[0]["path"] == relative
                assert records[1]["path"].startswith(relative + ".")
                assert records[1]["path"].endswith(".partial")
                # Partial write/flush faults can leave fewer bytes; successful
                # publication retains the complete, identical owned bytes.
                partial = root / records[1]["path"]
                assert partial.exists()
                published = root / relative
                if published.exists() and published.stat().st_ino == partial.stat().st_ino:
                    assert partial.read_bytes() == published.read_bytes()
                    complete = True
                runner.retention_reports.append(records)
            if body_error is not None:
                assert error is body_error
            if (
                body_error is None
                and complete
                and records
                and runner.failure_reason(error)["reason"]
                == ("E3 staged cleanup refused: shared_namespace_binding_unavailable")
            ):
                return
            raise

    runner.staged_input = checked
    return runner


def assert_staging_cleanup(runner: Any, root: Path) -> None:
    files = list((root / "configs/evaluation").glob("*"))
    if runner.retaining:
        if files:
            assert runner.retention_reports
            reported = {r["path"] for report in runner.retention_reports for r in report}
            assert all(p.relative_to(root).as_posix() in reported for p in files)
    else:
        assert not files
