"""Opt-in task harness: keep legacy project_tmp fixtures inside the selected basetemp."""

from collections.abc import Generator
from contextlib import AbstractContextManager
from pathlib import Path

import pytest

from tests import conftest


@pytest.fixture(scope="session", autouse=True)
def lmf_owned_project_tmp(tmp_path_factory: pytest.TempPathFactory) -> Generator[None, None, None]:
    """Reuse the existing ownership/cleanup implementation with a task-local owner root."""
    base = tmp_path_factory.getbasetemp().resolve()
    task_root = Path(conftest.__file__).resolve().parents[1] / ".tmp" / "lmf-audit-gaps"
    if not base.is_relative_to(task_root):
        raise ValueError("LMF evidence basetemp must remain inside its task scratch directory")
    fixture_root = base / "owned-fixtures"
    fixture_root.mkdir()
    original_scope = conftest._project_tmp_scope

    def owned_scope(project_root: Path, node_id: str) -> AbstractContextManager[Path]:
        # Isolated projects already under basetemp retain their ledger/path containment contract.
        owner_root = (
            project_root if project_root.resolve().is_relative_to(task_root) else fixture_root
        )
        return original_scope(owner_root, node_id)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(conftest, "_project_tmp_scope", owned_scope)
        yield
