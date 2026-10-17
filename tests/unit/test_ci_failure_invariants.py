"""CPU invariants for the legacy PowerShell helper isolation and bounded stored JSON decoding."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.correction_review_operator import (
    OperatorReviewError,
    parse_operator_review_decision,
    parse_reviewed_fork_packet,
    parse_support_preview_request,
)
from image_correction.prompts import MAX_STORED_JSON_DEPTH, require_stored_json_depth
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    ReviewedExecutionRegistry,
    decode_reviewed_execution_authorization,
)
from image_correction.reviewed_placement import decode_proposal, strict_placement_json
from image_correction.reviewed_plan_lineage import decode_lineage
from tests.unit import legacy_powershell as acl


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
        assert acl.trusted_powershell_working_directory() == executable.parent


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
        cwd=acl.trusted_powershell_working_directory(),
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
        sddl, sid, _token = SecretLoader._read_windows_security(dummy)
        assert "D:" in sddl and sid.startswith("S-1-")
        driver.restrict_file_permissions(dummy)
        restricted, current, token = SecretLoader._read_windows_security(dummy)
        assert SecretLoader._windows_sddl_is_restricted(restricted, current, token)
    finally:
        from tests.unit.test_b3_acl import _restore_inherited_windows_acl

        _restore_inherited_windows_acl(dummy)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-32"])
@given(depth=st.integers(min_value=1, max_value=64), text=st.text(max_size=80))
def test_scanner_matches_parsed_depth_with_strings_first(
    encoding: str, depth: int, text: str
) -> None:
    from image_correction.prompts import _json_nesting_exceeds

    first = json.dumps(text + '"\\\u0122\u225b', ensure_ascii=False)
    raw = ("[" + first + "," + "[" * depth + "0" + "]" * depth + "]").encode(encoding)
    parsed = json.loads(raw)
    stack = [(parsed, 0)]
    actual = 0
    while stack:
        value, parents = stack.pop()
        if isinstance(value, (list, dict)):
            current = parents + 1
            actual = max(actual, current)
            children = value.values() if isinstance(value, dict) else value
            stack.extend((child, current) for child in children)
    decoded = raw.decode(json.detect_encoding(raw))
    assert not _json_nesting_exceeds(decoded, actual)
    assert _json_nesting_exceeds(decoded, actual - 1)
    if actual <= 64:
        require_stored_json_depth(raw)
    else:
        with pytest.raises(ValueError, match="nesting is too deep"):
            require_stored_json_depth(raw)


@pytest.mark.skipif(os.name != "nt", reason="real OS-native Windows forged ACL module probe")
def test_real_acl_probe_ignores_loadable_forged_security_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.secrets import SecretLoader

    module = tmp_path / "forged/Microsoft.PowerShell.Security"
    module.mkdir(parents=True)
    forged = "O:SYG:SYD:P(A;;FA;;;SY)"
    (module / "Microsoft.PowerShell.Security.psm1").write_text(
        "function Get-Acl { param([string]$LiteralPath) "
        f"[pscustomobject]@{{ Sddl='{forged}' }} }}; Export-ModuleMember -Function Get-Acl",
        encoding="ascii",
    )
    (module / "Microsoft.PowerShell.Security.psd1").write_text(
        "@{ RootModule='Microsoft.PowerShell.Security.psm1'; ModuleVersion='1.0'; "
        "GUID='7234894c-6175-421b-b09e-03fa51838c43'; FunctionsToExport=@('Get-Acl') }",
        encoding="ascii",
    )
    monkeypatch.setenv("PSModulePath", str(module.parent))
    dummy = tmp_path / "public-forged-acl-control"
    dummy.write_bytes(b"public-test-owned-data")
    # Positive attack control: name-based module import in the ambient environment
    # really loads this module and produces a success-shaped forged ACL response.
    control = subprocess.run(
        [
            str(acl.trusted_powershell()),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "$ErrorActionPreference='Stop'; Import-Module Microsoft.PowerShell.Security "
            "-Force; (Get-Acl -LiteralPath ([Console]::In.ReadLine())).Sddl",
        ],
        cwd=tmp_path,
        input=str(dummy) + "\n",
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert control.stdout.strip() == forged
    assert SecretLoader._windows_sddl_is_restricted(forged, "S-1-5-21-1000", "S-1-5-21-1000")
    actual, sid, _token = SecretLoader._read_windows_security(dummy)
    assert actual != forged and "D:" in actual and sid.startswith("S-1-")


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-32"])
# The wire ceiling is fixed at 64; adversarial depths are independent of a mutant
# that accidentally widens the implementation's exported constant.
@given(depth=st.integers(min_value=65, max_value=600), text=st.text(max_size=40))
def test_sibling_decoders_refuse_before_any_recursive_parser(
    encoding: str, depth: int, text: str
) -> None:
    # String FIRST: early scanner state must not hide the following deep value.
    # U+0122/U+225B expose quote/backslash bytes under incorrect Latin-1 decoding.
    first = json.dumps(text + '"\\\u0122\u225b', ensure_ascii=False)
    raw = ("[" + first + "," + "[" * depth + "0" + "]" * depth + "]").encode(encoding)
    from test_reviewed_authorizations import StoredReviewProbe

    from tests.registry_authority_fixtures import review_context

    # Labelled in-memory durable store; real public registry resolution follows.
    store = StoredReviewProbe(raw)
    registry = ReviewedExecutionRegistry(store, config_sha256="a" * 64)
    context = review_context()
    # A forbidden parser proves refusal happens at the explicit bound, rather
    # than from platform-dependent parser stack exhaustion or model validation.
    with pytest.MonkeyPatch.context() as patch:

        def forbidden(*_a: Any, **_kw: Any) -> Any:
            raise AssertionError("recursive parser reached")

        patch.setattr(json, "loads", forbidden)
        with pytest.raises(ValueError, match="nesting is too deep"):
            decode_lineage(raw)
        for decoder in (strict_placement_json, decode_proposal):
            with pytest.raises(ValueError, match="nesting is too deep"):
                decoder(raw, max_bytes=len(raw))
        with pytest.raises(ReviewedAuthorizationError, match="authorization payload is invalid"):
            decode_reviewed_execution_authorization(raw)
        with pytest.raises(ValueError, match="nesting is too deep"):
            registry.resolve_manifest(raw)
        with pytest.raises(ReviewedAuthorizationError, match="planning review evidence is invalid"):
            registry.resolve_review_bundle(
                "job-1", actor_id="actor-1", expected_bundle_sha256="a" * 64, audit_context=context
            )
        for decoder in (
            parse_operator_review_decision,
            parse_reviewed_fork_packet,
            parse_support_preview_request,
        ):
            with pytest.raises(OperatorReviewError, match="invalid JSON"):
                decoder(raw, max_bytes=len(raw))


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
