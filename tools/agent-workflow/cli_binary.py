"""Identity of a user-installed worker CLI (decisions 614, 647): resolve it, check it, hash it, verify it per turn.

The CLI is the one the user installed: an absolute path as configured, or a bare name found on the PATH. Either way
it must lie inside the CLI's configured `install_dirs`, be a native executable (no shim, no script), have no link or
reparse point on any path component, and be disjoint from every path the worker can write (a worker must not be
able to replace the program that confines it). There is no fallback to another binary. The version is recorded,
never pinned here: a pin is a separate, explicit profile value (`version_policy`). Nothing in this module opens a
CLI's home or credential directory, and it never starts anything but `<binary> --version` (stdin closed, bounded by
the configured timeout, one anchored output line).

It also validates `cli_runtime.json` (the `claude` and `antigravity` blocks) and reads and writes the hook-probe
record: evidence that a (version, SHA-256) pair passed the host hook probe.
"""

from __future__ import annotations

import ctypes
import datetime
import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any


def _spawn_flags() -> Any:
    """spawn_flags.py next to this module (decision 756): the `--version` child gets no console window."""
    module = sys.modules.get("spawn_flags")
    if module is None:
        path = Path(__file__).resolve().with_name("spawn_flags.py")
        spec = importlib.util.spec_from_file_location("spawn_flags", path)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules["spawn_flags"] = module
        spec.loader.exec_module(module)
    return module


# Platform mechanics, not deployment choices (protocol-bound): shims break the `-c` quoting of the command line and
# run a second program that this module would not have identified.
SHIM_SUFFIXES = (".cmd", ".bat", ".ps1", ".vbs", ".sh")
NATIVE_SUFFIXES = (
    ".exe",
    ".com",
)  # Windows executables a bare name may resolve to (protocol-bound)
SCRIPT_MAGIC = b"#!"
VERSION_ARGUMENT = "--version"
VERSION_NUMBER = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
ANSI_SEQUENCE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
# `binary_change`: what a changed binary (new hash or path) means for a running worker. `refuse`: the next turn is
# refused. `reverify`: every check above is run again on the new binary and it is recorded only if all pass.
BINARY_CHANGE = ("refuse", "reverify")
INSTALLED_VERSION = (
    "installed"  # `version` value that accepts whatever is installed (identity recorded, verified)
)
DEFAULT_HOME = "default"  # `home` value that leaves the home to the CLI itself
HASH_CHUNK = 1 << 20
PROBE_SCHEMA = 1
SHA256_TEXT = re.compile(r"[0-9a-f]{64}")
ACCOUNT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
# cli_runtime.json: every key of a block is required (no source default); the second tuple names what the block is.
RUNTIME_BLOCKS: dict[str, tuple[str, ...]] = {
    "claude": (
        "command",
        "install_dirs",
        "version",
        "home",
        "binary_change",
        "check_timeout_seconds",
        "owned_exit_settle_milliseconds",
    ),
    "antigravity": (
        "command",
        "install_dirs",
        "account",
        "version",
        "home",
        "binary_change",
        "review",
    ),
}
# antigravity.review (decision 713): the read-only review launcher's profile; every key is required, no source default.
REVIEW_KEYS = (
    "model",
    "timeout_minutes",
    "deadline_seconds",
    "hook_timeout_seconds",
    "max_snapshot_files",
    "max_snapshot_bytes",
    "agent_config_names",
    "builds",
)
BUILD_KEYS = ("sha256", "matcher", "status")
BUILD_STATUSES = (
    "probed",
    "unprobed",
)  # protocol-bound: whether a live probe measured the build's hook contract
REVIEW_MODEL = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"
)  # artifact-bound: a plain model id, never an option
REVIEW_MATCHER = re.compile(r"[\x21-\x7e]+")  # artifact-bound: printable ASCII without spaces
REVIEW_HOOKS_FOLDER = (
    ".agents"  # artifact-bound: the folder the launcher writes its hooks file into
)
# protocol-bound: the integer width of the API each review number reaches. The launcher passes the deadline to .NET
# `WaitForExit(int milliseconds)` (2147483 s * 1000 fits Int32), the minute and hook seconds as Int32, and both snapshot
# limits to the guard as text, bounded by the PowerShell loader's Int64 numbers. A larger value is refused by name in
# both loaders (agy-binary.ps1 AgyReviewIntMax mirrors this table) instead of failing in a cast at launch.
REVIEW_INT_MAX = {
    "timeout_minutes": 2147483647,
    "deadline_seconds": 2147483,
    "hook_timeout_seconds": 2147483647,
    "max_snapshot_files": 9223372036854775807,
    "max_snapshot_bytes": 9223372036854775807,
}


class BinaryError(ValueError):
    """The CLI cannot be identified or is not acceptable; the message names the reason."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            while chunk := stream.read(HASH_CHUNK):
                digest.update(chunk)
    except OSError as exc:
        raise BinaryError(f"cannot hash {path}: {type(exc).__name__}") from exc
    return digest.hexdigest()


def _signature(path: Path) -> tuple[int, int]:
    try:
        info = path.stat()
    except OSError as exc:
        raise BinaryError(f"cannot inspect {path}: {type(exc).__name__}") from exc
    return info.st_size, info.st_mtime_ns


def stable_sha256(path: Path) -> tuple[str, tuple[int, int]]:
    """(SHA-256, (size, mtime_ns)) of a file that did not change while it was read; a file being written (an update
    in progress) is refused as unstable instead of hashed half-written."""
    before = _signature(path)
    digest = sha256_file(path)
    if _signature(path) != before:
        raise BinaryError(
            f"{path} changed while it was hashed (an update may be running); unstable"
        )
    return digest, before


def _long_form(text: str) -> str:
    """Windows 8.3 short names expanded (`PROGRA~1`); other platforms and missing paths unchanged."""
    windll = getattr(ctypes, "windll", None) if sys.platform == "win32" else None
    if windll is None:
        return text
    buffer = ctypes.create_unicode_buffer(32768)
    length = windll.kernel32.GetLongPathNameW(text, buffer, len(buffer))
    return str(buffer.value) if 0 < length < len(buffer) else text


def canonical(path: str | os.PathLike[str]) -> Path:
    """Links resolved, Windows short names expanded: the path every comparison is made on."""
    return Path(_long_form(os.path.realpath(os.fspath(path))))


def comparable(path: str | os.PathLike[str]) -> Path:
    """`canonical`, case-folded on Windows (its file systems ignore case): the only form two paths are compared in."""
    found = canonical(path)
    return Path(str(found).casefold()) if sys.platform == "win32" else found


def inside(child: str | os.PathLike[str], parent: str | os.PathLike[str]) -> bool:
    return comparable(child).is_relative_to(comparable(parent))


def refuse_link_components(path: Path) -> None:
    """Every component of the path, root to leaf, by metadata only: a symlink, junction or other reparse point can be
    retargeted between the check and the launch. A component that does not exist ends the walk (nothing is linked
    below it)."""
    absolute = Path(os.path.abspath(path))
    for part in (*reversed(absolute.parents), absolute):
        try:
            info = part.lstat()
        except FileNotFoundError:
            return
        except OSError as exc:
            raise BinaryError(f"cannot inspect path metadata {part}: {type(exc).__name__}") from exc
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        ):
            raise BinaryError(f"{part} is a link or reparse point (in the path of {path}); refused")


def refuse_shim(path: Path) -> None:
    """A native executable only: a script wrapper (by suffix or by `#!`) is another program."""
    if path.suffix.lower() in SHIM_SUFFIXES:
        raise BinaryError(
            f"{path} is a shim, which breaks -c quoting; name the native executable by absolute path"
        )
    try:
        with path.open("rb") as stream:
            head = stream.read(len(SCRIPT_MAGIC))
    except OSError as exc:
        raise BinaryError(f"cannot read {path}: {type(exc).__name__}") from exc
    if head == SCRIPT_MAGIC:
        raise BinaryError(f"{path} is a script (#!), not a native executable; refused")


def refuse_outside_install_dirs(path: Path, install_dirs: Sequence[str]) -> None:
    if not install_dirs:
        raise BinaryError("install_dirs is empty; refused")
    if not any(inside(path, folder) for folder in install_dirs):
        raise BinaryError(f"{path} is outside install_dirs ({', '.join(install_dirs)}); refused")


def refuse_protected_location(path: Path, protected: Sequence[Path]) -> None:
    """Disjointness both ways (decision 614): the worker writes its checkout, scratch and write grants, so the
    binary and its folder must lie inside none of them, and none of them inside the binary's folder."""
    found = comparable(path)
    parent = found.parent
    for area in protected:
        other = comparable(area)
        if found.is_relative_to(other) or other.is_relative_to(parent):
            raise BinaryError(
                f"{path} and {area} overlap, and the worker can write {area}; refused"
            )


def expand_install_dirs(values: Sequence[str]) -> list[str]:
    """`~` expanded once, at start, so a stored row never depends on a later environment."""
    return [str(Path(os.path.expanduser(value))) for value in values]


def _search_dirs(search_path: str | None) -> list[str]:
    return [folder for folder in (search_path or "").split(os.pathsep) if folder]


def find_native_on_path(name: str, search_path: str | None) -> str | None:
    """A bare name looked up in `search_path` among native executables only. On Windows the candidates are `name`
    plus a native suffix (NATIVE_SUFFIXES), never the PATHEXT order, so a shim (`codex.cmd`) can never win over, or
    stand in for, the program it wraps; elsewhere an executable file named exactly `name`. Folder order decides."""
    if sys.platform != "win32":
        return shutil.which(name, path=search_path)
    suffix = Path(name).suffix.lower()
    candidates = (
        (name,) if suffix in NATIVE_SUFFIXES else tuple(name + ext for ext in NATIVE_SUFFIXES)
    )
    for folder in _search_dirs(search_path):
        for candidate in candidates:
            path = Path(folder) / candidate
            if path.is_file():
                return str(path)
    return None


def _shim_hint(name: str, search_path: str | None) -> str:
    """When only shims of `name` exist on the search path, name the fix (the shim is never run)."""
    if sys.platform != "win32":
        return ""
    for folder in _search_dirs(search_path):
        for suffix in SHIM_SUFFIXES:
            if (Path(folder) / (name + suffix)).is_file():
                return (
                    f"; only a shim ({name}{suffix}) was found, and a shim is never run: set the command to the "
                    "absolute path of the native executable inside install_dirs in the local profile copy "
                    "(npm installs keep it under node_modules/@openai/<platform package>/vendor/<triple>/bin)"
                )
    return ""


def resolve_command(command: Sequence[str], search_path: str | None) -> list[str]:
    """`command` with its first word made absolute. A path is used as given (it must be a file); a bare name is
    looked up on `search_path` only. A miss is an error: no other binary is ever substituted."""
    if not command or not command[0]:
        raise BinaryError("empty command")
    first = command[0]
    if os.path.isabs(first) or os.sep in first or (os.altsep and os.altsep in first):
        path = Path(first)
        if not path.is_absolute():
            raise BinaryError(f"{first!r}: use an absolute path or a bare executable name")
        if not path.is_file():
            raise BinaryError(f"executable not found: {first}")
        resolved = str(path)
    else:
        if Path(first).suffix.lower() in SHIM_SUFFIXES:
            raise BinaryError(
                f"{first} is a shim, which breaks -c quoting; name the native executable by absolute path"
            )
        found = find_native_on_path(first, search_path)
        if found is None:
            raise BinaryError(
                f"executable {first!r} not found on PATH{_shim_hint(first, search_path)}"
            )
        resolved = found
    if Path(resolved).suffix.lower() in SHIM_SUFFIXES:
        raise BinaryError(
            f"{resolved} is a shim, which breaks -c quoting; name the native executable by absolute path"
        )
    return [resolved, *command[1:]]


def parse_version(text: str, prefix: str, suffixes: Sequence[str] = ("",)) -> str:
    """The x.y.z of the one line `<prefix>x.y.z<suffix>` of a `--version` output (colour codes removed); a banner,
    a second line, a warning or a prerelease is refused."""
    lines = [line.strip() for line in ANSI_SEQUENCE.sub("", text).splitlines() if line.strip()]
    if len(lines) != 1:
        raise BinaryError(f"`{VERSION_ARGUMENT}` printed {len(lines)} lines; one line expected")
    line = lines[0]
    if line.startswith(prefix):
        rest = line[len(prefix) :]
        for suffix in suffixes:
            core = rest[: len(rest) - len(suffix)] if suffix else rest
            if rest.endswith(suffix) and VERSION_NUMBER.fullmatch(core):
                return core
    raise BinaryError(f"unexpected version output {line[:80]!r} (expected {prefix!r} + x.y.z)")


def identify(
    command: Sequence[str],
    *,
    protected: Sequence[Path],
    install_dirs: Sequence[str],
    search_path: str | None,
    env: Mapping[str, str],
    timeout: float,
    version_prefix: str,
    version_suffixes: Sequence[str] = ("",),
    runner: Callable[..., Any] = subprocess.run,
    cwd: str | os.PathLike[str] | None = None,
    expected: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """{command, path, version, sha256} of the CLI that would run now, after every check of the module docstring.
    `cwd` is the folder `--version` runs in (callers pass the project root, never the ambient directory); `expected`
    is the recorded {path, sha256} when a changed binary is refused (`binary_change=refuse`): the bytes are compared
    to it BEFORE anything is run, so a replaced binary never executes, not even for its version."""
    resolved = resolve_command(command, search_path)
    binary = Path(resolved[0])
    refuse_outside_install_dirs(binary, install_dirs)
    refuse_link_components(binary)
    refuse_shim(binary)
    refuse_protected_location(binary, protected)
    digest, signature = stable_sha256(binary)
    if expected is not None and not same_binary(expected, {"path": resolved[0], "sha256": digest}):
        raise BinaryError(
            f"{resolved[0]} differs from the recorded binary "
            f"({str(expected['sha256'])[:12]} -> {digest[:12]}); not run; retire and restart the worker "
            "(binary_change=refuse)"
        )
    try:
        done = runner(
            [*resolved, VERSION_ARGUMENT],
            cwd=None if cwd is None else os.fspath(cwd),
            env=dict(env),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            **_spawn_flags().with_no_window(),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise BinaryError(f"`{VERSION_ARGUMENT}` failed: {type(exc).__name__}") from exc
    if done.returncode != 0:
        raise BinaryError(f"`{VERSION_ARGUMENT}` exited with {done.returncode}")
    if _signature(binary) != signature:
        raise BinaryError(f"{binary} changed while its version was read; unstable")
    return {
        "command": resolved,
        "path": resolved[0],
        "version": parse_version(done.stdout, version_prefix, version_suffixes),
        "sha256": digest,
    }


def recorded_binary_problem(record: object) -> str | None:
    """None when `record` is a well-formed stored identity ({path, version, sha256})."""
    if not isinstance(record, dict) or set(record) != {"path", "version", "sha256"}:
        return "binary must be null or {path, version, sha256}"
    path, version, digest = record["path"], record["version"], record["sha256"]
    if not isinstance(path, str) or not path.strip() or not os.path.isabs(path):
        return "binary.path must be an absolute path"
    if not isinstance(version, str) or VERSION_NUMBER.fullmatch(version) is None:
        return "binary.version must be x.y.z"
    if not isinstance(digest, str) or SHA256_TEXT.fullmatch(digest) is None:
        return "binary.sha256 must be 64 lowercase hex digits"
    return None


def same_binary(recorded: Mapping[str, Any], current: Mapping[str, Any]) -> bool:
    return bool(recorded["sha256"] == current["sha256"] and recorded["path"] == current["path"])


def verify_recorded(record: Mapping[str, Any]) -> None:
    """Re-hash the recorded binary right before it is launched (the narrowest check-to-use window a launcher can
    have without owning the file): any difference from the recorded identity is refused."""
    digest, _ = stable_sha256(Path(record["path"]))
    if digest != record["sha256"]:
        raise BinaryError(
            f"{record['path']} changed since it was identified "
            f"({str(record['sha256'])[:12]} -> {digest[:12]}); refused"
        )


def home_variable() -> str:
    """The variable Python derives the user's home from (`Path.home`)."""
    return "USERPROFILE" if sys.platform == "win32" else "HOME"


def refuse_home_divergence(env: Mapping[str, str], derived_from: str | os.PathLike[str]) -> None:
    """Under a `default` home the launcher derives `~/<home dir>` from `derived_from` (its own `Path.home()`); the
    child must see the same profile, or it would use a home the credential deny does not cover. Whether the CLI
    itself honours that variable cannot be known without launching it (residual, see the 647 task file)."""
    wanted = home_variable()
    value = next((v for k, v in env.items() if k.upper() == wanted), None)
    if not value or not value.strip():
        raise BinaryError(
            f"the child environment has no {wanted}; the default home cannot be bound"
        )
    if comparable(value) != comparable(derived_from):
        raise BinaryError(
            f"the child's {wanted} ({value}) differs from the profile the default home was derived from "
            f"({derived_from}); refused"
        )


# ---- cli_runtime.json ----------------------------------------------------------------------------------------


def _is_placeholder(text: str) -> bool:
    stripped = text.strip()
    return stripped.startswith("<") and stripped.endswith(">")


def _plain_text(owner: str, key: str, value: object, spaces: bool = False) -> str:
    if not isinstance(value, str) or not value.strip():
        raise BinaryError(f"{owner}, field {key!r}: expected a non-empty string")
    if _is_placeholder(value):
        raise BinaryError(f"{owner}, field {key!r}: {value!r} is a placeholder; set the real value")
    if any(ord(c) < 32 or ord(c) == 127 for c in value) or (
        not spaces and any(c.isspace() for c in value)
    ):
        raise BinaryError(
            f"{owner}, field {key!r}: control or white-space characters are not allowed"
        )
    return value


def _absolute_text(text: str) -> bool:
    """An absolute path in either spelling (a Windows profile loads on Linux CI too); `~` counts as absolute."""
    return (
        text.startswith("~")
        or PureWindowsPath(text).is_absolute()
        or PurePosixPath(text).is_absolute()
    )


def validate_command(owner: str, value: object) -> str:
    """One executable (a path or a bare name) and nothing else: arguments never come from configuration."""
    if isinstance(value, list):
        raise BinaryError(f"{owner}, field 'command': expected one executable, not a list")
    command = _plain_text(owner, "command", value, spaces=True)
    if command.startswith("-"):
        raise BinaryError(f"{owner}, field 'command': an executable cannot start with '-'")
    if Path(command).suffix.lower() in SHIM_SUFFIXES:
        raise BinaryError(
            f"{owner}, field 'command': a shim is refused; name the native executable"
        )
    return command


def validate_install_dirs(owner: str, value: object) -> list[str]:
    """A non-empty list of absolute directories (`~` allowed), no `..`, no repeats: where the CLI may live."""
    if not isinstance(value, list) or not value:
        raise BinaryError(
            f"{owner}, field 'install_dirs': expected a non-empty list of directories"
        )
    out: list[str] = []
    for item in value:
        text = _plain_text(owner, "install_dirs", item, spaces=True)
        if not _absolute_text(text) or ".." in re.split(r"[\\/]", text):
            raise BinaryError(
                f"{owner}, field 'install_dirs': expected an absolute directory without '..': {text!r}"
            )
        if text in out:
            raise BinaryError(f"{owner}, field 'install_dirs': {text!r} is listed twice")
        out.append(text)
    return out


def validate_version_policy(owner: str, value: object) -> str:
    version = _plain_text(owner, "version", value)
    if version != INSTALLED_VERSION and VERSION_NUMBER.fullmatch(version) is None:
        raise BinaryError(
            f"{owner}, field 'version': \"{INSTALLED_VERSION}\" or an exact x.y.z: {value!r}"
        )
    return version


def validate_binary_change(owner: str, value: object) -> str:
    if value not in BINARY_CHANGE:
        raise BinaryError(
            f"{owner}, field 'binary_change': one of {', '.join(BINARY_CHANGE)}: {value!r}"
        )
    return str(value)


def _positive_int(owner: str, key: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise BinaryError(f"{owner}, field {key!r}: expected a positive integer")
    return value


def _ascii_fold(text: str) -> str:
    """The one folding rule of both loaders for entry names: A-Z to a-z, every other character unchanged.

    Not str.casefold (it maps U+017F to "s"); PowerShell's ToLowerInvariant is not casefold either, so a rule that
    both can state exactly is the ASCII one. NTFS and ext4 do not fold non-ASCII letters into ASCII ones.
    """
    return "".join(chr(ord(c) + 32) if "A" <= c <= "Z" else c for c in text)


def _review_entry_name(owner: str, value: object) -> str:
    text = _plain_text(owner, "agent_config_names", value)
    if "/" in text or "\\" in text or ":" in text or text in (".", ".."):
        raise BinaryError(
            f"{owner}, field 'agent_config_names': a plain entry name, not a path: {text!r}"
        )
    return text


def validate_review(owner: str, value: object) -> dict[str, Any]:
    """The `review` object of the antigravity block: unknown, missing, null or malformed values are refused."""
    owner = f"{owner}, review"
    if not isinstance(value, dict):
        raise BinaryError(f"{owner}: expected an object")
    unknown = sorted(set(value) - set(REVIEW_KEYS))
    if unknown:
        raise BinaryError(f"{owner}: unknown key(s) {', '.join(unknown)}")
    for key in REVIEW_KEYS:
        if key not in value:
            raise BinaryError(f"{owner}: missing field {key!r}")
    model = _plain_text(owner, "model", value["model"])
    if REVIEW_MODEL.fullmatch(model) is None:
        raise BinaryError(
            f"{owner}, field 'model': a plain model id (letters, digits, . _ -): {model!r}"
        )
    out: dict[str, Any] = {"model": model}
    for key in (
        "timeout_minutes",
        "deadline_seconds",
        "hook_timeout_seconds",
        "max_snapshot_files",
        "max_snapshot_bytes",
    ):
        number = _positive_int(owner, key, value[key])
        if number > REVIEW_INT_MAX[key]:
            raise BinaryError(
                f"{owner}, field {key!r}: above the supported maximum {REVIEW_INT_MAX[key]}"
            )
        out[key] = number
    names = value["agent_config_names"]
    if not isinstance(names, list) or not names:
        raise BinaryError(
            f"{owner}, field 'agent_config_names': expected a non-empty list of entry names"
        )
    checked = [_review_entry_name(owner, n) for n in names]
    folded = [_ascii_fold(n) for n in checked]
    if len(set(folded)) != len(folded):
        raise BinaryError(
            f"{owner}, field 'agent_config_names': a name is listed twice (case-insensitively)"
        )
    if REVIEW_HOOKS_FOLDER not in folded:
        raise BinaryError(
            f"{owner}, field 'agent_config_names': must include {REVIEW_HOOKS_FOLDER}"
        )
    out["agent_config_names"] = checked
    builds = value["builds"]
    if not isinstance(builds, list) or not builds:
        raise BinaryError(f"{owner}, field 'builds': expected a non-empty list of agy builds")
    seen: list[str] = []
    out_builds: list[dict[str, str]] = []
    for item in builds:
        if not isinstance(item, dict) or set(item) != set(BUILD_KEYS):
            raise BinaryError(
                f"{owner}, field 'builds': each entry has exactly {', '.join(BUILD_KEYS)}"
            )
        sha = item["sha256"]
        if not isinstance(sha, str) or SHA256_TEXT.fullmatch(sha) is None:
            raise BinaryError(f"{owner}, field 'builds': sha256 must be 64 lower-case hex digits")
        if sha in seen:
            raise BinaryError(f"{owner}, field 'builds': {sha} is listed twice")
        seen.append(sha)
        matcher = item["matcher"]
        if not isinstance(matcher, str) or REVIEW_MATCHER.fullmatch(matcher) is None:
            raise BinaryError(
                f"{owner}, field 'builds': matcher must be printable ASCII without spaces"
            )
        if item["status"] not in BUILD_STATUSES:
            raise BinaryError(
                f"{owner}, field 'builds': status is one of {', '.join(BUILD_STATUSES)}"
            )
        out_builds.append({"sha256": sha, "matcher": matcher, "status": str(item["status"])})
    out["builds"] = out_builds
    return out


def validate_block(name: str, entry: object) -> dict[str, Any]:
    """One block of cli_runtime.json, fully validated: unknown, missing, `null` or placeholder values are refused."""
    owner = f"cli_runtime {name}"
    keys = RUNTIME_BLOCKS.get(name)
    if keys is None:
        raise BinaryError(f"cli_runtime: unknown block {name!r}")
    if not isinstance(entry, dict):
        raise BinaryError(f"{owner}: expected an object")
    unknown = sorted(set(entry) - set(keys))
    if unknown:
        raise BinaryError(f"{owner}: unknown key(s) {', '.join(unknown)}")
    for key in keys:
        if key not in entry:
            raise BinaryError(f"{owner}: missing field {key!r}")
    out: dict[str, Any] = {
        "command": validate_command(owner, entry["command"]),
        "install_dirs": validate_install_dirs(owner, entry["install_dirs"]),
        "version": validate_version_policy(owner, entry["version"]),
        "binary_change": validate_binary_change(owner, entry["binary_change"]),
    }
    home = entry["home"]
    if name == "antigravity":
        # Antigravity runs as its own account and has no documented home override: only its own profile is possible.
        if home != DEFAULT_HOME:
            raise BinaryError(
                f"{owner}, field 'home': only \"{DEFAULT_HOME}\" is supported (no documented home override)"
            )
        out["home"] = DEFAULT_HOME
        account = _plain_text(owner, "account", entry["account"])
        if ACCOUNT_NAME.fullmatch(account) is None:
            raise BinaryError(f"{owner}, field 'account': a plain account name: {account!r}")
        out["account"] = account
        out["review"] = validate_review(owner, entry["review"])
    else:
        out["home"] = _plain_text(owner, "home", home, spaces=True)
        out["check_timeout_seconds"] = _positive_int(
            owner, "check_timeout_seconds", entry["check_timeout_seconds"]
        )
        out["owned_exit_settle_milliseconds"] = _positive_int(
            owner, "owned_exit_settle_milliseconds", entry["owned_exit_settle_milliseconds"]
        )
    return out


def load_runtime(path: Path, name: str) -> dict[str, Any]:
    """Block `name` of the cli_runtime.json at `path`, validated; the file must hold exactly the known blocks."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError) as exc:
        raise BinaryError(
            f"cli runtime {path}: unreadable or not JSON: {type(exc).__name__}"
        ) from exc
    if not isinstance(raw, dict):
        raise BinaryError(f"cli runtime {path}: expected an object")
    raw.pop("_comment", None)
    if set(raw) != set(RUNTIME_BLOCKS):
        raise BinaryError(
            f"cli runtime {path}: expected exactly the blocks {', '.join(RUNTIME_BLOCKS)} (found {sorted(raw)})"
        )
    return validate_block(name, raw[name])


# ---- hook-probe record ---------------------------------------------------------------------------------------


def read_probe_records(path: Path) -> list[dict[str, str]]:
    """The records of a probe file; a missing file has none. A damaged file is an error, never an empty list."""
    if not path.exists():
        return []
    try:
        body = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError) as exc:
        raise BinaryError(f"hook-probe record {path} is unreadable: {type(exc).__name__}") from exc
    records = body.get("records") if isinstance(body, dict) else None
    if (
        not isinstance(body, dict)
        or body.get("schema") != PROBE_SCHEMA
        or not isinstance(records, list)
    ):
        raise BinaryError(f"hook-probe record {path} has an unknown shape")
    out: list[dict[str, str]] = []
    for item in records:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("version"), str)
            or not isinstance(item.get("sha256"), str)
            or not isinstance(item.get("recorded_at"), str)
        ):
            raise BinaryError(f"hook-probe record {path} holds a malformed entry")
        fingerprint = item.get("hook_fingerprint")
        if "hook_fingerprint" in item and (
            not isinstance(fingerprint, str) or SHA256_TEXT.fullmatch(fingerprint) is None
        ):
            raise BinaryError(f"hook-probe record {path} holds an invalid hook fingerprint")
        row = {k: item[k] for k in ("version", "sha256", "recorded_at")}
        if fingerprint is not None:
            row["hook_fingerprint"] = fingerprint
        out.append(row)
    return out


def probe_passed(path: Path, version: str, sha256: str, fingerprint: str) -> bool:
    return any(
        r["version"] == version
        and r["sha256"] == sha256
        and r.get("hook_fingerprint") == fingerprint
        for r in read_probe_records(path)
    )


def add_probe_record(path: Path, version: str, sha256: str, fingerprint: str) -> None:
    """Record the binary and the effective host hooks after a passing probe."""
    if VERSION_NUMBER.fullmatch(version) is None or any(
        SHA256_TEXT.fullmatch(value) is None for value in (sha256, fingerprint)
    ):
        raise BinaryError("refusing to record a malformed version or hash")
    records = read_probe_records(path)
    if not any(
        r["version"] == version
        and r["sha256"] == sha256
        and r.get("hook_fingerprint") == fingerprint
        for r in records
    ):
        stamp = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        records.append(
            {
                "version": version,
                "sha256": sha256,
                "recorded_at": stamp,
                "hook_fingerprint": fingerprint,
            }
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".probe-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump({"schema": PROBE_SCHEMA, "records": records}, stream, indent=2)
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise
