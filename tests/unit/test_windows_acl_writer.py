"""Native Win32 DACL writer: labelled call-table double on every platform, real OS on Windows.

The double (``FakeWin32``) stands in for ``advapi32``/``kernel32`` so each documented failure,
call shape and ownership rule is checked on Linux CI too. It is never reported as live
evidence; the ``nt``-only tests call the real OS on files and identities the test owns and
compare the result with the PowerShell writers this writer replaced.
"""

from __future__ import annotations

import ast
import concurrent.futures
import ctypes
import os
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import image_correction.b3_cluster_smoke as b3_module
import image_correction.knowledge_curator_pin as pin_module
from image_correction import windows_acl_adapter as adapter
from image_correction.paths import ProjectPaths
from image_correction.secrets import SecretLoader
from tests.unit.legacy_powershell_acl_writer import write_dacl_via_powershell
from tests.unit.test_windows_native_acl import (
    SECRET_NAME,
    USER,
    FakeWin32,
    _bind_test_functions,
    _dacl_parts,
    _icacls,
    _project_with_secret,
    _sid_pointer,
    nt_only,
)

FIXED = "Secret ACL could not be verified."
WRITTEN = f"O:{USER}G:SYD:PAI(A;;FA;;;{USER})"
_PATH = Path("D:/dummy/.secrets") / SECRET_NAME


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeWin32:
    double = FakeWin32()
    monkeypatch.setattr(adapter, "_functions", lambda: double.table)
    monkeypatch.setattr(adapter, "_last_error", lambda: double.last_error)
    # The writer checks the platform up front; the double stands in for Windows on every host.
    monkeypatch.setattr(adapter, "sys", SimpleNamespace(platform="win32"))
    return double


def _closes(double: FakeWin32) -> list[int]:
    return [args[0] for name, args in double.calls if name == "CloseHandle"]


# ---- Call shape on the double ---------------------------------------------------------------


def test_double_happy_path_writes_one_protected_full_control_ace(fake: FakeWin32) -> None:
    adapter.restrict_file_to_current_user(_PATH)
    names = fake.names()
    for earlier, later in [
        ("OpenProcessToken", "IsValidSid"),
        ("IsValidSid", "GetLengthSid"),
        ("GetLengthSid", "InitializeAcl"),
        ("InitializeAcl", "AddAccessAllowedAceEx"),
        ("AddAccessAllowedAceEx", "CreateFileW"),
        ("CreateFileW", "GetFileInformationByHandle"),
        ("GetFileInformationByHandle", "SetSecurityInfo"),
        ("SetSecurityInfo", "GetNamedSecurityInfoW"),
    ]:
        assert names.index(earlier) < names.index(later), (earlier, later)
    handle, kind, information, owner, group, dacl, sacl = fake.set_args
    assert handle == fake.file_handle and kind == 1  # SE_FILE_OBJECT
    # Exactly the DACL, protected: no owner, group or SACL bit and no such pointer.
    assert information == 0x00000004 | 0x80000000
    assert owner is None and group is None and sacl is None and dacl is not None
    revision, flags, mask, sid = fake.ace
    assert (revision, flags, mask) == (2, 0, 0x001F01FF)
    assert sid == ctypes.addressof(fake.sid_buffer)  # the token's own SID, not a copy of text
    inspected = next(args for name, args in fake.calls if name == "GetFileInformationByHandle")
    assert inspected == (handle,)  # the handle that was checked is the handle that was written
    assert fake.acl_size == 44  # 8 header + 8 fixed + 28 SID, already DWORD aligned
    # The read-back goes through the reader's own request: owner, group and DACL only.
    request = next(args for name, args in fake.calls if name == "GetNamedSecurityInfoW")
    assert request == (str(_PATH), 1, 0x7)


def test_the_file_handle_and_both_tokens_close_once_each_and_in_order(fake: FakeWin32) -> None:
    adapter.restrict_file_to_current_user(_PATH)
    # inner token (read-back identity), then the file, then the outer token whose buffer holds
    # the SID: the SID outlives the ACE add and the write.
    assert _closes(fake) == [fake.token_value, fake.file_handle, fake.token_value]
    assert fake.bad_frees == [] and fake.live == {}
    assert len([n for n in fake.names() if n == "LocalFree"]) == 4  # four OS roots, nothing else


def test_the_file_is_opened_for_exactly_the_rights_the_write_needs(fake: FakeWin32) -> None:
    adapter.restrict_file_to_current_user(_PATH)
    path, access, share, security, disposition, flags = next(
        args for name, args in fake.calls if name == "CreateFileW"
    )
    assert path == str(_PATH) and security is None and disposition == 3  # OPEN_EXISTING
    assert access == 0x00020000 | 0x00040000 | 0x00000080  # READ_CONTROL, WRITE_DAC, attributes
    # No data access, DELETE, ACCESS_SYSTEM_SECURITY, GENERIC_READ/WRITE/ALL.
    assert not access & (0x00010000 | 0x01000000 | 0x80000000 | 0x40000000 | 0x10000000)
    assert share == 0x7  # a non-exclusive open: it adds no failure and pins nothing anyway
    # The final component is never followed, and a directory cannot be opened by accident.
    assert flags == 0x00200000 and not flags & 0x02000000


def test_a_sid_is_checked_before_it_is_measured_and_sizes_the_acl(fake: FakeWin32) -> None:
    fake.sid_length = 68
    adapter.restrict_file_to_current_user(_PATH)
    assert fake.acl_size == 8 + 8 + 68 and fake.acl_size % 4 == 0


def test_the_writer_starts_no_process_and_reads_no_environment(
    fake: FakeWin32, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*_a: Any, **_kw: Any) -> Any:
        raise AssertionError("the writer started a process")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(os, "system", forbidden)
    adapter.restrict_file_to_current_user(_PATH)


# ---- Refusals -------------------------------------------------------------------------------


def _readback(text: str) -> Callable[[FakeWin32], None]:
    return lambda f: setattr(f, "after_write", text)


def _error_status_with_good_dacl(double: FakeWin32, status: int) -> None:
    double.override["SetSecurityInfo"] = status
    double.write_on_error = True  # the read-back would pass: only the status can refuse


def _structured_alias(double: FakeWin32) -> None:
    # An "alias" that carries SDDL structure would let the expected trustee spell a second ACE.
    double.text["owner"] = "O:SY)(A;;FA;;;WD"
    double.after_write = f"O:{USER}G:SYD:PAI(A;;FA;;;SY)(A;;FA;;;WD)"


WRITE_FAILURES: dict[str, Callable[[FakeWin32], None]] = {
    **{
        f"set_status_{code}": (lambda f, c=code: _error_status_with_good_dacl(f, c))
        for code in (2, 5, 1307, 1314, 0x80000000)
    },
    "open_returns_none": lambda f: f.override.update(CreateFileW=None),
    "open_returns_zero": lambda f: f.override.update(CreateFileW=0),
    "open_returns_invalid_handle_value": lambda f: f.override.update(
        CreateFileW=adapter._INVALID_HANDLE_VALUE
    ),
    "file_information_fails": lambda f: f.override.update(GetFileInformationByHandle=0),
    "directory": lambda f: setattr(f, "file_attributes", 0x10),
    "reparse_point": lambda f: setattr(f, "file_attributes", 0x400),
    "reparse_point_with_archive": lambda f: setattr(f, "file_attributes", 0x420),
    "directory_reparse_point": lambda f: setattr(f, "file_attributes", 0x410),
    "links_zero": lambda f: setattr(f, "file_links", 0),
    "links_two": lambda f: setattr(f, "file_links", 2),
    "links_huge": lambda f: setattr(f, "file_links", 0xFFFFFFFF),
    "invalid_sid": lambda f: f.override.update(IsValidSid=0),
    **{
        f"sid_length_{length}": (lambda f, n=length: f.override.update(GetLengthSid=n))
        for length in (0, 7, 69, 1 << 31, 0xFFFFFFFF)
    },
    "initialize_acl_fails": lambda f: f.override.update(InitializeAcl=0),
    "add_ace_fails": lambda f: f.override.update(AddAccessAllowedAceEx=0),
    "close_fails": lambda f: f.override.update(CloseHandle=0),
    # Only the file handle fails to close: the write itself was fine and is still refused.
    "close_of_the_file_handle_fails": lambda f: setattr(f, "fail_close", {f.file_handle}),
    "readback_alias_with_sddl_structure": _structured_alias,
    "open_token_fails": lambda f: f.override.update(OpenProcessToken=0),
    "token_handle_zero": lambda f: setattr(f, "token_value", 0),
    "token_sizing_error": lambda f: setattr(f, "sizing_error", 5),
    "token_second_call_fails": lambda f: f.override.update(second=0),
    "token_sid_null": lambda f: setattr(f, "null_sid", True),
    "sid_text_fails": lambda f: f.override.update(ConvertSidToStringSidW=0),
    "owner_spelling_fails": lambda f: f.override.update(SetSecurityDescriptorOwner=0),
    # The write "succeeded" (status 0), but the descriptor the OS now reports is not exactly
    # one protected full-control ACE for the current user: success is never a status code.
    "readback_unchanged_by_the_write": _readback(f"O:{USER}G:SYD:PAI(A;;FA;;;SY)(A;;FA;;;{USER})"),
    "readback_extra_system_ace": _readback(f"O:{USER}G:SYD:PAI(A;;FA;;;{USER})(A;;FA;;;SY)"),
    "readback_extra_everyone_ace": _readback(f"O:{USER}G:SYD:PAI(A;;FA;;;{USER})(A;;FR;;;WD)"),
    "readback_leading_extra_ace": _readback(f"O:{USER}G:SYD:PAI(A;;FR;;;WD)(A;;FA;;;{USER})"),
    "readback_duplicate_ace": _readback(f"O:{USER}G:SYD:PAI(A;;FA;;;{USER})(A;;FA;;;{USER})"),
    "readback_unprotected_dacl": _readback(f"O:{USER}G:SYD:AI(A;;FA;;;{USER})"),
    "readback_no_flags": _readback(f"O:{USER}G:SYD:(A;;FA;;;{USER})"),
    "readback_auto_inherit_required": _readback(f"O:{USER}G:SYD:PAR(A;;FA;;;{USER})"),
    "readback_lowercase_flags": _readback(f"O:{USER}G:SYD:pai(A;;FA;;;{USER})"),
    "readback_generic_all": _readback(f"O:{USER}G:SYD:PAI(A;;GA;;;{USER})"),
    "readback_numeric_rights": _readback(f"O:{USER}G:SYD:PAI(A;;0x1f01ff;;;{USER})"),
    "readback_read_only": _readback(f"O:{USER}G:SYD:PAI(A;;FR;;;{USER})"),
    "readback_container_inherit": _readback(f"O:{USER}G:SYD:PAI(A;OICI;FA;;;{USER})"),
    "readback_inherited_ace": _readback(f"O:{USER}G:SYD:PAI(A;ID;FA;;;{USER})"),
    "readback_deny_ace": _readback(f"O:{USER}G:SYD:PAI(D;;FA;;;{USER})"),
    "readback_other_trustee": _readback(f"O:{USER}G:SYD:PAI(A;;FA;;;SY)"),
    "readback_user_prefix_only": _readback(f"O:{USER}G:SYD:PAI(A;;FA;;;{USER}9)"),
    "readback_trailing_text": _readback(f"O:{USER}G:SYD:PAI(A;;FA;;;{USER})S:"),
    "readback_second_dacl_section": _readback(f"O:{USER}G:SYD:PAI(A;;FA;;;{USER})D:P"),
    "readback_null_dacl": _readback(f"O:{USER}G:SYD:PNO_ACCESS_CONTROL"),
    "readback_empty_dacl": _readback(f"O:{USER}G:SYD:P"),
    "readback_no_dacl": _readback(f"O:{USER}G:SY"),
    "readback_no_group": _readback(f"O:{USER}D:PAI(A;;FA;;;{USER})"),
    "readback_no_owner": _readback(f"G:SYD:PAI(A;;FA;;;{USER})"),
    "readback_callback_ace": _readback(f'O:{USER}G:SYD:PAI(XA;;FA;;;{USER};(@User.Title=="x"))'),
    "readback_conversion_fails": lambda f: f.override.update(
        ConvertSecurityDescriptorToStringSecurityDescriptorW=0
    ),
    "readback_non_ascii": _readback(f"O:{USER}G:SYD:PAI(A;;FA;;;{USER})\u00e9"),
}


@pytest.mark.parametrize("scenario", WRITE_FAILURES)
def test_every_write_failure_is_the_fixed_refusal_and_closes_the_handle(
    fake: FakeWin32, scenario: str
) -> None:
    WRITE_FAILURES[scenario](fake)
    with pytest.raises(ValueError) as error:
        adapter.restrict_file_to_current_user(_PATH)
    assert str(error.value) == FIXED and error.value.args == (FIXED,)
    assert error.value.__cause__ is None and error.value.__context__ is None
    assert SECRET_NAME not in repr(error.value)
    assert fake.bad_frees == []
    if scenario != "close_fails":
        # A handle that was opened is closed exactly once, on every refusal path.
        opened_file = fake.file_handle in fake.opened
        assert fake.closed.count(fake.file_handle) == (1 if opened_file else 0)
    if scenario.startswith(("readback_", "set_status_")):
        assert "SetSecurityInfo" in fake.names()


@pytest.mark.parametrize("value", [None, 0, adapter._INVALID_HANDLE_VALUE])
def test_a_failed_open_is_refused_and_its_value_is_never_used_as_a_handle(
    fake: FakeWin32, value: int | None
) -> None:
    fake.override["CreateFileW"] = value
    with pytest.raises(ValueError, match="could not be verified"):
        adapter.restrict_file_to_current_user(_PATH)
    assert "SetSecurityInfo" not in fake.names()
    assert "GetFileInformationByHandle" not in fake.names()
    # Only the token is closed: INVALID_HANDLE_VALUE would otherwise be passed on as a handle.
    assert _closes(fake) == [fake.token_value]


def test_a_refused_file_kind_never_reaches_the_write(fake: FakeWin32) -> None:
    for attributes, links in ((0x10, 1), (0x400, 1), (0x20, 2)):
        fake.calls.clear()
        fake.file_attributes, fake.file_links = attributes, links
        with pytest.raises(ValueError):
            adapter.restrict_file_to_current_user(_PATH)
        assert "SetSecurityInfo" not in fake.names()
        assert fake.names().count("CreateFileW") == 1


@pytest.mark.parametrize("status", [2, 5, 1307, 0x80000000, 0xFFFFFFFF, 1])
def test_a_truthy_status_is_a_failure_not_a_success(fake: FakeWin32, status: int) -> None:
    # SetSecurityInfo returns an error code, so 0 is success and every other value is not.
    _error_status_with_good_dacl(fake, status)
    with pytest.raises(ValueError, match="could not be verified"):
        adapter.restrict_file_to_current_user(_PATH)


@pytest.mark.parametrize(
    "raised",
    [
        OSError("private-os"),
        ValueError("private-value"),
        TypeError("private-type"),
        OverflowError("private-overflow"),
        AttributeError("private-attribute"),
        ctypes.ArgumentError("private-argument"),
    ],
)
@pytest.mark.parametrize(
    "function",
    [
        "CreateFileW",
        "GetFileInformationByHandle",
        "SetSecurityInfo",
        "InitializeAcl",
        "AddAccessAllowedAceEx",
        "IsValidSid",
        "GetLengthSid",
        "OpenProcessToken",
    ],
)
def test_ctypes_layer_errors_become_the_fixed_refusal_with_no_context(
    fake: FakeWin32, raised: Exception, function: str
) -> None:
    def explode(*_args: Any) -> Any:
        raise raised

    fake.table[function] = explode
    with pytest.raises(ValueError) as error:
        adapter.restrict_file_to_current_user(_PATH)
    assert str(error.value) == FIXED and error.value.args == (FIXED,)
    assert error.value.__cause__ is None and error.value.__context__ is None
    assert "private" not in repr(error.value)
    # Whatever was opened before the failure is closed again.
    if fake.file_handle in fake.opened:
        assert fake.closed.count(fake.file_handle) == 1


@pytest.mark.parametrize("bad", ["", "with\x00nul", b"bytes-path", 7, None])
def test_unusable_paths_are_refused_before_any_win32_call(fake: FakeWin32, bad: Any) -> None:
    with pytest.raises(ValueError, match="could not be verified"):
        adapter.restrict_file_to_current_user(bad)
    assert fake.calls == []


@pytest.mark.parametrize("lone", ["\ud800", "a\udfffb", "dummy \udc80 name"])
def test_a_path_with_a_lone_surrogate_gets_the_fixed_refusal(fake: FakeWin32, lone: str) -> None:
    def encode(path: str, *_rest: Any) -> Any:
        path.encode("utf-16-le")  # what ctypes does for a wide string: a lone surrogate fails
        return fake.file_handle

    fake.table["CreateFileW"] = encode
    with pytest.raises(ValueError) as error:
        adapter.restrict_file_to_current_user(lone)
    assert str(error.value) == FIXED and error.value.__context__ is None


@pytest.mark.parametrize("scenario", [*WRITE_FAILURES, "ok"])
def test_failures_never_carry_the_path_or_a_win32_code(
    fake: FakeWin32, caplog: pytest.LogCaptureFixture, scenario: str
) -> None:
    if scenario != "ok":
        WRITE_FAILURES[scenario](fake)
    try:
        adapter.restrict_file_to_current_user(_PATH)
    except ValueError as error:
        shown = str(error) + repr(error) + repr(error.args)
        assert SECRET_NAME not in shown and USER not in shown
        assert error.__cause__ is None and error.__context__ is None
    assert SECRET_NAME not in caplog.text and USER not in caplog.text


def test_the_loader_policy_accepts_what_the_double_reports_after_a_write(fake: FakeWin32) -> None:
    adapter.restrict_file_to_current_user(_PATH)
    sddl, sid, token = SecretLoader._read_windows_security(_PATH)
    assert sddl == WRITTEN and SecretLoader._windows_sddl_is_restricted(sddl, sid, token)


@pytest.mark.parametrize("flags", ["P", "PAI"])
@pytest.mark.parametrize("trustee", [USER, "LA"])
def test_both_flag_spellings_and_the_os_alias_of_the_current_user_are_accepted(
    fake: FakeWin32, flags: str, trustee: str
) -> None:
    fake.text["owner"] = f"O:{trustee}"
    fake.after_write = f"O:{USER}G:SYD:{flags}(A;;FA;;;{trustee})"
    adapter.restrict_file_to_current_user(_PATH)  # the alias binds only as the OS spelled it


def test_an_alias_the_os_did_not_derive_for_this_sid_is_refused(fake: FakeWin32) -> None:
    fake.after_write = f"O:{USER}G:SYD:PAI(A;;FA;;;LA)"  # the owner spelling stays the SID
    with pytest.raises(ValueError, match="could not be verified"):
        adapter.restrict_file_to_current_user(_PATH)


# ---- Platform and structure -----------------------------------------------------------------


def test_off_windows_the_writer_refuses_without_touching_win32_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(adapter, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(adapter, "_BOUND", None)
    with pytest.raises(ValueError, match=r"^Windows ACL adapter is unavailable\.$"):
        adapter.restrict_file_to_current_user("x.token")
    assert adapter._BOUND is None


def test_the_file_information_structure_is_52_bytes() -> None:
    assert ctypes.sizeof(adapter._ByHandleFileInformation) == 52  # 13 DWORDs
    fields = [name for name, *_rest in adapter._ByHandleFileInformation._fields_]
    assert fields[0] == "attributes" and fields[-3:] == ["links", "index_high", "index_low"]


def test_the_writer_rows_of_the_signature_table_are_pointer_wide() -> None:
    table = adapter._SIGNATURES
    # Every handle, pointer and SID is a raw address; none is a 32-bit kind.
    assert table["CreateFileW"] == (
        "kernel32",
        ("wstr", "uint32", "uint32", "void_p", "uint32", "uint32", "void_p"),
        "void_p",
    )
    assert table["SetSecurityInfo"] == (
        "advapi32",
        ("void_p", "int", "uint32", "void_p", "void_p", "void_p", "void_p"),
        "uint32",  # an error code, not a BOOL
    )
    assert table["GetFileInformationByHandle"] == ("kernel32", ("void_p", "void_p"), "int")
    assert table["IsValidSid"] == ("advapi32", ("void_p",), "int")
    assert table["GetLengthSid"] == ("advapi32", ("void_p",), "uint32")
    assert table["InitializeAcl"] == ("advapi32", ("void_p", "uint32", "uint32"), "int")
    assert table["AddAccessAllowedAceEx"] == (
        "advapi32",
        ("void_p", "uint32", "uint32", "uint32", "void_p"),
        "int",
    )
    for banned in ("OpenThreadToken", "SetNamedSecurityInfoW", "ConvertStringSidToSidW"):
        assert banned not in table


def test_the_writer_constants_are_the_documented_win32_values() -> None:
    assert adapter._PROTECTED_DACL_SECURITY_INFORMATION == 0x80000000
    assert adapter._FILE_ALL_ACCESS == 0x001F01FF and adapter._NO_ACE_FLAGS == 0
    assert adapter._ACL_REVISION == 2 and (adapter._ACL_HEADER_BYTES, adapter._ACE_FIXED_BYTES) == (
        8,
        8,
    )
    assert (adapter._SID_MIN_BYTES, adapter._SID_MAX_BYTES) == (8, 8 + 15 * 4)
    assert adapter._FILE_FLAG_OPEN_REPARSE_POINT == 0x00200000
    assert ctypes.c_void_p(-1).value == adapter._INVALID_HANDLE_VALUE
    assert adapter._WRITTEN_DACL_FLAGS == ("P", "PAI")


def _function_source(name: str) -> str:
    source = Path(adapter.__file__).read_text(encoding="utf-8")
    node = next(n for n in ast.parse(source).body if getattr(n, "name", "") == name)
    segment = ast.get_source_segment(source, node)
    assert segment is not None
    return segment


_WRITER_FUNCTIONS = (
    "_sddl_token_is_plain",
    "_written_dacl_is_exact",
    "_build_current_user_dacl",
    "_require_plain_file",
    "_write_current_user_dacl",
    "restrict_file_to_current_user",
)


def test_the_writer_never_frees_touches_the_owner_or_uses_a_thread_token() -> None:
    for name in _WRITER_FUNCTIONS:
        source = _function_source(name)
        # The ACL is a Python buffer: freeing it with LocalFree would corrupt the heap.
        assert "LocalFree" not in source, name
        assert "OpenThreadToken" not in source and "subprocess" not in source, name
        assert "SetNamedSecurityInfo" not in source and "environ" not in source, name
    write = ast.parse(_function_source("_write_current_user_dacl"))
    identifiers = {n.id for n in ast.walk(write) if isinstance(n, ast.Name)}
    for banned in (
        "_OWNER_SECURITY_INFORMATION",
        "_GROUP_SECURITY_INFORMATION",
        "_FILE_SECURITY_INFORMATION",
    ):
        assert banned not in identifiers, banned
    assert "_FILE_FLAG_OPEN_REPARSE_POINT" in identifiers
    assert not [i for i in identifiers if "BACKUP" in i or "SYNCHRONIZE" in i]
    # SetSecurityInfo(handle, kind, DACL | PROTECTED, owner=None, group=None, acl, sacl=None)
    (call,) = (
        n
        for n in ast.walk(write)
        if isinstance(n, ast.Call) and ast.unparse(n.func) == "functions['SetSecurityInfo']"
    )
    assert [ast.unparse(a) for a in call.args] == [
        "handle",
        "_SE_FILE_OBJECT",
        "_DACL_SECURITY_INFORMATION | _PROTECTED_DACL_SECURITY_INFORMATION",
        "None",
        "None",
        "acl",
        "None",
    ]


def test_the_adapter_module_names_no_powershell_and_the_deleted_helpers_are_gone() -> None:
    source = Path(adapter.__file__).read_text(encoding="utf-8").lower()
    assert "powershell" not in source and "subprocess" not in source
    for name in (
        "POWERSHELL_DACL_WRITE_TIMEOUT_SECONDS",
        "POWERSHELL_PIPE_ENCODING",
        "POWERSHELL_PIPE_ERRORS",
        "POWERSHELL_READ_PATH",
        "encode_powershell_path",
        "trusted_powershell",
        "trusted_powershell_environment",
        "trusted_powershell_working_directory",
        "_system_directory",
        "_PATH_CHARACTERS",
    ):
        assert not hasattr(adapter, name), name


_DELETED_NAMES = (
    "POWERSHELL_DACL_WRITE_TIMEOUT_SECONDS",
    "POWERSHELL_PIPE_ENCODING",
    "POWERSHELL_PIPE_ERRORS",
    "POWERSHELL_READ_PATH",
    "encode_powershell_path",
    "trusted_powershell",
)


def test_no_production_file_references_powershell_or_the_deleted_names() -> None:
    root = Path(adapter.__file__).resolve().parents[2]
    assert (root / "src" / "image_correction").is_dir()
    suffixes = {".py", ".ps1", ".sh", ".md", ".json", ".yaml", ".yml", ".toml", ".txt"}
    for tree in ("src", "scripts", "tools"):
        directory = root / tree
        if not directory.is_dir():
            continue
        for path in directory.rglob("*"):
            if not path.is_file() or path.suffix not in suffixes or "__pycache__" in path.parts:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for name in _DELETED_NAMES:
                assert name not in text, (path.relative_to(root), name)
            if tree == "src":
                assert "powershell" not in text.lower(), path.relative_to(root)


def test_both_callers_use_the_native_writer_and_keep_the_posix_branch() -> None:
    for module, function, posix in (
        (b3_module, "_restrict_windows_file_permissions", "restrict_file_permissions"),
        (pin_module, "_restrict_windows_permissions", "_restrict_permissions"),
    ):
        source = Path(module.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        body = next(n for n in tree.body if getattr(n, "name", "") == function)
        calls = [ast.unparse(n.func) for n in ast.walk(body) if isinstance(n, ast.Call)]
        assert calls == ["restrict_file_to_current_user"], (module.__name__, calls)
        chooser = ast.get_source_segment(
            source, next(n for n in tree.body if getattr(n, "name", "") == posix)
        )
        assert chooser is not None and "chmod(0o600)" in chooser
        assert "subprocess" not in chooser.replace("subprocess.SubprocessError", "")


# ---- Sizing properties ----------------------------------------------------------------------


@settings(deadline=None)
@given(length=st.integers(min_value=0, max_value=2**32 - 1))
def test_property_the_acl_is_sized_aligned_and_only_for_a_valid_sid_length(length: int) -> None:
    double = FakeWin32()
    double.sid_length = length
    sid = ctypes.addressof(double.sid_buffer)
    if adapter._SID_MIN_BYTES <= length <= adapter._SID_MAX_BYTES:
        buffer = adapter._build_current_user_dacl(double.table, sid)
        assert double.acl_size == len(buffer) and double.acl_size % 4 == 0
        assert 16 + length <= double.acl_size < 16 + length + 4  # holds the ACE, wastes < DWORD
        assert double.ace == (2, 0, 0x001F01FF, sid)
    else:
        with pytest.raises(ValueError):
            adapter._build_current_user_dacl(double.table, sid)
        assert "InitializeAcl" not in double.names()  # nothing is allocated for a bad length


@settings(deadline=None)
@given(
    names=st.lists(st.sampled_from(sorted(set(WRITE_FAILURES) - {"close_fails"})), max_size=3),
)
def test_property_any_failing_combination_refuses_and_closes_every_opened_handle(
    names: list[str],
) -> None:
    double = FakeWin32()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(adapter, "_functions", lambda: double.table)
        patch.setattr(adapter, "_last_error", lambda: double.last_error)
        patch.setattr(adapter, "sys", SimpleNamespace(platform="win32"))
        for name in names:
            WRITE_FAILURES[name](double)
        try:
            adapter.restrict_file_to_current_user(_PATH)
        except ValueError as error:
            assert str(error) == FIXED
        else:
            # Success only when none of the injected faults changed the verdict.
            assert double.text["file"] == WRITTEN
    for handle in double.opened - {0}:  # a zero handle is not a handle: nothing to close
        assert double.closed.count(handle) >= 1
    assert double.bad_frees == []


# ---- Callers: refusals reach the fixed errors and clean up ----------------------------------


@pytest.mark.parametrize("error", [OSError("private"), ValueError("private")])
def test_b3_maps_a_native_write_failure_to_its_fixed_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def fail(_path: Path) -> None:
        raise error

    path = tmp_path / "dummy"
    path.write_bytes(b"dummy")
    monkeypatch.setattr(b3_module, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(b3_module, "restrict_file_to_current_user", fail)
    with pytest.raises(b3_module.LauncherError, match=r"^credential_permissions_refused$"):
        b3_module.restrict_file_permissions(path)


# ---- Real Windows ---------------------------------------------------------------------------

_NAMES = ["plain.token", "dummy \u00fc ' \U0001f600.token"]


def _read(path: Path) -> tuple[str, str, str]:
    return SecretLoader._read_windows_security(path)


def _accepted(path: Path) -> bool:
    return SecretLoader._windows_sddl_is_restricted(*_read(path))


def _reset(*paths: Path) -> None:
    for path in paths:
        if path.exists():
            _icacls(path, "/reset")


@nt_only
@pytest.mark.parametrize("name", _NAMES)
def test_real_write_purges_inherited_rules_and_keeps_owner_and_group(
    tmp_path: Path, name: str
) -> None:
    directory = tmp_path / "inherits"
    directory.mkdir()
    path = directory / name
    try:
        _icacls(directory, "/grant", "*S-1-1-0:(OI)(CI)(R)", "/grant", "*S-1-5-11:(OI)(CI)(R)")
        _icacls(directory, "/grant", "*S-1-5-32-545:(OI)(CI)(R)")
        path.write_bytes(b"dummy-test-owned-key")
        before, sid, token = _read(path)
        assert ";;;WD)" in before and not _accepted(path)
        adapter.restrict_file_to_current_user(path)
        after, sid_after, token_after = _read(path)
        assert (sid_after, token_after) == (sid, token)
        owner_before, group_before, _flags, _aces = _dacl_parts(before)
        owner_after, group_after, flags_after, aces_after = _dacl_parts(after)
        assert (owner_after, group_after) == (owner_before, group_before)
        assert flags_after in {"P", "PAI"}
        assert aces_after in ([f"(A;;FA;;;{sid})"], [f"(A;;FA;;;{token})"])
        for broad in ("WD", "BU", "AU"):
            assert f";;;{broad})" not in after
        assert _accepted(path)
    finally:
        _reset(path, directory)


@nt_only
def test_real_write_replaces_explicit_system_administrators_and_deny_entries(
    tmp_path: Path,
) -> None:
    path = tmp_path / "explicit.token"
    path.write_bytes(b"dummy")
    try:
        _icacls(path, "/grant", "*S-1-5-18:(F)", "/grant", "*S-1-5-32-544:(F)")
        _icacls(path, "/grant", "*S-1-5-32-545:(R)", "/deny", "*S-1-1-0:(WEA)")
        assert "(D;" in _read(path)[0]
        adapter.restrict_file_to_current_user(path)
        after, sid, token = _read(path)
        assert _dacl_parts(after)[3] in ([f"(A;;FA;;;{sid})"], [f"(A;;FA;;;{token})"])
        assert ";;;SY)" not in after and ";;;BA)" not in after and "(D;" not in after
        assert _accepted(path)
    finally:
        _reset(path)


@nt_only
def test_real_write_is_idempotent_and_the_loader_reads_the_value(tmp_path: Path) -> None:
    paths, secret = _project_with_secret(tmp_path)
    try:
        adapter.restrict_file_to_current_user(secret)
        first = adapter.read_file_sddl(secret)
        adapter.restrict_file_to_current_user(secret)
        assert adapter.read_file_sddl(secret) == first
        assert SecretLoader(paths).load(".secrets/dummy.token").value == "dummy-value"
        assert SecretLoader(paths).validate_file(".secrets/dummy.token") == secret
    finally:
        _reset(secret, secret.parent)


@nt_only
def test_real_write_ace_is_one_byte_exact_full_control_entry(tmp_path: Path) -> None:
    advapi = _bind_test_functions()
    functions = adapter._functions()
    sid_text = "S-1-5-21-111-222-333-1001"
    pointer = _sid_pointer(advapi, sid_text)
    try:
        sid_bytes = ctypes.string_at(pointer.value, functions["GetLengthSid"](pointer.value))
        buffer = adapter._build_current_user_dacl(functions, pointer.value)
        raw = bytes(buffer)
        assert raw[0] == 2 and int.from_bytes(raw[2:4], "little") == len(raw)  # revision, size
        assert int.from_bytes(raw[4:6], "little") == 1  # exactly one ACE
        assert raw[8] == 0 and raw[9] == 0  # ACCESS_ALLOWED_ACE_TYPE, no inheritance flags
        assert int.from_bytes(raw[10:12], "little") == 8 + len(sid_bytes)
        assert int.from_bytes(raw[12:16], "little") == 0x001F01FF
        assert raw[16 : 16 + len(sid_bytes)] == sid_bytes and not any(raw[16 + len(sid_bytes) :])
    finally:
        functions["LocalFree"](pointer.value)


@nt_only
@settings(deadline=None)
@given(
    parts=st.lists(st.integers(min_value=0, max_value=2**32 - 1), min_size=1, max_size=15),
    authority=st.integers(min_value=0, max_value=2**32 - 1),
)
def test_real_property_acl_builds_for_every_sub_authority_count(
    parts: list[int], authority: int
) -> None:
    advapi = _bind_test_functions()
    functions = adapter._functions()
    text = "S-1-" + str(authority) + "-" + "-".join(str(part) for part in parts)
    pointer = ctypes.c_void_p()
    if not advapi.ConvertStringSidToSidW(text, ctypes.byref(pointer)):
        return  # the OS refuses a text form (for example a reserved authority): nothing to size
    try:
        length = functions["GetLengthSid"](pointer.value)
        assert length == 8 + 4 * len(parts) and length <= adapter._SID_MAX_BYTES
        buffer = adapter._build_current_user_dacl(functions, pointer.value)
        assert len(buffer) % 4 == 0 and len(buffer) == 16 + length
        assert int.from_bytes(bytes(buffer)[4:6], "little") == 1
    finally:
        functions["LocalFree"](pointer.value)


@nt_only
def test_real_write_refuses_directory_hard_link_and_leaves_the_dacl_alone(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "a-directory"
    directory.mkdir()
    first = tmp_path / "first.token"
    first.write_bytes(b"dummy")
    second = tmp_path / "second.token"
    os.link(first, second)
    try:
        for target in (directory, first, second):
            before = adapter.read_file_sddl(target)
            with pytest.raises(ValueError) as error:
                adapter.restrict_file_to_current_user(target)
            assert str(error.value) == FIXED
            assert adapter.read_file_sddl(target) == before
        os.unlink(second)
        adapter.restrict_file_to_current_user(first)  # one name left: allowed again
    finally:
        _reset(first, directory)


@nt_only
def test_real_write_refuses_a_junction_and_a_device_name(tmp_path: Path) -> None:
    target = tmp_path / "real-directory"
    target.mkdir()
    junction = tmp_path / "junction"
    completed = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction), str(target)], capture_output=True, timeout=60
    )
    assert completed.returncode == 0
    try:
        before = adapter.read_file_sddl(target)
        with pytest.raises(ValueError, match="could not be verified"):
            adapter.restrict_file_to_current_user(junction)
        assert adapter.read_file_sddl(target) == before
    finally:
        os.rmdir(junction)
    for device in ("NUL", "\\\\.\\NUL", "CON", "missing-dummy.token"):
        with pytest.raises(ValueError, match="could not be verified"):
            adapter.restrict_file_to_current_user(device)


@nt_only
def test_real_write_refuses_a_file_symlink_and_leaves_the_target_alone(tmp_path: Path) -> None:
    target = tmp_path / "target.token"
    target.write_bytes(b"dummy")
    link = tmp_path / "link.token"
    try:
        os.symlink(target, link)
    except OSError:
        pytest.skip("creating a symbolic link needs a privilege this account does not hold")
    before = adapter.read_file_sddl(target)
    with pytest.raises(ValueError, match="could not be verified"):
        adapter.restrict_file_to_current_user(link)
    assert adapter.read_file_sddl(target) == before


@nt_only
def test_real_write_refuses_a_file_that_denies_synchronize_to_its_user(tmp_path: Path) -> None:
    # Deliberate tightening (PM Q1): the handle-based write needs SYNCHRONIZE and
    # FILE_READ_ATTRIBUTES, which CreateFileW adds itself. The PowerShell writer opened the
    # file by name with WRITE_DAC only and succeeded; this one fails closed with the fixed text.
    path = tmp_path / "denied.token"
    path.write_bytes(b"dummy")
    try:
        _icacls(path, "/deny", "*S-1-1-0:(W)")
        before = adapter.read_file_sddl(path)
        with pytest.raises(ValueError) as error:
            adapter.restrict_file_to_current_user(path)
        assert str(error.value) == FIXED
        assert adapter.read_file_sddl(path) == before
    finally:
        _reset(path)


@nt_only
def test_real_write_is_not_blocked_by_an_exclusive_reader(tmp_path: Path) -> None:
    path = tmp_path / "held.token"
    path.write_bytes(b"dummy")
    kernel = ctypes.WinDLL("kernel32.dll", use_last_error=True)  # type: ignore[attr-defined]
    kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, *[ctypes.c_uint32] * 2, ctypes.c_void_p]
    kernel.CreateFileW.argtypes += [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    kernel.CreateFileW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    # GENERIC_READ with no sharing at all: nobody else may open the file while this is held.
    generic_read, no_share, open_existing = 0x80000000, 0, 3
    handle = kernel.CreateFileW(str(path), generic_read, no_share, None, open_existing, 0, None)
    assert handle not in (None, adapter._INVALID_HANDLE_VALUE)
    try:
        adapter.restrict_file_to_current_user(path)
        assert _accepted(path)
    finally:
        kernel.CloseHandle(handle)
        _reset(path)


@nt_only
def test_real_write_ignores_a_hostile_environment_and_starts_no_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "environment-probe.token"
    path.write_bytes(b"dummy")
    hostile = tmp_path / "hostile"
    hostile.mkdir()
    (hostile / "powershell.exe").write_bytes(b"must-not-execute")
    for key in ("SYSTEMROOT", "SystemRoot", "PSModulePath", "PATH", "WINDIR", "TEMP", "TMP"):
        monkeypatch.setenv(key, str(hostile))
    monkeypatch.chdir(hostile)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: pytest.fail("started a process"))
    monkeypatch.setattr(os, "system", lambda *a, **kw: pytest.fail("started a process"))
    try:
        adapter.restrict_file_to_current_user(path)
        assert _accepted(path)
    finally:
        monkeypatch.undo()
        _reset(path)


@nt_only
def test_real_write_from_many_threads_binds_once_and_restricts_every_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(adapter, "_BOUND", None)
    paths = []
    for index in range(24):
        path = tmp_path / f"{index}.token"
        path.write_bytes(b"dummy")
        paths.append(path)
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            list(pool.map(adapter.restrict_file_to_current_user, paths))
        assert all(_accepted(path) for path in paths)
        assert len({adapter.read_file_sddl(path) for path in paths}) == 1
    finally:
        _reset(*paths)


@nt_only
def test_real_long_path_writes_or_refuses_with_the_fixed_error(tmp_path: Path) -> None:
    long_directory = "\\\\?\\" + str(tmp_path) + "\\" + "\\".join(["d" * 40] * 8)
    os.makedirs(long_directory, exist_ok=True)
    long_file = long_directory + "\\key.token"
    with open(long_file, "wb") as stream:
        stream.write(b"dummy")
    plain = long_file[4:]
    assert len(plain) > 260
    for candidate in (long_file, plain):
        try:
            adapter.restrict_file_to_current_user(candidate)
        except ValueError as error:
            assert str(error) == FIXED
        else:
            assert adapter.read_file_sddl(candidate).count("(A;") == 1


@nt_only
def test_real_callers_write_a_loader_accepted_file(tmp_path: Path) -> None:
    root = tmp_path / "test-owned-root"
    directory = root / ".secrets"
    directory.mkdir(parents=True)
    paths = []
    try:
        _icacls(directory, "/grant", "*S-1-1-0:(OI)(CI)(R)")
        for index, writer in enumerate(
            (b3_module._restrict_windows_file_permissions, pin_module._restrict_windows_permissions)
        ):
            path = directory / f"caller-{index}.token"
            path.write_bytes(b"dummy-value")
            paths.append(path)
            assert not _accepted(path)
            writer(path)
            assert _accepted(path)
            loader = SecretLoader(ProjectPaths(root))
            assert loader.validate_file(f".secrets/{path.name}") == path
    finally:
        _reset(*paths, directory)


# ---- Differential against the PowerShell writers this one replaced --------------------------

_STATES = {
    "inherited": [],
    "explicit system and administrators": [
        ["/grant", "*S-1-5-18:(F)", "/grant", "*S-1-5-32-544:(F)"]
    ],
    # A deny of extended-attribute writes: it does not touch SYNCHRONIZE or the attributes
    # the handle-based open needs (that tightening has its own test).
    "explicit users read and everyone deny": [
        ["/grant", "*S-1-5-32-545:(R)", "/deny", "*S-1-1-0:(WEA)"]
    ],
    "already restricted by the old writer": [],
}
_RESTRICTED_FIRST = "already restricted by the old writer"


@pytest.fixture(scope="module")
def differential(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[dict[tuple[str, str], tuple[Path, Path]]]:
    """For every (name, state): two identical files; the old writer has been applied to A."""

    if os.name != "nt":
        pytest.skip("real Windows ACL API")
    root = tmp_path_factory.mktemp("writer-differential")
    pairs: dict[tuple[str, str], tuple[Path, Path]] = {}
    try:
        for name in _NAMES:
            for label, steps in _STATES.items():
                pair = []
                for side in ("legacy", "native"):
                    path = root / f"{len(pairs)}-{side}-{name}"
                    path.write_bytes(b"dummy-test-owned-key")
                    for step in steps:
                        _icacls(path, *step)
                    pair.append(path)
                pairs[(name, label)] = (pair[0], pair[1])
        # ONE legacy child: the files that start restricted get the old write first, then every
        # legacy-side file gets it (so those are written twice, which the old writer allows).
        restricted = [
            path
            for (_n, label), pair in pairs.items()
            if label == _RESTRICTED_FIRST
            for path in pair
        ]
        write_dacl_via_powershell([*restricted, *(pair[0] for pair in pairs.values())])
        yield pairs
    finally:
        _reset(*(path for pair in pairs.values() for path in pair))


@nt_only
@pytest.mark.parametrize("label", list(_STATES))
@pytest.mark.parametrize("name", _NAMES)
def test_native_writer_matches_the_powershell_writer_on_real_files(
    differential: dict[tuple[str, str], tuple[Path, Path]], name: str, label: str
) -> None:
    legacy, native = differential[(name, label)]
    adapter.restrict_file_to_current_user(native)
    legacy_sddl, native_sddl = adapter.read_file_sddl(legacy), adapter.read_file_sddl(native)
    # Identical to the byte: owner, group, protected DACL flags and the single ACE.
    assert native_sddl == legacy_sddl, label
    assert _read(native)[1:] == _read(legacy)[1:]
    assert _accepted(native) and _accepted(legacy)
    # Re-applying either writer over the other's result changes nothing.
    adapter.restrict_file_to_current_user(legacy)
    assert adapter.read_file_sddl(legacy) == legacy_sddl
    write_dacl_via_powershell([native])
    assert adapter.read_file_sddl(native) == native_sddl
