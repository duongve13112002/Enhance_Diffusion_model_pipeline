"""One SID, two spellings: the SDDL alias and the canonical string must bind to one user.

The OS renders some account SIDs as aliases (built-in Administrator as ``LA``,
Guest ``LG``, LocalService ``LS``, NetworkService ``NS``, SYSTEM ``SY``). The native reader
derives the current SID in that same spelling and the validator trusts only that token.
"""

from __future__ import annotations

import ctypes
import os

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
    """Runs the shipped native SID-to-SDDL derivation on well-known and machine-sibling SIDs."""

    advapi = ctypes.WinDLL(  # type: ignore[attr-defined]
        "advapi32.dll", use_last_error=True, winmode=0x800
    )
    pointer = ctypes.POINTER(ctypes.c_void_p)
    advapi.ConvertStringSidToSidW.argtypes = [ctypes.c_wchar_p, pointer]
    advapi.ConvertStringSidToSidW.restype = ctypes.c_int
    functions = acl._functions()
    current_sid, _token = acl.read_current_identity()
    machine = current_sid.rsplit("-", 1)[0]
    spelled: dict[str, str] = {}
    for sid in ("S-1-5-18", "S-1-5-19", "S-1-5-20", f"{machine}-500", f"{machine}-501"):
        sid_pointer = ctypes.c_void_p()
        assert advapi.ConvertStringSidToSidW(sid, ctypes.byref(sid_pointer))
        try:
            spelled[sid] = acl._owner_spelling(functions, sid_pointer.value)
        finally:
            functions["LocalFree"](sid_pointer.value)
    assert spelled["S-1-5-18"] == "SY"
    assert spelled["S-1-5-19"] == "LS"
    assert spelled["S-1-5-20"] == "NS"
    for sid, token in spelled.items():
        assert SecretLoader._current_identity_tokens(sid, token) is not None, (sid, token)
    # On a machine account the RID 500/501 SIDs are abbreviated; on a domain-joined host the
    # same SID may stay canonical. Either spelling binds, and an alias never binds elsewhere.
    assert spelled[f"{machine}-500"] in {"LA", f"{machine}-500"}
    assert spelled[f"{machine}-501"] in {"LG", f"{machine}-501"}
