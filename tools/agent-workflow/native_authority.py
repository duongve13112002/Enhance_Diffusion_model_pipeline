"""Pin native host authority independently of cwd, PATH and worker spelling.

Host-owned user installations outside worker write areas are admitted by writer
allowlists and immutable identity, regardless of location. Every ancestor is
checked read-only; no ACL is changed and no elevation is requested. For a Windows OS
installation file the link count is not a security boundary (WinSxS and Git for Windows
legitimately hold several); the file and ancestor descriptors are.
"""

from __future__ import annotations

import ctypes
import hashlib
import importlib.util
import os
import re
import stat
import subprocess
import sys
import unicodedata
from collections.abc import Callable
from functools import cache
from pathlib import Path, PureWindowsPath
from typing import Any

NATIVE_WINDOWS = hasattr(sys, "getwindowsversion")

# Win32 ABI and file access masks, not deployment choices.
SYSTEM32_DLLS = 0x00000800
SECURITY_FILE = 1
OWNER_AND_DACL = 0x00000005
SDDL_REVISION = 1
READ_MASK = 0xA01200A9  # generic read/execute, read control/data/EA/attributes, sync


def guard_paths() -> Any:
    source = Path(__file__).resolve().parent / "hooks/guard_config.py"
    existing = sys.modules.get("guard_config")
    if existing is not None:
        origin = getattr(existing, "__file__", None)
        if not isinstance(origin, str) or Path(origin).resolve() != source:
            raise ValueError("untrusted host path helper")
        return existing
    spec = importlib.util.spec_from_file_location("guard_config", source)
    if spec is None or spec.loader is None:
        raise ValueError("missing host path helper")
    module = importlib.util.module_from_spec(spec)
    sys.modules["guard_config"] = module
    spec.loader.exec_module(module)
    return module


is_unc = guard_paths().is_unc


def absolute(value: object, *, allow_scripts: bool = False) -> str:
    if not isinstance(value, str) or not value or unicodedata.normalize("NFKC", value) != value:
        raise ValueError("native authority needs an absolute canonical executable path")
    if is_unc(value) or any(c in value for c in "\x00\r\n<>|&;%$~*?[]"):
        raise ValueError("native authority path aliases/expansion refused")
    path = PureWindowsPath(value) if re.match(r"^[A-Za-z]:", value) else Path(value)
    if not path.is_absolute() or any(
        p in {".", ".."} or p.rstrip(" .") != p for p in re.split(r"[\\/]", value) if p
    ):
        raise ValueError("native authority needs an absolute canonical executable path")
    if not allow_scripts and path.suffix.casefold() in {".cmd", ".bat", ".ps1", ".py", ".sh"}:
        raise ValueError("native authority refuses script/shell wrappers")
    if ":" in value[2:]:
        raise ValueError("native authority alternate stream refused")
    return value


def no_links(path: Path, *, missing_ok: bool = False) -> None:
    if is_unc(str(path)):
        raise ValueError("UNC path refused before metadata")
    for item in (path, *path.parents):
        try:
            info = item.lstat()
        except FileNotFoundError:
            if missing_ok:
                continue
            raise
        if (
            stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError("linked/redirected native authority path refused")


@cache
def windows_roots() -> tuple[Path, ...]:
    if not NATIVE_WINDOWS:
        raise ValueError("Windows authority requires Windows")
    import winreg

    result = []
    for key_name, names in (
        (r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", ("SystemRoot",)),
        (r"SOFTWARE\Microsoft\Windows\CurrentVersion", ("ProgramFilesDir",)),
    ):
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, key_name, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY
        ) as key:
            for name in names:
                value, kind = winreg.QueryValueEx(key, name)
                if kind != winreg.REG_SZ:
                    raise ValueError("OS installation root is not a literal machine value")
                path = Path(absolute(value))
                no_links(path)
                result.append(path.resolve(strict=True))
    return tuple(result)


def configured_path(value: str | dict[str, str]) -> str:
    """Resolve a validated Windows installation-relative entry on that host."""
    if isinstance(value, str):
        return value
    system_root, program_files = windows_roots()
    root = {"system_root": system_root, "program_files": program_files}[value["installation"]]
    return str(root / value["path"])


# Well-known identity/rights values are Win32 protocol constants.
TRUSTED_INSTALLER = guard_paths().TRUSTED_INSTALLER_SID
SID_ALIASES = {
    "BA": "S-1-5-32-544",
    "SY": "S-1-5-18",
    "WD": "S-1-1-0",
    "AU": "S-1-5-11",
    "BU": "S-1-5-32-545",
    "IU": "S-1-5-4",
    "AN": "S-1-5-7",
    "AC": "S-1-15-2-1",
    "RC": "S-1-5-12",
}
RIGHTS = {
    "GA": 0x10000000,
    "GW": 0x40000000,
    "GR": 0x80000000,
    "GX": 0x20000000,
    "FA": 0x1F01FF,
    "FW": 0x120116,
    "FR": 0x120089,
    "FX": 0x1200A0,
    "SD": 0x10000,
    "RC": 0x20000,
    "WD": 0x40000,
    "WO": 0x80000,
    "CC": 1,
    "DC": 2,
    "LC": 4,
    "SW": 8,
    "RP": 0x10,
    "WP": 0x20,
    "DT": 0x40,
    "LO": 0x80,
    "CR": 0x100,
}
REPLACE_RIGHTS = {
    0x10000: "DELETE",
    0x40: "DELETE_CHILD",
    0x40000: "WRITE_DAC",
    0x80000: "WRITE_OWNER",
    0x40000000: "GENERIC_WRITE",
    0x10000000: "GENERIC_ALL",
}
FILE_WRITES = {
    2: "WRITE_DATA/ADD_FILE",
    4: "APPEND_DATA/ADD_SUBDIRECTORY",
    0x10: "WRITE_EA",
    0x100: "WRITE_ATTRIBUTES",
}


def rights_mask(value: str) -> int:
    if re.fullmatch(r"0x[0-9a-fA-F]{1,8}", value):
        return int(value, 16)
    if not value or len(value) % 2:
        raise ValueError("unknown Allow rights")
    mask = 0
    for i in range(0, len(value), 2):
        if value[i : i + 2] not in RIGHTS:
            raise ValueError("unknown Allow rights")
        mask |= RIGHTS[value[i : i + 2]]
    return mask


def descriptor_problem(
    sddl: str, path: Path, position: str, allowed: set[str], workers: set[str]
) -> str | None:
    owner = re.match(r"O:([^:()]+?)(?=[GDS]:|$)", sddl)
    owner_sid = SID_ALIASES.get(owner[1], owner[1]) if owner else "unknown"
    try:
        guard_paths()._sid(owner_sid, "descriptor owner")
    except ValueError:
        return f"{path}: principal {owner_sid!r}, right OWNER: invalid SID"
    if owner_sid not in allowed or owner_sid in workers:
        return f"{path}: principal {owner_sid}, right OWNER: untrusted installation owner"
    match = re.search(r"D:((?:P|AI|AR)*)(.*)$", sddl)
    if match is None:
        return f"{path}: principal unknown, right DACL: missing/NULL descriptor"
    body = match[2]
    entries = re.findall(r"\(([^()]*)\)", body)
    if "".join("(" + entry + ")" for entry in entries) != body:
        return f"{path}: principal unknown, right DACL: unsupported descriptor"
    for entry in entries:
        fields = entry.split(";")
        if len(fields) != 6 or fields[0] not in {"A", "D"}:
            return f"{path}: principal unknown, right ACE: unsupported descriptor"
        kind, flags, rights, object_id, inherited_id, raw_sid = fields
        sid = SID_ALIASES.get(raw_sid, raw_sid)
        if (
            object_id
            or inherited_id
            or len(flags) % 2
            or any(
                flags[i : i + 2] not in {"OI", "CI", "NP", "IO", "ID", "SA", "FA"}
                for i in range(0, len(flags), 2)
            )
        ):
            return f"{path}: principal {sid}, right ACE: unsupported flags"
        # Deny ACEs can only reduce rights; ignoring them is conservative.
        if kind == "D" or "IO" in flags:
            continue
        try:
            guard_paths()._sid(sid, "Allow trustee")
        except ValueError:
            return f"{path}: principal {sid!r}, right ACE: invalid Allow SID"
        try:
            mask = rights_mask(rights)
        except ValueError:
            return f"{path}: principal {sid}, right {rights}: unknown Allow rights"
        known = READ_MASK
        for bit in (*REPLACE_RIGHTS, *FILE_WRITES):
            known |= bit
        if mask & ~known:
            return f"{path}: principal {sid}, right {rights}: unknown Allow mask"
        dangerous = dict(REPLACE_RIGHTS)
        if position in {"file", "directory"}:
            dangerous.update(FILE_WRITES)
        if mask & 0x120116 == 0x120116:
            dangerous[0x120116] = "FILE_GENERIC_WRITE"
        for bit, name in dangerous.items():
            if mask & bit == bit and (sid not in allowed or sid in workers):
                return f"{path}: principal {sid}, right {name} (0x{bit:x}): untrusted writer"
    return None


def windows_host_sid() -> str:
    """Read TokenUser from this process; never trust environment account names."""
    advapi = ctypes.WinDLL("advapi32", use_last_error=True, winmode=SYSTEM32_DLLS)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True, winmode=SYSTEM32_DLLS)
    pointer = ctypes.c_void_p
    token, text = pointer(), pointer()
    current = kernel.GetCurrentProcess
    current.argtypes, current.restype = [], pointer
    open_token = advapi.OpenProcessToken
    open_token.argtypes, open_token.restype = (
        [pointer, ctypes.c_uint32, ctypes.POINTER(pointer)],
        ctypes.c_int,
    )
    info = advapi.GetTokenInformation
    info.argtypes = [
        pointer,
        ctypes.c_int,
        pointer,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint32),
    ]
    info.restype = ctypes.c_int
    convert = advapi.ConvertSidToStringSidW
    convert.argtypes, convert.restype = [pointer, ctypes.POINTER(pointer)], ctypes.c_int
    close = kernel.CloseHandle
    close.argtypes, close.restype = [pointer], ctypes.c_int
    free = kernel.LocalFree
    free.argtypes, free.restype = [pointer], pointer
    try:
        if not open_token(current(), 0x0008, ctypes.byref(token)):
            raise ValueError("host token read refused")
        needed = ctypes.c_uint32()
        info(token, 1, None, 0, ctypes.byref(needed))
        if needed.value < ctypes.sizeof(pointer):
            raise ValueError("host TokenUser size unavailable")
        buffer = ctypes.create_string_buffer(needed.value)
        if not info(token, 1, buffer, needed.value, ctypes.byref(needed)):
            raise ValueError("host TokenUser read refused")
        sid = ctypes.cast(buffer, ctypes.POINTER(pointer))[0]
        if not convert(sid, ctypes.byref(text)):
            raise ValueError("host SID conversion refused")
        return str(guard_paths()._sid(ctypes.wstring_at(text), "host TokenUser"))
    finally:
        if text:
            free(text)
        if token:
            close(token)


def windows_descriptor(path: Path) -> str:
    if not NATIVE_WINDOWS:
        raise ValueError("Windows ACL read requires Windows")
    advapi = ctypes.WinDLL("advapi32", use_last_error=True, winmode=SYSTEM32_DLLS)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True, winmode=SYSTEM32_DLLS)
    pointer = ctypes.c_void_p
    get = advapi.GetNamedSecurityInfoW
    get.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_int,
        ctypes.c_uint32,
        pointer,
        pointer,
        pointer,
        pointer,
        ctypes.POINTER(pointer),
    ]
    get.restype = ctypes.c_uint32
    convert = advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW
    convert.argtypes = [pointer, ctypes.c_uint32, ctypes.c_uint32, ctypes.POINTER(pointer), pointer]
    convert.restype = ctypes.c_int
    free = kernel.LocalFree
    free.argtypes, free.restype = [pointer], pointer
    descriptor, text = pointer(), pointer()
    try:
        if get(
            str(path),
            SECURITY_FILE,
            OWNER_AND_DACL,
            None,
            None,
            None,
            None,
            ctypes.byref(descriptor),
        ):
            raise ValueError("native authority security read refused")
        if not convert(descriptor, SDDL_REVISION, OWNER_AND_DACL, ctypes.byref(text), None):
            raise ValueError("native authority security conversion refused")
        return ctypes.wstring_at(text)
    finally:
        if text:
            free(text)
        if descriptor:
            free(descriptor)


def protected_file(
    path: Path, *, position: str, allowed: set[str], workers: set[str | int]
) -> None:
    if NATIVE_WINDOWS:
        problem = descriptor_problem(
            windows_descriptor(path),
            path,
            position,
            allowed,
            {v for v in workers if isinstance(v, str)},
        )
        if problem:
            raise ValueError(problem)
        return
    info = path.stat()
    host_uid = os.getuid()  # type: ignore[attr-defined, unused-ignore]  # POSIX only
    if info.st_uid in workers or info.st_uid not in {0, host_uid}:
        raise ValueError(
            f"{path}: principal uid {info.st_uid}, right OWNER: untrusted installation owner"
        )
    sticky_ancestor = (
        position == "ancestor" and stat.S_ISDIR(info.st_mode) and bool(info.st_mode & stat.S_ISVTX)
    )
    if info.st_mode & 0o022 and not sticky_ancestor:
        raise ValueError(
            f"{path}: principal group/other, right WRITE: installation worker-writable"
        )


def identity(path: Path) -> tuple[int, int, int, int]:
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _link_count_ok(path: Path, links: int) -> bool:
    """One link anywhere; several only for a Windows OS installation file (WinSxS, Git).

    A root test alone never admits a file: protected_installation still checks the file and
    every ancestor descriptor and reparse point. No ceiling: an outside link may raise the count.
    """
    if links == 1:
        return True
    if links < 1 or not NATIVE_WINDOWS:
        return False
    try:
        resolved = path.resolve(strict=True)
    except OSError:
        return False
    return any(resolved != root and resolved.is_relative_to(root) for root in windows_roots())


@cache
def _pin(root_text: str, command: str) -> tuple[Path, tuple[int, int, int, int]]:
    root, path = Path(root_text), Path(absolute(command))
    if not path.is_absolute():
        raise ValueError("native authority path is for another platform")
    no_links(root)
    no_links(path)
    root, path = root.resolve(strict=True), path.resolve(strict=True)
    if (
        path.is_relative_to(root)
        or not path.is_file()
        or not _link_count_ok(path, path.stat().st_nlink)
    ):
        raise ValueError("native authority must be outside project/worktree/write areas")
    return path, identity(path)


def protected_installation(path: Path, *, policy: Any = None) -> None:
    policy = guard_paths().native_principals(policy)
    no_links(path)
    if not path.is_file() or not _link_count_ok(path, path.stat().st_nlink):
        raise ValueError(f"{path}: native installation file/hard-link identity refused")
    allowed: set[str] = set()
    workers = set(policy["worker_principals"])
    if NATIVE_WINDOWS:
        allowed = {
            windows_host_sid(),
            "S-1-5-18",
            "S-1-5-32-544",
            TRUSTED_INSTALLER,
            *policy["trusted_extra_principals"],
        }
        if allowed & workers:
            raise ValueError(
                f"worker principal overlaps host writer authority: {allowed & workers}"
            )
    elif os.getuid() in workers or 0 in workers:  # type: ignore[attr-defined, unused-ignore]  # POSIX only
        raise ValueError("worker uid overlaps host/root writer authority")
    current = path
    while True:
        position = (
            "file" if current == path else "directory" if current == path.parent else "ancestor"
        )
        protected_file(current, position=position, allowed=allowed, workers=workers)
        if current.parent == current:
            break
        current = current.parent


def resolve(root: Path, command: str, *, policy: Any = None) -> Path:
    # Never consult cwd/PATH, including on cache hits. Recheck redirects/identity.
    guard_paths().native_principals(policy)
    absolute(command)
    no_links(root)
    root = root.resolve(strict=True)
    path, observed = _pin(str(root), command)
    no_links(path)
    if identity(path) != observed:
        raise ValueError("pinned native authority changed; restart/requalify")
    protected_installation(path, policy=policy)
    return path


def file_identity(path: Path) -> dict[str, Any]:
    """Full bytes and file identity; metadata-only pins cannot attest replacement."""
    before = identity(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if identity(path) != before:
        raise ValueError("executable changed during identity read")
    return {"path": str(path), "file_id": list(before[:2]), "size": before[2], "sha256": digest}


def cli_identity(
    root: Path, command: str, expected: object = None, *, policy: Any = None
) -> dict[str, Any]:
    try:
        current = file_identity(resolve(root, command, policy=policy))
    except OSError as exc:
        raise ValueError("native executable missing or unavailable; host launch refused") from exc
    if expected is not None and current != expected:
        raise ValueError("executable identity changed; retire/requalify before host launch")
    return current


def valid_identity(value: object) -> bool:
    return (
        isinstance(value, dict)
        and set(value) == {"path", "file_id", "size", "sha256"}
        and isinstance(value["path"], str)
        and bool(value["path"])
        and isinstance(value["file_id"], list)
        and len(value["file_id"]) == 2
        and all(type(v) is int and v >= 0 for v in value["file_id"])
        and type(value["size"]) is int
        and value["size"] >= 0
        and isinstance(value["sha256"], str)
        and re.fullmatch(r"[0-9a-f]{64}", value["sha256"]) is not None
    )


def bootstrap_identity(root: Path, command: Path, *, policy: Any = None) -> dict[str, Any]:
    """Executing project Python is the host bootstrap, never an arbitrary CLI.

    Its `.venv` namespace is denied to every worker by both backend guards. The
    configured reader must be this executing interpreter; an alternative must
    satisfy the same writer-boundary proof as native CLIs.
    """
    guard_paths().native_principals(policy)
    absolute(str(command))
    no_links(command)
    if command.resolve() != Path(sys.executable).resolve():
        return cli_identity(root, str(command), policy=policy)
    if ".venv" not in command.parts:
        return cli_identity(root, str(command), policy=policy)
    return file_identity(command.resolve())


def state_relative(value: str) -> str:
    parts = value.split("/")
    if (
        parts[:2] != ["tools", "agent-workflow"]
        or len(parts) < 3
        or "\\" in value
        or any(
            part in {"", ".", ".."}
            or part.rstrip(" .") != part
            or unicodedata.normalize("NFKC", part) != part
            for part in parts
        )
    ):
        raise ValueError("native state must be a literal directory under root-owned tooling")
    if any(
        part.casefold() in {".secrets", ".git", ".agents", ".claude", ".codex", ".gemini", ".venv"}
        for part in parts
    ):
        raise ValueError("native state overlaps private metadata")
    return value


def environment(root: Path, executable: Path, state_dir: str) -> dict[str, str]:
    # Required canonical root is the fixed host cwd. The required configured
    # home/temp state stays in the root tool namespace denied to every worker.
    # No ambient environment survives, including PATH, PSModulePath, Git config,
    # loaders, provider credentials or proxy variables.
    state = root / state_relative(state_dir)
    no_links(state, missing_ok=True)
    state.mkdir(parents=True, exist_ok=True)
    no_links(state)
    env = {
        name: str(state)
        for name in (
            "HOME",
            "USERPROFILE",
            "TEMP",
            "TMP",
            "TMPDIR",
            "APPDATA",
            "LOCALAPPDATA",
            "XDG_CONFIG_HOME",
            "XDG_CACHE_HOME",
        )
    }
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_TERMINAL_PROMPT="0",
        GIT_OPTIONAL_LOCKS="0",
        LC_ALL="C",
    )
    if NATIVE_WINDOWS:
        system_root = windows_roots()[0]
        env.update(SYSTEMROOT=str(system_root), WINDIR=str(system_root))
        env["PATH"] = os.pathsep.join((str(executable.parent), str(system_root / "System32")))
    else:
        env["PATH"] = str(executable.parent)
    return env


def controlled_run(*args: Any, **kwargs: Any) -> Any:
    """Root-owned native helper runner; Windows owns the tree before first execution."""
    source = Path(__file__).resolve().parent / "owned_process_tree.py"
    module = sys.modules.get("owned_process_tree")
    if module is None:
        spec = importlib.util.spec_from_file_location("owned_process_tree", source)
        if spec is None or spec.loader is None:
            raise ValueError("missing owned native runner")
        module = importlib.util.module_from_spec(spec)
        sys.modules["owned_process_tree"] = module
        spec.loader.exec_module(module)
    origin = getattr(module, "__file__", None)
    if not isinstance(origin, str) or Path(origin).resolve() != source:
        raise ValueError("foreign owned native runner")
    try:
        return module.run(*args, **kwargs)
    except module.TreeError as exc:
        raise ValueError(f"native process ownership failed: {exc}") from exc


def run(
    root: Path,
    argv: list[str],
    timeout: int,
    runner: Callable[..., Any] = controlled_run,
    *,
    state_dir: str,
    policy: Any = None,
    text: bool = True,
) -> Any:
    path = resolve(root, argv[0], policy=policy)
    return runner(
        [str(path), *argv[1:]],
        executable=str(path),
        cwd=str(root.resolve(strict=True)),
        env=environment(root, path, state_dir),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=text,
        timeout=timeout,
        check=False,
        **({"encoding": "utf-8"} if text else {}),
    )
