"""Native Win32 ACL reader: labelled call-table double on every platform, real OS on Windows.

The double stands in for ``advapi32``/``kernel32`` so each documented failure, ownership rule
and call shape is checked on Linux CI too. It is never reported as live evidence; the
``nt``-only tests below call the real OS on files and identities the test owns.
"""

from __future__ import annotations

import ast
import concurrent.futures
import ctypes
import os
import re
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction import secrets as secrets_module
from image_correction import windows_acl_adapter as adapter
from image_correction.paths import ProjectPaths
from image_correction.secrets import SecretLoader, SecretLoadError
from tests.unit.legacy_powershell_acl_reader import read_windows_security_via_powershell

nt_only = pytest.mark.skipif(os.name != "nt", reason="real Windows ACL API")

USER = "S-1-5-21-111-222-333-1001"
FILE_SDDL = f"O:{USER}G:SYD:PAI(A;;FA;;;SY)(A;;FA;;;{USER})"
SECRET_NAME = "private-key-name-dummy.token"


class FakeWin32:
    """Labelled double of the Win32 table that records allocations, frees and handles."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.live: dict[int, Any] = {}
        self.freed: list[int] = []
        self.bad_frees: list[int] = []
        self.opened: set[int] = set()
        self.closed: list[int] = []
        self.override: dict[str, Any] = {}
        self.text: dict[str, str | None] = {"file": FILE_SDDL, "owner": f"O:{USER}", "sid": USER}
        self.length: dict[str, int | None] = {}
        self.fail_free_calls: set[int] = set()
        self.free_calls = 0
        self.last_error = 0
        self.token_size = 44
        self.second_needed: int | None = None
        self.sizing_error = 122
        self.null_sid = False
        self.token_value = 0x7001
        self.sid_buffer = ctypes.create_string_buffer(28)
        # Writer state: what the file looks like to the open handle, what the OS reports back
        # after a successful write, and what the last ACL held.
        self.sid_length = 28
        self.file_handle = 0x9001
        self.file_attributes = 0x20
        self.file_links = 1
        self.after_write: str | None = f"O:{USER}G:SYD:PAI(A;;FA;;;{USER})"
        self.acl_size = 0
        self.ace: tuple[int, ...] = ()
        self.set_args: tuple[Any, ...] = ()
        self.fail_close: set[int] = set()
        # True: an error status still leaves the expected DACL behind, so only the status
        # check (not the read-back) can refuse it.
        self.write_on_error = False
        self.table: dict[str, Callable[..., Any]] = {
            name: getattr(self, f"_{name}") for name in adapter._SIGNATURES
        }

    def names(self) -> list[str]:
        return [name for name, _args in self.calls]

    def _alloc(self, buffer: Any) -> int:
        address = ctypes.addressof(buffer)
        self.live[address] = buffer
        return address

    def _out(self, kind: str, pointer: Any, text: str | None) -> None:
        pointer._obj.value = (
            None if text is None else self._alloc(ctypes.create_unicode_buffer(text))
        )

    def _GetNamedSecurityInfoW(  # noqa: N802
        self, path, kind, info, owner, group, dacl, sacl, descriptor
    ):
        self.calls.append(("GetNamedSecurityInfoW", (path, kind, info)))
        status = self.override.get("GetNamedSecurityInfoW", 0)
        if status:
            return status
        base = self._alloc(ctypes.create_string_buffer(64))
        owner._obj.value, group._obj.value, dacl._obj.value = base + 8, base + 16, base + 24
        descriptor._obj.value = base
        return 0

    def _ConvertSecurityDescriptorToStringSecurityDescriptorW(  # noqa: N802
        self, descriptor, revision, info, text_pointer, length_pointer
    ):
        name = "ConvertSecurityDescriptorToStringSecurityDescriptorW"
        self.calls.append((name, (info,)))
        if not self.override.get(name, 1):
            return 0
        kind = "file" if isinstance(descriptor, int) else "owner"
        text = self.text[kind]
        self._out(kind, text_pointer, text)
        default = len(text) + 1 if text else 0
        length_pointer._obj.value = self.length.get(kind, default)
        return 1

    def _ConvertSidToStringSidW(self, sid, text_pointer):  # noqa: N802
        self.calls.append(("ConvertSidToStringSidW", (sid,)))
        if not self.override.get("ConvertSidToStringSidW", 1):
            return 0
        self._out("sid", text_pointer, self.text["sid"])
        return 1

    def _OpenProcessToken(self, process, access, token_pointer):  # noqa: N802
        self.calls.append(("OpenProcessToken", (process, access)))
        if not self.override.get("OpenProcessToken", 1):
            return 0
        token_pointer._obj.value = self.token_value
        self.opened.add(self.token_value)
        return 1

    def _GetCurrentProcess(self):  # noqa: N802
        self.calls.append(("GetCurrentProcess", ()))
        return -1

    def _GetTokenInformation(self, token, kind, buffer, size, needed_pointer):  # noqa: N802
        self.calls.append(("GetTokenInformation", (token, kind, size)))
        if buffer is None:
            needed_pointer._obj.value = self.token_size
            self.last_error = self.sizing_error
            return self.override.get("sizing", 0)
        if not self.override.get("second", 1):
            return 0
        sid_address = 0 if self.null_sid else ctypes.addressof(self.sid_buffer)
        adapter._SidAndAttributes.from_buffer(buffer).sid = sid_address
        needed_pointer._obj.value = self.second_needed or size
        return 1

    def _InitializeSecurityDescriptor(self, buffer, revision):  # noqa: N802
        self.calls.append(("InitializeSecurityDescriptor", (revision,)))
        return self.override.get("InitializeSecurityDescriptor", 1)

    def _SetSecurityDescriptorOwner(self, buffer, sid, defaulted):  # noqa: N802
        self.calls.append(("SetSecurityDescriptorOwner", (sid, defaulted)))
        return self.override.get("SetSecurityDescriptorOwner", 1)

    def _CloseHandle(self, handle):  # noqa: N802
        self.calls.append(("CloseHandle", (handle,)))
        self.closed.append(handle)
        if handle in self.fail_close:
            return 0
        return self.override.get("CloseHandle", 1)

    def _CreateFileW(  # noqa: N802
        self, path, access, share, security, disposition, flags, template
    ):
        self.calls.append(("CreateFileW", (path, access, share, security, disposition, flags)))
        handle = self.override.get("CreateFileW", self.file_handle)
        if handle not in (None, 0, adapter._INVALID_HANDLE_VALUE):
            self.opened.add(handle)
        return handle

    def _GetFileInformationByHandle(self, handle, information_pointer):  # noqa: N802
        self.calls.append(("GetFileInformationByHandle", (handle,)))
        if not self.override.get("GetFileInformationByHandle", 1):
            return 0
        information = information_pointer._obj
        information.attributes = self.file_attributes
        information.links = self.file_links
        return 1

    def _IsValidSid(self, sid):  # noqa: N802
        self.calls.append(("IsValidSid", (sid,)))
        return self.override.get("IsValidSid", 1)

    def _GetLengthSid(self, sid):  # noqa: N802
        self.calls.append(("GetLengthSid", (sid,)))
        return self.override.get("GetLengthSid", self.sid_length)

    def _InitializeAcl(self, buffer, size, revision):  # noqa: N802
        self.calls.append(("InitializeAcl", (size, revision)))
        self.acl_size = size
        assert len(buffer) == size  # the writer allocates exactly what it declares
        return self.override.get("InitializeAcl", 1)

    def _AddAccessAllowedAceEx(self, buffer, revision, flags, mask, sid):  # noqa: N802
        self.calls.append(("AddAccessAllowedAceEx", (revision, flags, mask, sid)))
        self.ace = (revision, flags, mask, sid)
        return self.override.get("AddAccessAllowedAceEx", 1)

    def _SetSecurityInfo(self, handle, kind, info, owner, group, dacl, sacl):  # noqa: N802
        self.set_args = (handle, kind, info, owner, group, dacl, sacl)
        self.calls.append(("SetSecurityInfo", self.set_args))
        status = self.override.get("SetSecurityInfo", 0)
        if (status == 0 or self.write_on_error) and self.after_write is not None:
            self.text["file"] = self.after_write
        return status

    def _LocalFree(self, address):  # noqa: N802
        self.calls.append(("LocalFree", (address,)))
        self.free_calls += 1
        if address not in self.live:
            self.bad_frees.append(address)
            return address
        if self.free_calls in self.fail_free_calls:
            return address
        del self.live[address]
        self.freed.append(address)
        return None


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeWin32:
    double = FakeWin32()
    monkeypatch.setattr(adapter, "_functions", lambda: double.table)
    monkeypatch.setattr(adapter, "_last_error", lambda: double.last_error)
    return double


def test_double_happy_path_reads_both_values_and_frees_each_root_once(fake: FakeWin32) -> None:
    assert adapter.read_file_sddl(Path("dummy") / SECRET_NAME) == FILE_SDDL
    assert adapter.read_current_identity() == (USER, USER)
    # Roots: descriptor + SDDL string, SID string + owner SDDL string. Never a sub-pointer.
    assert len(fake.freed) == 4 and fake.live == {} and fake.bad_frees == []
    assert fake.opened == set(fake.closed) and len(fake.closed) == 1


def test_file_security_is_requested_as_exactly_owner_group_dacl(fake: FakeWin32) -> None:
    adapter.read_file_sddl("dummy.token")
    request = next(args for name, args in fake.calls if name == "GetNamedSecurityInfoW")
    assert request == ("dummy.token", 1, 0x1 | 0x2 | 0x4)
    converted = [a for n, a in fake.calls if n.startswith("ConvertSecurityDescriptor")]
    assert converted == [(7,)]  # never the SACL bit (0x8): it needs SeSecurityPrivilege


def test_identity_uses_the_process_token_only(fake: FakeWin32) -> None:
    adapter.read_current_identity()
    assert "OpenProcessToken" in fake.names() and "OpenThreadToken" not in fake.names()
    assert "OpenThreadToken" not in adapter._SIGNATURES
    owner_call = next(args for name, args in fake.calls if name == "SetSecurityDescriptorOwner")
    assert owner_call[0] == ctypes.addressof(fake.sid_buffer)  # the SID lives in the token buffer


FILE_FAILURES: dict[str, Callable[[FakeWin32], None]] = {
    **{
        f"status_{code}": (lambda f, c=code: f.override.update(GetNamedSecurityInfoW=c))
        for code in (2, 3, 5, 206, 1314, 0x80000005)
    },
    "convert_fails": lambda f: f.override.update(
        ConvertSecurityDescriptorToStringSecurityDescriptorW=0
    ),
    "null_text_after_success": lambda f: f.text.update(file=None),
    "empty_text": lambda f: f.text.update(file=""),
    "length_zero": lambda f: f.length.update(file=0),
    "length_one": lambda f: f.length.update(file=1),
    "length_above_cap": lambda f: f.length.update(file=(1 << 20) + 1),
    "string_longer_than_reported": lambda f: f.length.update(file=5),
    "non_ascii_text": lambda f: f.text.update(file="O:SYG:SYD:P(A;;FA;;;SY)\u00e9"),
    # The OS emits a non-ASCII literal inside a callback condition as is; it is refused by design.
    "non_ascii_callback_condition": lambda f: f.text.update(
        file='O:BAG:SYD:(XA;;FR;;;SY;(@USER.Title == "\u00dcber"))'
    ),
    "newline_in_text": lambda f: f.text.update(file="O:SYG:SYD:P\n"),
    "free_of_text_fails": lambda f: f.fail_free_calls.add(1),
    "free_of_descriptor_fails": lambda f: f.fail_free_calls.add(2),
}


@pytest.mark.parametrize("scenario", FILE_FAILURES)
def test_every_file_read_failure_is_the_fixed_refusal_and_leaks_nothing(
    fake: FakeWin32, scenario: str
) -> None:
    FILE_FAILURES[scenario](fake)
    with pytest.raises(ValueError) as error:
        adapter.read_file_sddl(Path("dummy") / SECRET_NAME)
    assert str(error.value) == "Secret ACL could not be verified."
    assert fake.bad_frees == []
    if not fake.fail_free_calls:
        assert fake.live == {}


IDENTITY_FAILURES: dict[str, Callable[[FakeWin32], None]] = {
    "open_token_fails": lambda f: f.override.update(OpenProcessToken=0),
    "token_handle_zero": lambda f: setattr(f, "token_value", 0),
    "sizing_call_succeeds": lambda f: f.override.update(sizing=1),
    "sizing_error_is_invalid_handle": lambda f: setattr(f, "sizing_error", 6),
    "sizing_error_is_access_denied": lambda f: setattr(f, "sizing_error", 5),
    "needed_size_zero": lambda f: setattr(f, "token_size", 0),
    "needed_size_smaller_than_struct": lambda f: setattr(f, "token_size", 8),
    "needed_size_huge": lambda f: setattr(f, "token_size", 100_000),
    "second_call_fails": lambda f: f.override.update(second=0),
    "needed_grows_between_calls": lambda f: setattr(f, "second_needed", 99),
    "sid_pointer_null": lambda f: setattr(f, "null_sid", True),
    "sid_conversion_fails": lambda f: f.override.update(ConvertSidToStringSidW=0),
    "sid_text_null": lambda f: f.text.update(sid=None),
    "sid_text_non_ascii": lambda f: f.text.update(sid="S-1-5-\u00e9"),
    "initialize_fails": lambda f: f.override.update(InitializeSecurityDescriptor=0),
    "set_owner_fails": lambda f: f.override.update(SetSecurityDescriptorOwner=0),
    "owner_text_without_prefix": lambda f: f.text.update(owner=f"X:{USER}"),
    "owner_text_empty_token": lambda f: f.text.update(owner="O:"),
    "owner_conversion_fails": lambda f: f.override.update(
        ConvertSecurityDescriptorToStringSecurityDescriptorW=0
    ),
    "close_handle_fails": lambda f: f.override.update(CloseHandle=0),
    "free_of_sid_text_fails": lambda f: f.fail_free_calls.add(1),
}


@pytest.mark.parametrize("scenario", IDENTITY_FAILURES)
def test_every_identity_failure_is_the_fixed_refusal_and_closes_the_token(
    fake: FakeWin32, scenario: str
) -> None:
    IDENTITY_FAILURES[scenario](fake)
    with pytest.raises(ValueError) as error:
        adapter.read_current_identity()
    assert str(error.value) == "Secret ACL could not be verified."
    assert fake.bad_frees == []
    assert fake.opened - {0} <= set(fake.closed)  # a zero handle is not a handle: nothing to close
    assert len(fake.closed) <= 1
    if not fake.fail_free_calls:
        assert fake.live == {}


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
def test_ctypes_layer_errors_become_the_fixed_refusal_with_no_context(
    fake: FakeWin32, raised: Exception
) -> None:
    def explode(*_args: Any) -> Any:
        raise raised

    fake.table["GetNamedSecurityInfoW"] = explode
    fake.table["OpenProcessToken"] = explode
    for call in (
        lambda: adapter.read_file_sddl(Path("dummy") / SECRET_NAME),
        adapter.read_current_identity,
    ):
        with pytest.raises(ValueError) as error:
            call()
        assert str(error.value) == "Secret ACL could not be verified."
        assert error.value.__cause__ is None and error.value.__context__ is None
        assert "private" not in repr(error.value) and error.value.args == (str(error.value),)


@pytest.mark.parametrize("bad", ["", "with\x00nul", b"bytes-path", 7])
def test_unusable_paths_are_refused_before_any_win32_call(fake: FakeWin32, bad: Any) -> None:
    with pytest.raises((ValueError, TypeError)):
        adapter.read_file_sddl(bad)
    assert fake.calls == []


@pytest.mark.parametrize("scenario", [*FILE_FAILURES, "ok"])
def test_failures_never_carry_the_path_or_a_win32_code(
    fake: FakeWin32, caplog: pytest.LogCaptureFixture, scenario: str
) -> None:
    if scenario != "ok":
        FILE_FAILURES[scenario](fake)
    secret_path = Path("D:/dummy/.secrets") / SECRET_NAME
    try:
        adapter.read_file_sddl(secret_path)
    except ValueError as error:
        assert SECRET_NAME not in str(error) + repr(error) + repr(error.args)
        assert not re.search(r"\b(2|3|5|206|1314)\b", str(error))
        assert error.__cause__ is None and error.__context__ is None
    assert SECRET_NAME not in caplog.text


def test_loader_hides_every_native_failure_from_the_caller(
    fake: FakeWin32, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    (root / ".secrets").mkdir(parents=True)
    (root / ".secrets" / SECRET_NAME).write_bytes(b"dummy-value")
    fake.override["GetNamedSecurityInfoW"] = 5
    monkeypatch.setattr(
        secrets_module, "os", SimpleNamespace(name="nt", fstat=os.fstat, stat=os.stat)
    )
    with pytest.raises(SecretLoadError) as error:
        SecretLoader(ProjectPaths(root)).load(f".secrets/{SECRET_NAME}")
    assert error.value.__cause__ is None and error.value.__suppress_context__ is True
    assert SECRET_NAME not in str(error.value) and "dummy-value" not in str(error.value)


def test_the_loader_read_returns_the_triple_the_validator_consumes(fake: FakeWin32) -> None:
    assert SecretLoader._read_windows_security(Path("dummy") / SECRET_NAME) == (
        FILE_SDDL,
        USER,
        USER,
    )


@pytest.mark.parametrize("spelling", ["WD", "BA", "LA", "AU", "la", "S-1-5-21-111-222-333-1002"])
def test_the_loader_read_refuses_an_identity_whose_spelling_does_not_bind(
    fake: FakeWin32, spelling: str
) -> None:
    # The OS-derived token must be the SID itself or the alias that stands for that SID.
    fake.text["owner"] = f"O:{spelling}"
    with pytest.raises(ValueError, match="could not be verified"):
        SecretLoader._read_windows_security(Path("dummy") / SECRET_NAME)


@pytest.mark.parametrize("sddl", ["O:SYG:SY", "O:SY"])
def test_the_loader_read_refuses_a_descriptor_without_a_dacl_section(
    fake: FakeWin32, sddl: str
) -> None:
    fake.text["file"] = sddl
    with pytest.raises(ValueError, match="could not be verified"):
        SecretLoader._read_windows_security(Path("dummy") / SECRET_NAME)


def test_the_win32_signature_table_uses_pointer_wide_types_only() -> None:
    kinds = adapter._KINDS
    assert kinds["void_p"] is ctypes.c_void_p
    # Handles and pointers are never a 32-bit kind (it would truncate a 64-bit address).
    for name in ("CloseHandle", "LocalFree", "GetTokenInformation", "SetSecurityDescriptorOwner"):
        assert adapter._SIGNATURES[name][1][0] == "void_p", name
    assert adapter._SIGNATURES["OpenProcessToken"][1][0] == "void_p"
    for name, (library, arguments, result) in adapter._SIGNATURES.items():
        assert library in {"advapi32", "kernel32"}, name
        assert result in kinds and all(kind in kinds for kind in arguments), name
    assert adapter._SIGNATURES["GetCurrentProcess"][2] == "void_p"
    assert adapter._SIGNATURES["LocalFree"][1:] == (("void_p",), "void_p")
    # DWORD error code, not a BOOL, for the one function that returns a status.
    assert adapter._SIGNATURES["GetNamedSecurityInfoW"][2] == "uint32"
    returns_other = {
        "GetNamedSecurityInfoW": "uint32",
        "SetSecurityInfo": "uint32",
        "GetLengthSid": "uint32",
        "GetCurrentProcess": "void_p",
        "CreateFileW": "void_p",
        "LocalFree": "void_p",
    }
    for name, (_library, _arguments, result) in adapter._SIGNATURES.items():
        assert result == returns_other.get(name, "int"), name
    # An output string pointer is a raw address (so LocalFree gets the real one).
    assert adapter._SIGNATURES["ConvertSidToStringSidW"][1] == ("void_p", "void_pp")
    assert adapter._SIGNATURES["GetNamedSecurityInfoW"][1].count("void_pp") == 5


@pytest.mark.parametrize(
    "call", [lambda: adapter.read_file_sddl("x.token"), adapter.read_current_identity]
)
def test_off_windows_the_adapter_refuses_without_touching_win32_names(
    monkeypatch: pytest.MonkeyPatch, call: Callable[[], Any]
) -> None:
    monkeypatch.setattr(adapter, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(adapter, "_BOUND", None)
    with pytest.raises(ValueError, match="could not be verified"):
        call()
    with pytest.raises(ValueError, match="unavailable"):
        adapter._last_error()


def _module_tree(module: Any) -> ast.Module:
    return ast.parse(Path(module.__file__).read_text(encoding="utf-8"))


def test_no_win32_name_is_touched_at_import_time() -> None:
    banned = {"windll", "WinDLL", "wintypes", "get_last_error", "set_last_error", "WinError"}
    for module in (adapter, secrets_module):
        for statement in _module_tree(module).body:
            if isinstance(statement, ast.FunctionDef | ast.ClassDef):
                continue
            names = {n.attr for n in ast.walk(statement) if isinstance(n, ast.Attribute)}
            names |= {n.id for n in ast.walk(statement) if isinstance(n, ast.Name)}
            assert not names & banned, (module.__name__, ast.unparse(statement)[:80])


def test_the_read_path_has_no_process_environment_or_timeout() -> None:
    source = Path(secrets_module.__file__).read_text(encoding="utf-8").lower()
    for needle in ("subprocess", "powershell", "_windows_acl_probe", "timeout", "environ"):
        assert needle not in source, needle
    for path in Path(adapter.__file__).parent.glob("*.py"):
        assert "_WINDOWS_ACL_PROBE_TIMEOUT_SECONDS" not in path.read_text(encoding="utf-8")
    native = ast.get_source_segment(
        Path(adapter.__file__).read_text(encoding="utf-8"),
        next(
            n for n in _module_tree(adapter).body if getattr(n, "name", "") == "_current_identity"
        ),
    )
    assert native is not None and "subprocess" not in native and "environ" not in native


def test_a_native_read_starts_no_process(fake: FakeWin32, monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_a: Any, **_kw: Any) -> Any:
        raise AssertionError("the read path started a process")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(os, "system", forbidden)
    adapter.read_file_sddl("dummy.token")
    adapter.read_current_identity()
    SecretLoader._read_windows_security(Path("dummy.token"))


# Classification of every module-level name in the two modules (decision 315 audit, section 5).
_CLASSES = {"configurable", "protocol-bound", "artifact-bound", "safety-bound", "test-only"}
_CLASSIFIED = {
    "secrets": {
        "_LOGGER": "protocol-bound",
        "_SID_PATTERN": "protocol-bound",
        "_SDDL_PRINCIPAL": "protocol-bound",
        "_SDDL_DACL_FLAGS": "protocol-bound",
        "_SDDL_ACE_FLAGS": "protocol-bound",
        "_SDDL_ACE_RIGHTS": "protocol-bound",
        "_SDDL_ACE_GUID": "protocol-bound",
        "_SDDL_NULL_DACL": "protocol-bound",
        "_DACL_ACE_TYPES": "safety-bound",
        "_CURRENT_IDENTITY_ALIASES": "safety-bound",
    },
    "windows_acl_adapter": {
        "_LOAD_LIBRARY_SEARCH_SYSTEM32": "protocol-bound",
        "_ACL_REFUSED": "protocol-bound",
        "_ACL_UNAVAILABLE": "protocol-bound",
        "_SE_FILE_OBJECT": "protocol-bound",
        "_OWNER_SECURITY_INFORMATION": "protocol-bound",
        "_GROUP_SECURITY_INFORMATION": "protocol-bound",
        "_DACL_SECURITY_INFORMATION": "protocol-bound",
        "_FILE_SECURITY_INFORMATION": "protocol-bound",
        "_SDDL_REVISION_1": "protocol-bound",
        "_SECURITY_DESCRIPTOR_REVISION": "protocol-bound",
        "_TOKEN_QUERY": "protocol-bound",
        "_TOKEN_USER_CLASS": "protocol-bound",
        "_ERROR_INSUFFICIENT_BUFFER": "protocol-bound",
        "_SECURITY_DESCRIPTOR_BYTES": "protocol-bound",
        "_TOKEN_USER_MAX_BYTES": "protocol-bound",
        "_MAX_SDDL_CHARACTERS": "protocol-bound",
        "_PROTECTED_DACL_SECURITY_INFORMATION": "protocol-bound",
        "_ACL_REVISION": "protocol-bound",
        "_ACL_HEADER_BYTES": "protocol-bound",
        "_ACE_FIXED_BYTES": "protocol-bound",
        "_SID_MIN_BYTES": "protocol-bound",
        "_SID_MAX_BYTES": "protocol-bound",
        "_READ_CONTROL": "protocol-bound",
        "_WRITE_DAC": "protocol-bound",
        "_FILE_READ_ATTRIBUTES": "protocol-bound",
        "_FILE_SHARE_ALL": "protocol-bound",
        "_OPEN_EXISTING": "protocol-bound",
        "_FILE_FLAG_OPEN_REPARSE_POINT": "protocol-bound",
        "_FILE_ATTRIBUTE_DIRECTORY": "protocol-bound",
        "_FILE_ATTRIBUTE_REPARSE_POINT": "protocol-bound",
        "_INVALID_HANDLE_VALUE": "protocol-bound",
        "_FILE_ALL_ACCESS": "safety-bound",
        "_NO_ACE_FLAGS": "safety-bound",
        "_WRITTEN_DACL_FLAGS": "safety-bound",
        "_KINDS": "protocol-bound",
        "_SIGNATURES": "protocol-bound",
        "_NATIVE_FAILURES": "safety-bound",
        "_BIND_LOCK": "protocol-bound",
        "_BOUND": "protocol-bound",
    },
}


@pytest.mark.parametrize(
    "module", [secrets_module, adapter], ids=["secrets", "windows_acl_adapter"]
)
def test_every_module_level_name_is_classified(module: Any) -> None:
    names: set[str] = set()
    for statement in _module_tree(module).body:
        if isinstance(statement, ast.Assign):
            names |= {t.id for t in statement.targets if isinstance(t, ast.Name)}
        elif isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
            names.add(statement.target.id)
    names -= {"__all__"}
    classified = _CLASSIFIED[module.__name__.rsplit(".", 1)[1]]
    assert names == set(classified)
    assert set(classified.values()) <= _CLASSES  # "defect" is never an allowed class


# ---- Real Windows ------------------------------------------------------------------------


def _bind_test_functions() -> SimpleNamespace:
    """Extra Win32 calls only the tests need (build fixed SIDs and descriptors)."""

    advapi = ctypes.WinDLL(  # type: ignore[attr-defined]
        "advapi32.dll", use_last_error=True, winmode=0x800
    )
    pointer = ctypes.POINTER(ctypes.c_void_p)
    advapi.ConvertStringSidToSidW.argtypes = [ctypes.c_wchar_p, pointer]
    advapi.ConvertStringSidToSidW.restype = ctypes.c_int
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        pointer,
        ctypes.POINTER(ctypes.c_uint32),
    ]
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = ctypes.c_int
    advapi.SetSecurityDescriptorDacl.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_int,
    ]
    advapi.SetSecurityDescriptorDacl.restype = ctypes.c_int
    advapi.InitializeAcl.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32]
    advapi.InitializeAcl.restype = ctypes.c_int
    return advapi


def _sid_pointer(advapi: Any, sid: str) -> ctypes.c_void_p:
    pointer = ctypes.c_void_p()
    assert advapi.ConvertStringSidToSidW(sid, ctypes.byref(pointer))
    return pointer


# SDDL spelling of fixed SIDs, recorded from the .NET converter the old probe used (probe 2,
# 2026-10-17); the native converter must agree for every one.
_DOTNET_OWNER_SPELLING = {
    "S-1-5-18": "SY",
    "S-1-5-19": "LS",
    "S-1-5-20": "NS",
    "S-1-5-21-111-222-333-500": "S-1-5-21-111-222-333-500",
    "S-1-5-21-111-222-333-501": "S-1-5-21-111-222-333-501",
    "S-1-5-21-111-222-333-502": "S-1-5-21-111-222-333-502",
    "S-1-5-21-111-222-333-512": "S-1-5-21-111-222-333-512",
    "S-1-5-21-111-222-333-1001": "S-1-5-21-111-222-333-1001",
    "S-1-5-32-544": "BA",
    "S-1-5-32-545": "BU",
    "S-1-5-80-1-2-3-4-5": "S-1-5-80-1-2-3-4-5",
    "S-1-1-0": "WD",
    "S-1-3-0": "CO",
    "S-1-3-4": "OW",
    "S-1-5-11": "AU",
}


@nt_only
@pytest.mark.parametrize("sid,expected", list(_DOTNET_OWNER_SPELLING.items()))
def test_native_owner_spelling_matches_the_dotnet_table(sid: str, expected: str) -> None:
    advapi = _bind_test_functions()
    functions = adapter._functions()
    pointer = _sid_pointer(advapi, sid)
    try:
        assert adapter._owner_spelling(functions, pointer.value) == expected
    finally:
        functions["LocalFree"](pointer.value)


@nt_only
def test_live_identity_binds_whatever_the_runner_is() -> None:
    sid, token = adapter.read_current_identity()
    assert SecretLoader._current_identity_tokens(sid, token) is not None
    advapi = _bind_test_functions()
    functions = adapter._functions()
    # The machine's own Administrator and Guest spell as aliases only on a local account.
    for rid, alias in ((500, "LA"), (501, "LG")):
        sibling = f"{sid.rsplit('-', 1)[0]}-{rid}"
        pointer = _sid_pointer(advapi, sibling)
        try:
            spelled = adapter._owner_spelling(functions, pointer.value)
        finally:
            functions["LocalFree"](pointer.value)
        assert spelled in {alias, sibling}
        assert SecretLoader._current_identity_tokens(sibling, spelled) is not None


@nt_only
def test_native_identity_matches_the_powershell_identity(
    legacy_states: dict[tuple[str, str], tuple[Path, tuple[str, str, str]]],
) -> None:
    identities = {(sid, token) for _path, (_sddl, sid, token) in legacy_states.values()}
    assert identities == {adapter.read_current_identity()}


@nt_only
def test_null_empty_and_absent_dacls_get_the_policy_verdicts() -> None:
    advapi = _bind_test_functions()
    functions = adapter._functions()
    sid, token = adapter.read_current_identity()
    owner = _sid_pointer(advapi, "S-1-5-32-544")
    try:
        results: dict[str, str | None] = {}
        for kind in ("absent", "null", "empty"):
            descriptor = ctypes.create_string_buffer(64)
            assert functions["InitializeSecurityDescriptor"](descriptor, 1)
            assert functions["SetSecurityDescriptorOwner"](descriptor, owner.value, 0)
            if kind == "null":
                assert advapi.SetSecurityDescriptorDacl(descriptor, 1, None, 0)
            elif kind == "empty":
                acl = ctypes.create_string_buffer(64)
                assert advapi.InitializeAcl(acl, 64, 2)
                assert advapi.SetSecurityDescriptorDacl(descriptor, 1, acl, 0)
            try:
                results[kind] = adapter._descriptor_text(functions, descriptor, 0x1 | 0x4)
            except ValueError:
                # The documentation says a present-but-NULL DACL fails to convert; this host
                # returned D:NO_ACCESS_CONTROL. A refusal is the other fail-closed outcome.
                results[kind] = None
    finally:
        functions["LocalFree"](owner.value)
    assert results["absent"] == "O:BA"
    assert results["null"] in {None, "O:BAD:NO_ACCESS_CONTROL"}
    assert results["empty"] == "O:BAD:"
    assert SecretLoader._windows_sddl_is_restricted(results["absent"], sid, token) is False
    assert SecretLoader._windows_sddl_is_restricted(results["null"] or "", sid, token) is False
    assert SecretLoader._windows_sddl_is_restricted(results["empty"], sid, token) is True


_OS_ROUND_TRIP_INPUTS = [
    "O:BAG:SYD:P(A;;FA;;;SY)(A;;FA;;;BA)",
    "O:BAG:SYD:PAI(A;OICI;FA;;;SY)(D;;0x1200a9;;;WD)",
    "O:BAG:SYD:(A;;FR;;;WD)",
    "O:BAG:SYD:AI(OA;;CR;ab721a53-1e2f-11d0-9819-00aa0040529b;;WD)"
    "(OD;;CR;ab721a53-1e2f-11d0-9819-00aa0040529b;;BU)",
    'O:BAG:SYD:(XA;;FR;;;WD;(@User.Title=="PM"))',
    'O:BAG:SYD:(XA;;FR;;;WD;(@User.Title=="a;)b" && (@User.Division=="Finance" || '
    '@User.Division=="Sales")))',
    'O:BAG:SYD:(XD;;FR;;;WD;(@User.Title=="PM"))',
    'O:BAG:SYD:(ZA;;CR;ab721a53-1e2f-11d0-9819-00aa0040529b;;WD;(@User.Title=="PM"))',
    "O:BAG:SYD:(A;CIOIIO;GA;;;CO)(A;;GR;;;OW)",
    "O:S-1-5-80-1-2-3-4-5G:SYD:P(A;;FA;;;S-1-5-80-1-2-3-4-5)",
    "O:BAG:SYD:P",
    "O:BAG:BAD:NO_ACCESS_CONTROL",
    "O:BAG:BAD:PNO_ACCESS_CONTROL",
    "O:BAG:BAD:PAINO_ACCESS_CONTROL",
    "O:BAG:BAD:AINO_ACCESS_CONTROL",
]


@nt_only
@pytest.mark.parametrize("text", _OS_ROUND_TRIP_INPUTS)
def test_everything_this_windows_emits_for_a_dacl_parses_under_the_strict_grammar(
    text: str,
) -> None:
    advapi = _bind_test_functions()
    functions = adapter._functions()
    descriptor = ctypes.c_void_p()
    assert advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        text, 1, ctypes.byref(descriptor), None
    )
    try:
        emitted = adapter._descriptor_text(functions, descriptor.value, 7)
    finally:
        functions["LocalFree"](descriptor.value)
    assert secrets_module._parse_sddl(emitted) is not None, emitted
    if "NO_ACCESS_CONTROL" in emitted:
        # A NULL DACL grants everyone access under every flag spelling the OS prints.
        sid, token = adapter.read_current_identity()
        assert SecretLoader._windows_sddl_is_restricted(emitted, sid, token) is False


@nt_only
def test_the_os_emits_non_ascii_callback_text_and_the_adapter_refuses_it() -> None:
    advapi = _bind_test_functions()
    functions = adapter._functions()
    descriptor = ctypes.c_void_p()
    text = 'O:BAG:SYD:(XA;;FR;;;SY;(@User.Title=="Über"))'
    assert advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        text, 1, ctypes.byref(descriptor), None
    )
    try:
        # The converter itself succeeds; the refusal is the adapter's fail-closed ASCII check.
        with pytest.raises(ValueError, match="could not be verified"):
            adapter._descriptor_text(functions, descriptor.value, 7)
    finally:
        functions["LocalFree"](descriptor.value)


def _icacls(path: Path, *arguments: str) -> None:
    subprocess.run(["icacls", str(path), *arguments], check=True, capture_output=True, timeout=60)


def _dacl_parts(sddl: str) -> tuple[str, str, str, list[str]]:
    owner = secrets_module._SDDL_PRINCIPAL.match(sddl, 2)
    assert owner is not None and sddl.startswith("O:")
    position = owner.end()
    group = secrets_module._SDDL_PRINCIPAL.match(sddl, position + 2)
    assert group is not None and sddl.startswith("G:", position)
    position = group.end() + 2
    flags = secrets_module._SDDL_DACL_FLAGS.match(sddl, position)
    assert flags is not None and sddl[position - 2 : position] == "D:"
    position = flags.end()
    aces: list[str] = []
    while position < len(sddl):
        split = secrets_module._split_ace(sddl, position)
        assert split is not None
        _fields, end = split
        aces.append(sddl[position:end])
        position = end
    return owner.group(), group.group(), flags.group(), sorted(aces)


_LEGACY_NAMES = ["plain.token", "dummy \u00fc ' \U0001f600.token"]
_PROTECTED = [["/inheritance:r"], ["/grant:r", "*{sid}:(F)"], ["/grant", "*S-1-5-18:(F)"]]
# Cumulative ACL states (the same sequence the differential always used), one file per state.
_LEGACY_STATES = {
    "inherited": [],
    "protected current user and system": _PROTECTED,
    "plus Everyone read": [*_PROTECTED, ["/grant", "*S-1-1-0:(R)"]],
    "plus Users read": [*_PROTECTED, ["/grant", "*S-1-1-0:(R)"], ["/grant", "*S-1-5-32-545:(R)"]],
}


@pytest.fixture(scope="module")
def legacy_states(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[dict[tuple[str, str], tuple[Path, tuple[str, str, str]]]]:
    """Build every (name, ACL state) file, then read them all with ONE PowerShell child."""

    if os.name != "nt":
        pytest.skip("real Windows ACL API")
    root = tmp_path_factory.mktemp("legacy-states")
    sid, _token = adapter.read_current_identity()
    files: dict[tuple[str, str], Path] = {}
    try:
        for name in _LEGACY_NAMES:
            for label, steps in _LEGACY_STATES.items():
                path = root / f"{len(files)}-{name}"
                path.write_bytes(b"dummy-test-owned-key")
                files[(name, label)] = path
                for step in steps:
                    _icacls(path, *(part.format(sid=sid) for part in step))
        keys = list(files)
        results = read_windows_security_via_powershell([files[key] for key in keys])
        yield {key: (files[key], result) for key, result in zip(keys, results, strict=True)}
    finally:
        for path in files.values():
            _icacls(path, "/reset")


@nt_only
@pytest.mark.parametrize("label", list(_LEGACY_STATES))
@pytest.mark.parametrize("name", _LEGACY_NAMES)
def test_native_reader_matches_the_powershell_reader_on_real_files(
    legacy_states: dict[tuple[str, str], tuple[Path, tuple[str, str, str]]],
    name: str,
    label: str,
) -> None:
    path, legacy = legacy_states[(name, label)]
    native = SecretLoader._read_windows_security(path)
    assert native[1:] == legacy[1:], label
    # The OS keeps ACEs in stored order and Get-Acl reorders them: compare as a set.
    assert _dacl_parts(native[0]) == _dacl_parts(legacy[0]), label
    assert SecretLoader._windows_sddl_is_restricted(
        *native
    ) is SecretLoader._windows_sddl_is_restricted(*legacy), label


@nt_only
def test_the_native_read_ignores_a_hostile_environment_and_planted_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "environment-probe.token"
    path.write_bytes(b"dummy")
    clean = SecretLoader._read_windows_security(path)
    hostile = tmp_path / "hostile"
    hostile.mkdir()
    (hostile / "powershell.exe").write_bytes(b"must-not-execute")
    for key in ("SYSTEMROOT", "SystemRoot", "PSModulePath", "PATH", "WINDIR", "TEMP", "TMP"):
        monkeypatch.setenv(key, str(hostile))
    monkeypatch.chdir(hostile)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: pytest.fail("started a process"))
    assert SecretLoader._read_windows_security(path) == clean


@nt_only
def test_a_long_path_reads_or_refuses_with_the_fixed_error(tmp_path: Path) -> None:
    long_directory = "\\\\?\\" + str(tmp_path) + "\\" + "\\".join(["d" * 40] * 8)
    os.makedirs(long_directory, exist_ok=True)
    long_file = long_directory + "\\key.token"
    with open(long_file, "wb") as stream:
        stream.write(b"dummy")
    plain = long_file[4:]
    assert len(plain) > 260
    for candidate in (long_file, plain):
        try:
            sddl = adapter.read_file_sddl(candidate)
        except ValueError as error:
            assert str(error) == "Secret ACL could not be verified."
        else:
            assert sddl.startswith("O:") and "D:" in sddl


@nt_only
def test_concurrent_first_use_binds_the_win32_table_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(adapter, "_BOUND", None)
    created: list[str] = []
    real = ctypes.WinDLL  # type: ignore[attr-defined]

    def counting(name: str, *args: Any, **kwargs: Any) -> Any:
        created.append(name)
        return real(name, *args, **kwargs)

    monkeypatch.setattr(ctypes, "WinDLL", counting, raising=False)
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(lambda _i: adapter.read_current_identity(), range(32)))
    assert len(set(results)) == 1
    assert sorted(created) == ["advapi32.dll", "kernel32.dll"]


@nt_only
def test_the_bound_functions_carry_the_documented_signatures() -> None:
    for name, function in adapter._functions().items():
        _library, arguments, result = adapter._SIGNATURES[name]
        assert list(function.argtypes) == [adapter._KINDS[kind] for kind in arguments], name
        assert function.restype == adapter._KINDS[result], name


def _project_with_secret(
    tmp_path: Path, value: bytes = b"dummy-value"
) -> tuple[ProjectPaths, Path]:
    root = tmp_path / "test-owned-root"
    (root / ".secrets").mkdir(parents=True)
    path = root / ".secrets" / "dummy.token"
    path.write_bytes(value)
    return ProjectPaths(root), path


@nt_only
def test_windows_load_pins_the_file_before_the_attest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths, secret = _project_with_secret(tmp_path)
    other = secret.with_name("replacement.token")
    other.write_bytes(b"attacker-value")
    attempts: dict[str, str] = {}

    def attest(path: Path) -> tuple[str, str, str]:
        # Runs while the loader holds the file open: the name must not be re-pointable.
        for label, action in (
            ("delete", lambda: os.remove(path)),
            ("rename", lambda: os.rename(path, path.with_name("moved.token"))),
            ("replace", lambda: os.replace(other, path)),
        ):
            try:
                action()
            except OSError as error:
                attempts[label] = type(error).__name__
        return "O:SYG:SYD:P(A;;FA;;;SY)", USER, USER

    monkeypatch.setattr(SecretLoader, "_read_windows_security", staticmethod(attest))
    assert SecretLoader(paths).load(".secrets/dummy.token").value == "dummy-value"
    assert attempts == dict.fromkeys(("delete", "rename", "replace"), "PermissionError")


@nt_only
def test_a_secrets_directory_junction_to_outside_the_root_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "test-owned-root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "dummy.token").write_bytes(b"dummy-value")
    completed = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(root / ".secrets"), str(outside)],
        capture_output=True,
        timeout=60,
    )
    assert completed.returncode == 0
    try:
        with pytest.raises(SecretLoadError):
            SecretLoader(ProjectPaths(root)).load(".secrets/dummy.token")
    finally:
        os.rmdir(root / ".secrets")
