"""R3-VLMN-R3 A4: one key file is never reached by two credential roles (decision 130, row 3).

Bug class: the profile-time check compares key paths as text (separators, ``./``, case), so a
symlink, a hard link or any other second name for the credential of another role passes it and one
leaked or rotated key then spans two roles. ``refuse_aliased_key_files`` compares the resolved real
path and the file identity (device and index). Tests use owned dummy files in ``tmp_path``; the
project's ``.secrets/`` is never touched and no file is read (the check only calls ``stat``).
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from image_correction import config as config_module
from image_correction.config import (
    ConfigurationError,
    RuntimeSettings,
    refuse_aliased_key_files,
    resolve_runtime_settings,
)
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_gemini_route_a_config import gemini_stack

pytestmark = pytest.mark.usefixtures("no_network")

LEGACY = ".secrets/gemini.api-key"
OWN = ".secrets/gemini-vlm.api-key"


def settings() -> RuntimeSettings:
    return RuntimeSettings.model_validate(gemini_stack())


def project_with_secrets(tmp_path: Path) -> Path:
    (tmp_path / ".secrets").mkdir()
    return tmp_path


def dummy_key(root: Path, relative: str) -> Path:
    path = root / relative
    path.write_bytes(b"owned-dummy-key-0000\n")
    return path


def test_the_profile_names_the_two_roles_the_tests_alias() -> None:
    owners = {owner for key, owner in settings().key_file_bindings() if key is not None}

    assert ("provider", "gemini") in owners and ("provider", "gemini_vlm") in owners


def test_distinct_files_and_missing_files_are_accepted(tmp_path: Path) -> None:
    root = project_with_secrets(tmp_path)
    refuse_aliased_key_files(settings(), root)  # no file exists yet: real paths differ

    for relative in (
        LEGACY,
        OWN,
        ".secrets/claude.api-key",
        ".secrets/knowledge-generation.api-key",
    ):
        dummy_key(root, relative)

    refuse_aliased_key_files(settings(), root)


@pytest.mark.parametrize("link", ["symlink", "hardlink"])
def test_key_file_distinct_by_realpath_and_identity(tmp_path: Path, link: str) -> None:
    """A second name for another role's key file is the same credential: a symlink is caught by
    the resolved real path, a hard link (two real paths, one file) only by the file identity.
    Skipped where the platform or account cannot make the link (a junction names directories
    only, and a key file is a direct child of ``.secrets``)."""

    root = project_with_secrets(tmp_path)
    target = dummy_key(root, LEGACY)
    try:
        if link == "symlink":
            (root / OWN).symlink_to(target)
        else:
            os.link(target, root / OWN)
    except (OSError, NotImplementedError):
        pytest.skip(f"the platform or account cannot create a {link}")
    if link == "hardlink":
        assert os.path.realpath(root / OWN) != os.path.realpath(target)

    with pytest.raises(ConfigurationError, match="two credential roles"):
        refuse_aliased_key_files(settings(), root)


def test_a_dangling_link_is_refused_by_its_real_path(tmp_path: Path) -> None:
    """The target is not created yet: no identity exists, the resolved paths already agree."""

    root = project_with_secrets(tmp_path)
    try:
        (root / OWN).symlink_to(root / LEGACY)
    except (OSError, NotImplementedError):
        pytest.skip("the platform or account cannot create symbolic links")

    with pytest.raises(ConfigurationError, match="two credential roles"):
        refuse_aliased_key_files(settings(), root)


@pytest.mark.parametrize(
    "alias",
    [
        ".secrets/../.secrets/gemini.api-key",
        ".secrets//gemini.api-key",
        "./.secrets/./gemini.api-key",
        ".secrets\\gemini.api-key",
    ],
)
def test_alternate_spellings_of_one_path_are_one_file_even_when_it_does_not_exist(
    tmp_path: Path, alias: str
) -> None:
    """Real-path equality alone (no link, no file): two roles, one resolved path."""

    root = project_with_secrets(tmp_path)
    stub = SimpleNamespace(
        key_file_bindings=lambda: [
            (LEGACY, ("provider", "gemini")),
            (alias, ("provider", "gemini_vlm")),
        ]
    )

    with pytest.raises(ConfigurationError, match="two credential roles"):
        refuse_aliased_key_files(stub, root)  # type: ignore[arg-type]


def test_case_variants_are_one_file_where_the_file_system_ignores_case(tmp_path: Path) -> None:
    root = project_with_secrets(tmp_path)
    dummy_key(root, LEGACY)
    variant = root / ".secrets" / "GEMINI.API-KEY"
    if not variant.exists():
        pytest.skip("this file system distinguishes case")
    stub = SimpleNamespace(
        key_file_bindings=lambda: [
            (LEGACY, ("provider", "gemini")),
            (".secrets/GEMINI.API-KEY", ("provider", "gemini_vlm")),
        ]
    )

    with pytest.raises(ConfigurationError, match="two credential roles"):
        refuse_aliased_key_files(stub, root)  # type: ignore[arg-type]


def test_a_role_may_name_its_own_key_file_twice(tmp_path: Path) -> None:
    """The legacy Gemini role lists its file more than once (editor, generator): not an alias."""

    root = project_with_secrets(tmp_path)
    dummy_key(root, LEGACY)

    refuse_aliased_key_files(settings(), root)


def test_the_project_resolution_runs_the_identity_check_before_anything_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class ReachedError(Exception):
        pass

    def spy(*args: object) -> None:
        raise ReachedError

    monkeypatch.setattr(config_module, "refuse_aliased_key_files", spy)

    with pytest.raises(ReachedError):
        resolve_runtime_settings(settings(), tmp_path)
