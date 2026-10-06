"""CPU invariants for native ACL isolation and bounded stored JSON decoding."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import windows_acl_adapter as acl
from image_correction.correction_review_operator import OperatorReviewError
from image_correction.correction_review_operator import _strict_json as operator_json
from image_correction.prompts import MAX_STORED_JSON_DEPTH, require_stored_json_depth
from image_correction.reviewed_authorizations import _strict_json as stored_json
from image_correction.reviewed_placement import strict_placement_json
from image_correction.reviewed_plan_lineage import decode_lineage


@given(hostile=st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=100))
def test_native_acl_environment_has_only_system_module_authority(hostile: str) -> None:
    # Labelled executable identity double; OS-native resolution has separate tests.
    native = Path(__file__).resolve().anchor
    executable = Path(native) / "test-system/WindowsPowerShell/v1.0/powershell.exe"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(acl, "trusted_powershell", lambda: executable)
        for name in ("PSModulePath", "PATH", "SystemRoot", "WINDIR", "HOME", "USERPROFILE"):
            patch.setenv(name, hostile.replace("\x00", ""))
        patch.setenv("TEMP", str(executable.parents[3] / "caller-owned-temp"))
        patch.setenv("TMP", str(executable.parents[3] / "caller-owned-tmp"))
        environment = acl.trusted_powershell_environment()
        expected = {
            "SystemRoot": str(executable.parents[3]),
            "PSModulePath": str(executable.parent / "Modules") + os.sep + ".",
        }
        expected.update({name: os.environ[name] for name in ("TEMP", "TMP") if name in os.environ})
        assert environment == expected


@pytest.mark.skipif(os.name != "nt", reason="real OS-native Windows PowerShell ACL probe")
def test_real_acl_probe_and_provisioner_ignore_hostile_module_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.b3_cluster_smoke as driver
    from image_correction.secrets import SecretLoader

    module = tmp_path / "hostile/Microsoft.PowerShell.Security"
    module.mkdir(parents=True)
    # Reproduce the pwsh-7-to-Windows-PowerShell-5.1 incompatibility without
    # executing hostile code or touching any credential directory.
    (module / "Microsoft.PowerShell.Security.psd1").write_text(
        "@{ ModuleVersion='99.0'; PowerShellVersion='99.0'; GUID='"
        "4e07a252-d2ac-4c8a-9a85-a766a7664132' }",
        encoding="ascii",
    )
    monkeypatch.setenv("PSModulePath", str(module.parent))
    completed = subprocess.run(
        [
            str(acl.trusted_powershell()),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "$env:PSModulePath",
        ],
        env=acl.trusted_powershell_environment(),
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    effective = completed.stdout.strip().split(os.pathsep)
    assert len(effective) == 1
    assert Path(effective[0]).resolve() == (acl.trusted_powershell().parent / "Modules").resolve()
    dummy = tmp_path / "public-dummy ü ' file"
    dummy.write_bytes(b"public-test-owned-data")
    try:
        sddl, sid = SecretLoader._read_windows_security(dummy)
        assert "D:" in sddl and sid.startswith("S-1-")
        driver.restrict_file_permissions(dummy)
        restricted, current = SecretLoader._read_windows_security(dummy)
        assert SecretLoader._windows_sddl_is_restricted(restricted, current)
    finally:
        from tests.unit.test_b3_acl import _restore_inherited_windows_acl

        _restore_inherited_windows_acl(dummy)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-32"])
# The wire ceiling is fixed at 64; adversarial depths are independent of a mutant
# that accidentally widens the implementation's exported constant.
@given(depth=st.integers(min_value=65, max_value=600))
def test_sibling_decoders_refuse_before_any_recursive_parser(encoding: str, depth: int) -> None:
    raw = ("[" * depth + "]" * depth).encode(encoding)
    # A forbidden parser proves refusal happens at the explicit bound, rather
    # than from platform-dependent parser stack exhaustion or model validation.
    with pytest.MonkeyPatch.context() as patch:

        def forbidden(*_a: Any, **_kw: Any) -> Any:
            raise AssertionError("recursive parser reached")

        patch.setattr(json, "loads", forbidden)
        for decoder in (stored_json, decode_lineage):
            with pytest.raises(ValueError, match="nesting is too deep"):
                decoder(raw)
        with pytest.raises(ValueError, match="nesting is too deep"):
            strict_placement_json(raw, max_bytes=len(raw))
        with pytest.raises(OperatorReviewError, match="invalid JSON"):
            operator_json(raw)


@given(
    depth=st.integers(min_value=1, max_value=MAX_STORED_JSON_DEPTH),
    text=st.text(alphabet='[]{}"\\é', max_size=200),
)
def test_depth_boundary_preserves_quoted_and_escaped_container_data(depth: int, text: str) -> None:
    raw = ("[" * depth + json.dumps(text) + "]" * depth).encode()
    require_stored_json_depth(raw)
    mixed = ('{"a":' * depth + "0" + "}" * depth).encode()
    require_stored_json_depth(mixed)
    with pytest.raises(ValueError, match="nesting is too deep"):
        extra = MAX_STORED_JSON_DEPTH - depth + 1
        require_stored_json_depth(b"[" * extra + raw + b"]" * extra)
