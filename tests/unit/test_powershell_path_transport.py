"""Code-page-independent path transport to native PowerShell, and the DACL-only write.

The CI runner decodes child input with a different code page than the developer machine,
so these tests capture what is sent to the child and decode it with explicitly hostile
code pages instead of relying on the code page or account model of the host.
"""

from __future__ import annotations

import ast
import base64
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction.b3_cluster_smoke as driver
from image_correction import secrets as secrets_module
from image_correction import windows_acl_adapter as acl
from image_correction.secrets import SecretLoader

# Test-only hostile pipe decoders: ANSI and OEM code pages a Windows child may apply to
# redirected input, including the multibyte ones that rewrite some ASCII-range bytes.
_HOSTILE_CODE_PAGES = ("cp437", "cp850", "cp1251", "cp1252", "cp932", "cp936", "cp949", "utf-8")
_HOSTILE_NAMES = (
    "plain.token",
    "dummy ü ' key.token",
    "quote\"and'apos and spaces.token",
    "emoji \U0001f600 non-bmp.token",
    "ユニコード 漢字.token",
    "combining é and é.token",
    "trailing dot.",
    "back\\slash and $dollar `tick.token",
)


def _child_view(line: str, code_page: str) -> str:
    """What the PowerShell script does: decode the pipe bytes, then base64, then UTF-8."""
    pipe_text = line.encode("ascii").decode(code_page)
    assert pipe_text.endswith("\n") and pipe_text.count("\n") == 1
    return base64.b64decode(pipe_text.strip(), validate=True).decode("utf-8")


@pytest.mark.parametrize("name", _HOSTILE_NAMES)
@pytest.mark.parametrize("code_page", _HOSTILE_CODE_PAGES)
def test_transport_round_trips_exact_path_under_every_hostile_code_page(
    tmp_path: Path, name: str, code_page: str
) -> None:
    path = tmp_path / name
    line = acl.encode_powershell_path(path)
    assert line.isascii()
    assert _child_view(line, code_page) == str(path)


@pytest.mark.parametrize("name", [name for name in _HOSTILE_NAMES if not name.isascii()])
def test_previous_transport_changed_non_ascii_paths_in_transit(tmp_path: Path, name: str) -> None:
    # Negative control documenting the root cause: Python encoded the path with the ANSI
    # code page and the child decoded it with the OEM code page.
    path = str(tmp_path / name)
    old_bytes = path.encode("cp1252", errors="replace")
    assert old_bytes.decode("cp437") != path


@given(text=st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=200))
def test_transport_property_ascii_single_line_exact_round_trip(text: str) -> None:
    line = acl.encode_powershell_path(text)
    assert line.isascii() and line.endswith("\n") and line.count("\n") == 1
    for code_page in _HOSTILE_CODE_PAGES:
        assert _child_view(line, code_page) == text


@pytest.mark.parametrize("lone", ["\ud800", "a\udfffb", "dummy \udc80 name"])
def test_unencodable_path_fails_closed_before_any_child_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lone: str
) -> None:
    with pytest.raises(ValueError):
        acl.encode_powershell_path(lone)
    started: list[object] = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: started.append(a))
    monkeypatch.setattr(secrets_module, "trusted_powershell", lambda: Path("native-test-double"))
    monkeypatch.setattr(driver, "trusted_powershell", lambda: Path("native-test-double"))
    monkeypatch.setattr(secrets_module, "trusted_powershell_environment", lambda: {})
    monkeypatch.setattr(driver, "trusted_powershell_environment", lambda: {})
    monkeypatch.setattr(secrets_module, "trusted_powershell_working_directory", lambda: tmp_path)
    monkeypatch.setattr(driver, "trusted_powershell_working_directory", lambda: tmp_path)
    with pytest.raises(ValueError):
        SecretLoader._read_windows_security(Path(lone))
    with pytest.raises(ValueError):
        driver._restrict_windows_file_permissions(Path(lone))
    assert started == []


def test_non_text_path_is_refused() -> None:
    with pytest.raises(ValueError):
        acl.encode_powershell_path(b"bytes-path")  # type: ignore[arg-type]


def _capture(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, module: Any) -> list[Any]:
    calls: list[Any] = []

    def run(command: list[str], **kwargs: Any) -> Any:
        calls.append((command, kwargs))
        return SimpleNamespace(
            returncode=0, stdout="O:SYG:SYD:P(A;;FA;;;SY)\nS-1-5-21-1\nS-1-5-21-1\n"
        )

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(module, "trusted_powershell", lambda: Path("native-test-double"))
    monkeypatch.setattr(module, "trusted_powershell_environment", lambda: {"PSModulePath": "n"})
    monkeypatch.setattr(module, "trusted_powershell_working_directory", lambda: tmp_path)
    return calls


@pytest.mark.parametrize("name", _HOSTILE_NAMES)
def test_every_powershell_call_site_sends_ascii_line_with_explicit_codec(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    path = tmp_path / name
    probe = _capture(monkeypatch, tmp_path, secrets_module)
    SecretLoader._read_windows_security(path)
    apply = _capture(monkeypatch, tmp_path, driver)
    driver._restrict_windows_file_permissions(path)
    for command, kwargs in (*probe, *apply):
        # No path on the command line, an ASCII-only script, and an ASCII stdin line.
        assert all(str(path) not in argument for argument in command)
        assert command[-1].isascii() and acl.POWERSHELL_READ_PATH in command[-1]
        assert kwargs["input"] == acl.encode_powershell_path(path)
        assert kwargs["input"].isascii()
        assert kwargs["encoding"] == acl.POWERSHELL_PIPE_ENCODING == "ascii"
        assert kwargs["errors"] == acl.POWERSHELL_PIPE_ERRORS
        assert "text" not in kwargs and "universal_newlines" not in kwargs
        assert _child_view(kwargs["input"], "cp437") == str(path)
    assert len(probe) == 1 and len(apply) == 1


def _subprocess_calls() -> list[tuple[str, ast.Call]]:
    root = Path(secrets_module.__file__).parent
    found: list[tuple[str, ast.Call]] = []
    for source in sorted(root.glob("*.py")):
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "subprocess"
                and node.func.attr in {"run", "Popen", "check_output", "check_call", "call"}
            ):
                found.append((source.name, node))
    return found


def test_native_tool_sweep_has_no_other_text_transport_to_native_tools() -> None:
    # Sibling sweep guard (Class A). Text input to a child exists only at the reviewed
    # PowerShell DACL sites (the secret loader, the B3 smoke and the curator PIN file), all
    # through the shared ASCII encoder and explicit codec. Any other
    # text-mode call may only read ASCII output and must not feed a path to the child;
    # worker pipes are binary. A new site fails here until it is reviewed.
    calls = _subprocess_calls()
    assert len(calls) > 10
    text_mode_readers = set()
    for module, call in calls:
        keywords = {item.arg: item.value for item in call.keywords if item.arg}
        if "input" in keywords and module == "vast_remote_session.py":
            # Reviewed binary site (R3-VAST-B): ssh stdin carries per-session service keys as
            # bytes, never path text, so no text mode and no codec may be set.
            assert ast.unparse(keywords["input"]) == "stdin"
            assert not {"text", "universal_newlines", "encoding"} & set(keywords)
            continue
        if "input" in keywords:
            assert module in {"secrets.py", "b3_cluster_smoke.py", "knowledge_curator_pin.py"}, (
                module
            )
            assert ast.unparse(keywords["input"]) == "encode_powershell_path(path)"
            assert ast.unparse(keywords["encoding"]) == "POWERSHELL_PIPE_ENCODING"
            assert "text" not in keywords and "universal_newlines" not in keywords
        for flag in ("text", "universal_newlines"):
            if flag in keywords and ast.unparse(keywords[flag]) == "True":
                assert "encoding" not in keywords
                assert "input" not in keywords
                text_mode_readers.add(module)
    # Output-only ASCII readers: `git rev-parse HEAD`, `nvidia-smi` CSV and the Linux Vast host
    # runner (fixed argv, stdin closed, `nvidia-smi` CSV and package-version JSON; no path text),
    # and the GPU preflight gate (e8c8d7eb: fixed `nvidia-smi --format=csv` argv, no input).
    assert text_mode_readers == {
        "gpu_preflight.py",
        "llama_build.py",
        "qwen_smoke.py",
        "vast_host.py",
    }


def test_dacl_script_writes_only_the_protected_dacl(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _capture(monkeypatch, tmp_path, driver)
    driver._restrict_windows_file_permissions(tmp_path / "dummy")
    script = calls[0][0][-1]
    # Owner reassignment needs WRITE_OWNER or a privilege an elevated administrator's
    # files do not grant to the process; the validator owns the owner policy instead.
    assert "SetOwner" not in script and "Owner" not in script and "SetGroup" not in script
    assert "SetAccessRuleProtection($true,$false)" in script
    # Set-Acl needs SeSecurityPrivilege when it re-applies to an already restricted file.
    assert "Set-Acl" not in script and "SetAuditRule" not in script
    assert "[System.IO.File]::SetAccessControl($p,$acl)" in script
    assert "[Security.AccessControl.FileSecurity]::new()" in script


_CURRENT = "S-1-5-21-1000-2000-3000-1001"
_RESTRICTED_DACL = f"D:P(A;;FA;;;{_CURRENT})"


@pytest.mark.parametrize("owner", ["BA", "SY", "S-1-5-18", "S-1-5-32-544", _CURRENT])
def test_validator_accepts_administrators_system_and_current_owner(owner: str) -> None:
    sddl = f"O:{owner}G:{owner}{_RESTRICTED_DACL}"
    assert SecretLoader._windows_sddl_is_restricted(sddl, _CURRENT, _CURRENT)


@pytest.mark.parametrize("owner", ["WD", "BU", "AU", "S-1-5-21-9-9-9-500", "S-1-5-32-545", "LS"])
def test_validator_refuses_every_other_owner_even_with_a_restricted_dacl(owner: str) -> None:
    sddl = f"O:{owner}G:SY{_RESTRICTED_DACL}"
    assert not SecretLoader._windows_sddl_is_restricted(sddl, _CURRENT, _CURRENT)


@pytest.mark.parametrize(
    "owner,accepted", [("BA", True), ("S-1-5-32-544", True), ("S-1-5-21-9-9-9-500", False)]
)
def test_restriction_keeps_the_assigned_owner_and_lets_the_validator_decide(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, owner: str, accepted: bool
) -> None:
    # Labelled double for an elevated-administrator runner: the OS leaves the owner as
    # BUILTIN\Administrators. Without a runner we model the post-write security state.
    path = tmp_path / "dummy"
    path.write_bytes(b"dummy")
    # Both modules branch on the platform: the driver picks the Windows writer and the
    # loader picks the Windows verifier, so both must see "nt" on every host.
    monkeypatch.setattr(driver, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(secrets_module, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(driver, "_restrict_windows_file_permissions", lambda _path: None)
    monkeypatch.setattr(
        SecretLoader,
        "_read_windows_security",
        staticmethod(lambda _path: (f"O:{owner}G:{owner}{_RESTRICTED_DACL}", _CURRENT, _CURRENT)),
    )
    if accepted:
        driver.restrict_file_permissions(path)
    else:
        with pytest.raises(driver.LauncherError, match=r"^credential_permissions_refused$"):
            driver.restrict_file_permissions(path)


@pytest.mark.skipif(os.name != "nt", reason="real OS-native Windows PowerShell pipe decoding")
@pytest.mark.parametrize("code_page", [437, 850, 1252])
def test_real_powershell_decodes_exact_path_under_a_hostile_input_code_page(
    tmp_path: Path, code_page: int
) -> None:
    # The child reads stdin with an explicit non-UTF-8 code page, as the CI runner does,
    # independent of the developer machine's console and ANSI code pages.
    # The shipped decode fragment runs unchanged; only the console reader is replaced by a
    # reader with the hostile code page, as a runner without a console would apply.
    assert acl.POWERSHELL_READ_PATH.count("[Console]::In") == 1
    script = (
        f"& {{ $r=[IO.StreamReader]::new([Console]::OpenStandardInput(),"
        f"[Text.Encoding]::GetEncoding({code_page})); "
        + acl.POWERSHELL_READ_PATH.replace("[Console]::In", "$r")
        + "; ($p.ToCharArray() | ForEach-Object { '{0:X4}' -f [int]$_ }) -join '' }"
    )
    for name in _HOSTILE_NAMES:
        path = tmp_path / name
        completed = subprocess.run(
            [str(acl.trusted_powershell()), "-NoProfile", "-NonInteractive", "-Command", script],
            input=acl.encode_powershell_path(path),
            encoding=acl.POWERSHELL_PIPE_ENCODING,
            errors=acl.POWERSHELL_PIPE_ERRORS,
            capture_output=True,
            check=True,
            timeout=60,
            env=acl.trusted_powershell_environment(),
            cwd=acl.trusted_powershell_working_directory(),
        )
        expected = "".join(
            f"{int.from_bytes(unit, 'little'):04X}"
            for unit in (
                str(path).encode("utf-16-le")[i : i + 2]
                for i in range(0, len(str(path).encode("utf-16-le")), 2)
            )
        )
        assert completed.stdout.strip() == expected
