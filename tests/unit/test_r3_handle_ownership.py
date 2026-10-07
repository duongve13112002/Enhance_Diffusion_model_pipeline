"""Windows regressions: strict RESID cleanup still exposes live handles."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

from image_correction.gpu_lease import GpuLeaseManager, GpuLeasePolicy
from tests.conftest import _project_tmp_scope, _remove_project_tmp


@pytest.mark.skipif(sys.platform != "win32", reason="Windows denies deleting open handles")
@pytest.mark.parametrize("handle_kind", ["sqlite", "lease"])
def test_deliberately_leaked_handle_still_fails_strict_teardown(
    project_root: Path, handle_kind: str
) -> None:
    path: Path | None = None
    connection: sqlite3.Connection | None = None
    lease = None
    try:
        with (
            pytest.raises(PermissionError) as caught,
            _project_tmp_scope(project_root, f"intentional-leak-{handle_kind}") as path,
        ):
            if handle_kind == "sqlite":
                connection = sqlite3.connect(path / "leaked.sqlite3")
                with connection:
                    connection.execute("CREATE TABLE proof (value INTEGER)")
                # The transaction context leaves the connection usable and open.
                assert connection.execute("SELECT COUNT(*) FROM proof").fetchone() == (0,)
            else:
                manager = GpuLeaseManager(GpuLeasePolicy("dedicated", path / "leases", None))
                lease = manager.acquire((0,))
                assert manager.snapshot()["held_gpu_ids"] == [0]
        assert caught.value.winerror == 32
        assert path is not None and path.exists()
    finally:
        # This test owns the intentional leak, even if an assertion fails.
        if connection is not None:
            connection.close()
        if lease is not None:
            lease.release()
        if path is not None:
            _remove_project_tmp(path)
    assert not path.exists()
