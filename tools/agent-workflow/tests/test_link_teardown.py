"""Lifetime and removal checks for links owned by pytest fixtures."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import _remove_link, make_link


@pytest.fixture(scope="module")
def module_link(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    root = tmp_path_factory.mktemp("scoped-link")
    target = root / "target"
    target.mkdir()
    (target / "keep.txt").write_text("keep", encoding="utf-8")
    link = root / "alias"
    assert make_link(link, target)
    identity = link.lstat()
    try:
        yield link
    finally:
        _remove_link(link, identity)
        assert not os.path.lexists(link)
        assert (target / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_module_link_is_available_to_first_test(module_link: Path) -> None:
    assert (module_link / "keep.txt").read_text(encoding="utf-8") == "keep"
    function_link = module_link.with_name("function-alias")
    assert make_link(function_link, module_link.parent / "target", record=True)
    assert (function_link / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_module_link_survives_function_teardown(module_link: Path) -> None:
    assert os.path.lexists(module_link)
    assert not os.path.lexists(module_link.with_name("function-alias"))
    assert (module_link / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_remove_link_keeps_an_entry_under_a_linked_parent(tmp_path: Path) -> None:
    parent = tmp_path / "parent"
    parent.mkdir()
    target = tmp_path / "target"
    target.mkdir()
    owned = parent / "owned"
    alias = tmp_path / "parent-alias"
    assert make_link(owned, target, record=True)
    assert make_link(alias, parent, record=True)

    with pytest.warns(RuntimeWarning, match="fixture link kept under a linked parent"):
        _remove_link(alias / owned.name, owned.lstat())

    assert os.path.lexists(alias) and os.path.lexists(owned)
    assert owned.resolve() == target


def test_remove_link_keeps_a_replacement_with_a_different_identity(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "alias"
    saved = tmp_path / "saved"
    assert make_link(link, target)
    identity = link.lstat()
    link.rename(saved)
    try:
        assert make_link(link, target, record=True)
        assert not os.path.samestat(identity, link.lstat())

        with pytest.warns(RuntimeWarning, match="fixture link kept after identity changed"):
            _remove_link(link, identity)

        assert os.path.lexists(link) and os.path.lexists(saved)
        assert link.resolve() == saved.resolve() == target
    finally:
        _remove_link(saved, identity)
