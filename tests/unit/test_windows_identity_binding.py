"""One SID, two spellings: the SDDL alias and the canonical string must bind to one user.

``Get-Acl().Sddl`` renders some account SIDs as aliases (built-in Administrator as ``LA``,
Guest ``LG``, LocalService ``LS``, NetworkService ``NS``, SYSTEM ``SY``). The probe derives
the current SID in that same spelling and the validator trusts only that derived token.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction import secrets as secrets_module
from image_correction import windows_acl_adapter as acl
from image_correction.secrets import SecretLoader

_MACHINE = "S-1-5-21-111-222-333"
_USER = f"{_MACHINE}-1001"
_RID500 = f"{_MACHINE}-500"
_RID501 = f"{_MACHINE}-501"
# Alias, the SID it stands for, and a label.
_ALIASED = [
    ("LA", _RID500),
    ("LG", _RID501),
    ("LS", "S-1-5-19"),
    ("NS", "S-1-5-20"),
]
# Every (SID, own token) pair a probe can report for a current user.
_CURRENT_USERS = [
    (_USER, _USER),
    (_RID500, "LA"),
    (_RID501, "LG"),
    ("S-1-5-19", "LS"),
    ("S-1-5-20", "NS"),
]


def _restricted(sddl: str, sid: str, token: str) -> bool:
    return SecretLoader._windows_sddl_is_restricted(sddl, sid, token)


@pytest.mark.parametrize("alias,sid", [*_ALIASED, ("SY", "S-1-5-18")])
def test_current_user_in_alias_spelling_is_accepted_as_owner_and_ace(alias: str, sid: str) -> None:
    dacl = f"D:P(A;;FA;;;{alias})"
    assert _restricted(f"O:{alias}G:SY{dacl}", sid, alias)
    # The file may keep the OS-assigned Administrators owner while the ACE names the user.
    assert _restricted(f"O:BAG:BA{dacl}", sid, alias)
    # The canonical spelling of the same user is accepted too.
    assert _restricted(f"O:{sid}G:SYD:P(A;;FA;;;{sid})", sid, alias)


@pytest.mark.parametrize(
    "alias,sid,token",
    [
        (alias, sid, token)
        for alias, _own_sid in _ALIASED
        for sid, token in _CURRENT_USERS
        if token != alias
    ],
)
def test_alias_that_belongs_to_another_account_is_refused(alias: str, sid: str, token: str) -> None:
    dacl = f"D:P(A;;FA;;;{alias})"
    assert not _restricted(f"O:BAG:BA{dacl}", sid, token)
    assert not _restricted(f"O:{alias}G:SY{dacl}", sid, token)
    assert not _restricted(f"O:BAG:BAD:P(A;;FA;;;{sid})(A;;FR;;;{alias})", sid, token)


@pytest.mark.parametrize(
    "sid,token",
    [
        (_USER, "LA"),
        ("S-1-5-19", "LA"),
        (_RID500, "LG"),
        (_RID501, "LA"),
        (_USER, "WD"),
        (_USER, "BA"),
        (_USER, "AU"),
        (_USER, "BU"),
        (_USER, ""),
        (_USER, "la"),
        (_USER, f"{_MACHINE}-1002"),
        ("not-a-sid", "not-a-sid"),
        ("", ""),
        (f"{_MACHINE}-500x", f"{_MACHINE}-500x"),
    ],
)
def test_current_identity_that_does_not_bind_refuses_everything(sid: str, token: str) -> None:
    assert not _restricted(f"O:BAG:BAD:P(A;;FA;;;{sid})", sid, token)
    assert not _restricted("O:SYG:SYD:P(A;;FA;;;SY)", sid, token)


_GOOD_SDDL = "O:BAG:BAD:P(A;;FA;;;LA)"


def _probe(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stdout: str, code: int = 0) -> None:
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=code, stdout=stdout)
    )
    monkeypatch.setattr(secrets_module, "trusted_powershell", lambda: Path("native-test-double"))
    monkeypatch.setattr(secrets_module, "trusted_powershell_environment", lambda: {})
    monkeypatch.setattr(secrets_module, "trusted_powershell_working_directory", lambda: tmp_path)


def test_probe_accepts_a_well_formed_three_line_reply(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _probe(monkeypatch, tmp_path, f"{_GOOD_SDDL}\n{_RID500}\nLA\n")
    assert SecretLoader._read_windows_security(tmp_path / "dummy") == (_GOOD_SDDL, _RID500, "LA")


@pytest.mark.parametrize(
    "stdout,code",
    [
        (f"{_GOOD_SDDL}\n{_RID500}\n", 0),
        (f"{_GOOD_SDDL}\n", 0),
        ("", 0),
        (f"{_GOOD_SDDL}\n{_RID500}\nLA\nextra\n", 0),
        (f"{_GOOD_SDDL}\n{_RID500}\ngarbage\n", 0),
        (f"{_GOOD_SDDL}\n{_RID500}\nWD\n", 0),
        (f"{_GOOD_SDDL}\n{_USER}\nLA\n", 0),
        (f"{_GOOD_SDDL}\n{_RID500}\nS-1-5-21-1-2-3-500\n", 0),
        (f"{_GOOD_SDDL}\nnot-a-sid\nnot-a-sid\n", 0),
        ("no-dacl\n" + f"{_RID500}\nLA\n", 0),
        (f"{_GOOD_SDDL}\n{_RID500}\nLA\n", 1),
    ],
)
def test_probe_output_contract_fails_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stdout: str, code: int
) -> None:
    _probe(monkeypatch, tmp_path, stdout, code)
    with pytest.raises(ValueError, match="could not be verified"):
        SecretLoader._read_windows_security(tmp_path / "dummy")


def test_probe_script_stops_on_error_and_derives_the_sddl_spelling(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    commands: list[list[str]] = []

    def run(command: list[str], **kwargs: Any) -> Any:
        commands.append(command)
        return SimpleNamespace(returncode=0, stdout=f"{_GOOD_SDDL}\n{_RID500}\nLA\n")

    _probe(monkeypatch, tmp_path, "")
    monkeypatch.setattr(subprocess, "run", run)
    SecretLoader._read_windows_security(tmp_path / "dummy")
    script = commands[0][-1]
    # A malformed stdin line must stop the script instead of printing only the SID.
    assert script.startswith("& { $ErrorActionPreference='Stop'; ")
    assert script.isascii() and acl.POWERSHELL_READ_PATH in script
    assert "RawSecurityDescriptor]::new('O:'+$identity.User.Value+'D:')" in script
    assert ".GetSddlForm('Owner').Substring(2)" in script


def test_alias_table_matches_only_the_shape_each_alias_stands_for() -> None:
    for alias, sid in [*_ALIASED, ("SY", "S-1-5-18")]:
        assert secrets_module._CURRENT_IDENTITY_ALIASES[alias].fullmatch(sid)
    assert set(secrets_module._CURRENT_IDENTITY_ALIASES) == {"SY", "LS", "NS", "LA", "LG"}
    # An alias never matches a SID of another account, nor a RID suffix inside a longer one.
    assert not secrets_module._CURRENT_IDENTITY_ALIASES["LA"].fullmatch(_USER)
    assert not secrets_module._CURRENT_IDENTITY_ALIASES["LA"].fullmatch(f"{_RID500}0")
    assert not secrets_module._CURRENT_IDENTITY_ALIASES["LA"].fullmatch(f"{_MACHINE}-4-500")


@pytest.mark.skipif(os.name != "nt", reason="real Windows SID-to-SDDL conversion")
def test_real_converter_spells_accounts_as_the_alias_table_expects() -> None:
    """Runs the shipped derivation expression through real Windows PowerShell."""

    script = (
        "& { $ErrorActionPreference='Stop'; "
        "function Token($s) { ([Security.AccessControl.RawSecurityDescriptor]::new("
        "'O:'+$s+'D:')).GetSddlForm('Owner').Substring(2) }; "
        "foreach ($s in 'S-1-5-18','S-1-5-19','S-1-5-20') { \"$s=\" + (Token $s) }; "
        "try { foreach ($u in Get-LocalUser) { if ($u.SID.Value -match '-(500|501)$') { "
        '"$($u.SID.Value)=" + (Token $u.SID.Value) } } } catch { } }'
    )
    completed = subprocess.run(
        [str(acl.trusted_powershell()), "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        encoding=acl.POWERSHELL_PIPE_ENCODING,
        errors=acl.POWERSHELL_PIPE_ERRORS,
        check=True,
        timeout=60,
        env=acl.trusted_powershell_environment(),
        cwd=acl.trusted_powershell_working_directory(),
    )
    pairs = dict(line.split("=", 1) for line in completed.stdout.split() if "=" in line)
    assert pairs["S-1-5-18"] == "SY"
    assert pairs["S-1-5-19"] == "LS"
    assert pairs["S-1-5-20"] == "NS"
    for sid, token in pairs.items():
        assert SecretLoader._current_identity_tokens(sid, token) is not None, (sid, token)
        if sid.endswith("-500"):
            assert token == "LA"
        if sid.endswith("-501"):
            assert token == "LG"
