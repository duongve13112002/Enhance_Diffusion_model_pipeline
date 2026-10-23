"""Opaque, project-local runtime credential loading."""

from __future__ import annotations

import logging
import os
import re
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, NamedTuple

from image_correction.safe_artifact_io import read_at_most

from .paths import ProjectPathError, ProjectPaths
from .windows_acl_adapter import read_current_identity, read_file_sddl

_LOGGER = logging.getLogger(__name__)
# Protocol-bound SID text grammar (S-1-<authority>-<subauthorities>) for the current user.
_SID_PATTERN = re.compile(r"S-1-\d+(?:-\d+){1,14}")
# Protocol-bound SDDL grammar (Security Descriptor String Format). A principal is a two-letter
# alias or a SID; the authority may be hexadecimal above 2**32 and a SID has at most 15
# subauthorities. Anything outside these patterns is refused, never skipped.
_SDDL_PRINCIPAL = re.compile(r"[A-Z]{2}|S-1-(?:\d+|0x[0-9A-Fa-f]+)(?:-\d+){1,15}")
_SDDL_DACL_FLAGS = re.compile(r"(?:P|AR|AI)*")
_SDDL_ACE_FLAGS = re.compile(r"[A-Z]*")
_SDDL_ACE_RIGHTS = re.compile(r"[0-9A-Za-z]*")
_SDDL_ACE_GUID = re.compile(r"[0-9A-Fa-f-]*")
_SDDL_NULL_DACL = "NO_ACCESS_CONTROL"


class _AceType(NamedTuple):
    grants: bool
    callback: bool


# Safety-bound: the only ACE types a DACL can hold, in one table. An allow type grants access
# and its trustee must be allowlisted; a deny type grants nothing. A callback type may carry
# one trailing condition field. A type that is not listed refuses the whole descriptor.
_DACL_ACE_TYPES: dict[str, _AceType] = {
    "A": _AceType(grants=True, callback=False),
    "OA": _AceType(grants=True, callback=False),
    "XA": _AceType(grants=True, callback=True),
    "ZA": _AceType(grants=True, callback=True),
    "D": _AceType(grants=False, callback=False),
    "OD": _AceType(grants=False, callback=False),
    "XD": _AceType(grants=False, callback=True),
}
# Safety-bound: Windows prints some account SIDs as SDDL aliases, so the identity of the
# current user has two spellings. An alias is trusted only when the OS derived it from
# the current SID and the SID has exactly the shape the alias stands for; a bare alias
# that belongs to another account is never accepted.
_CURRENT_IDENTITY_ALIASES = {
    "SY": re.compile(r"S-1-5-18"),
    "LS": re.compile(r"S-1-5-19"),
    "NS": re.compile(r"S-1-5-20"),
    "LA": re.compile(r"S-1-5-21-\d+-\d+-\d+-500"),
    "LG": re.compile(r"S-1-5-21-\d+-\d+-\d+-501"),
}


class SecretLoadError(RuntimeError):
    """A redacted credential configuration error safe to expose to callers."""

    def __init__(self) -> None:
        super().__init__("Credential is unavailable or does not meet the security policy.")


@dataclass(frozen=True, slots=True, repr=False)
class LoadedSecret:
    """An in-memory secret whose representation never includes its value."""

    _value: str

    @property
    def value(self) -> str:
        """Return the value for immediate direct handoff to an authorized SDK."""

        return self._value

    def __repr__(self) -> str:
        return "LoadedSecret(<redacted>)"

    __str__ = __repr__


@dataclass(frozen=True, slots=True)
class _ParsedSddl:
    """Owner plus the trustees of every allow ACE; ``None`` when no DACL restricts access."""

    owner: str
    allowed_trustees: tuple[str, ...] | None


def _split_ace(text: str, start: int) -> tuple[list[str], int] | None:
    """Split the parenthesized ACE at ``start`` into its fields and return the next index.

    Semicolons split only at the top level, and parentheses inside a quoted string do not
    count, so a callback condition with nested groups stays one field. An unterminated
    group or string returns ``None``.
    """

    fields: list[str] = []
    depth = 0
    quoted = False
    begin = start + 1
    for index in range(start, len(text)):
        char = text[index]
        if quoted:
            quoted = char != '"'
        elif char == '"':
            quoted = True
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                fields.append(text[begin:index])
                return fields, index + 1
        elif char == ";" and depth == 1:
            fields.append(text[begin:index])
            begin = index + 1
    return None


def _is_one_group(text: str) -> bool:
    """True when ``text`` is exactly one non-empty balanced group (quotes respected).

    The text must start with ``(``, end with its match and hold something between them: an
    empty condition ``()`` is never emitted by Windows and is refused.
    """

    if not text.startswith("("):
        return False
    depth = 0
    quoted = False
    for index, char in enumerate(text):
        if quoted:
            quoted = char != '"'
        elif char == '"':
            quoted = True
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth <= 0:
                return depth == 0 and index == len(text) - 1 and bool(text[1:index].strip())
    return False


def _ace_grant(fields: list[str]) -> tuple[bool, str] | None:
    """Return (grants access, trustee) for a well-formed ACE, else ``None``."""

    kind = _DACL_ACE_TYPES.get(fields[0])
    if kind is None or len(fields) not in ((6, 7) if kind.callback else (6,)):
        return None
    _type, flags, rights, object_guid, inherited_guid, trustee = fields[:6]
    if len(fields) == 7 and not _is_one_group(fields[6]):
        return None
    if (
        _SDDL_ACE_FLAGS.fullmatch(flags) is None
        or _SDDL_ACE_RIGHTS.fullmatch(rights) is None
        or _SDDL_ACE_GUID.fullmatch(object_guid) is None
        or _SDDL_ACE_GUID.fullmatch(inherited_guid) is None
        or _SDDL_PRINCIPAL.fullmatch(trustee) is None
    ):
        return None
    return kind.grants, trustee


def _parse_sddl(sddl: str) -> _ParsedSddl | None:
    """Parse ``O:<owner>[G:<group>][D:<flags><aces>]`` strictly; ``None`` is a refusal.

    The whole string must match: an owner is required, the DACL is the last section, and
    only well-formed ACEs may follow its flags. A missing or NULL DACL parses with no
    trustees (it grants everyone access, so the caller refuses it).
    """

    if not sddl.isascii() or not sddl.isprintable() or not sddl.startswith("O:"):
        return None
    owner = _SDDL_PRINCIPAL.match(sddl, 2)
    if owner is None:
        return None
    position = owner.end()
    if sddl.startswith("G:", position):
        group = _SDDL_PRINCIPAL.match(sddl, position + 2)
        if group is None:
            return None
        position = group.end()
    if position == len(sddl):
        return _ParsedSddl(owner.group(), None)
    if not sddl.startswith("D:", position):
        return None
    position += 2
    flags = _SDDL_DACL_FLAGS.match(sddl, position)
    if flags is None:
        return None
    position = flags.end()
    # A NULL DACL grants everyone access. Windows emits it with any flag spelling in front
    # (``D:NO_ACCESS_CONTROL``, ``D:PNO_ACCESS_CONTROL``, ``D:PAINO_ACCESS_CONTROL``).
    if sddl.startswith(_SDDL_NULL_DACL, position):
        if position + len(_SDDL_NULL_DACL) != len(sddl):
            return None
        return _ParsedSddl(owner.group(), None)
    trustees: list[str] = []
    while position < len(sddl):
        if sddl[position] != "(":
            return None
        split = _split_ace(sddl, position)
        if split is None:
            return None
        fields, position = split
        grant = _ace_grant(fields)
        if grant is None:
            return None
        if grant[0]:
            trustees.append(grant[1])
    return _ParsedSddl(owner.group(), tuple(trustees))


def _mode_is_private(mode: int) -> bool:
    """True when no group or other permission bit is set."""

    return not stat.S_IMODE(mode) & (stat.S_IRWXG | stat.S_IRWXO)


@dataclass(frozen=True, slots=True)
class SecretLoader:
    """Load one bounded credential from the validated project ``.secrets`` directory."""

    paths: ProjectPaths
    max_bytes: int = 8192

    def __post_init__(self) -> None:
        if type(self.max_bytes) is not int or self.max_bytes < 1:
            raise ValueError("max_bytes must be positive.")

    def load(self, configured_path: str | Path) -> LoadedSecret:
        """Read a configured secret without exposing its location or contents in errors.

        The file is opened first and held: the permissions are checked on that open file
        (the descriptor's mode on POSIX; on Windows the held handle blocks delete, rename and
        replace, and its identity must equal the attested path's) and the bytes come from the
        same handle, so the object that was checked is the object that is read.
        """

        stage = "path"
        started = time.monotonic()
        try:
            path = self._validate_path(configured_path)
            stage = "open"
            with path.open("rb") as handle:
                stage = "permissions"
                self._validate_open_file(path, handle)
                stage = "read"
                value = self._read_one_line(handle)
        except (OSError, UnicodeError, ProjectPathError, ValueError) as error:
            # Only the stage, the exception class and the elapsed time are logged (never the
            # path, the text or the value), so an open failure, a policy refusal and a read
            # failure stay distinguishable.
            _LOGGER.warning(
                "secret_load_refused stage=%s exception_class=%s elapsed_seconds=%.1f",
                stage,
                type(error).__name__,
                time.monotonic() - started,
            )
            raise SecretLoadError() from None
        return LoadedSecret(value)

    def validate_file(self, configured_path: str | Path) -> Path:
        """Validate location and permissions of a file another library reads (no read).

        TLS certificate and private-key files are opened by the TLS stack itself, so the
        project only proves containment and restricted permissions here. This check is by
        name, so the window before that library opens the file stays open by design.
        """

        try:
            path = self._validate_path(configured_path)
            self._validate_permissions(path)
            if path.stat().st_size < 1 or path.stat().st_size > self.max_bytes:
                raise ValueError("Secret file size is outside its bound.")
        except (OSError, ProjectPathError, ValueError):
            raise SecretLoadError() from None
        return path

    def _validate_path(self, configured_path: str | Path) -> Path:
        supplied = Path(configured_path)
        if supplied.is_absolute() or len(supplied.parts) != 2 or supplied.parts[0] != ".secrets":
            raise ProjectPathError("Secret configuration must name a direct .secrets child.")
        if not supplied.name or supplied.name in {".", ".."}:
            raise ProjectPathError("Secret configuration is invalid.")
        unresolved_path = self.paths.root / supplied
        if unresolved_path.is_symlink():
            raise ProjectPathError("Secret configuration is invalid.")
        path = self.paths.resolve(
            supplied,
            approved_directories={".secrets"},
            require_exists=True,
        )
        if not path.is_file():
            raise ProjectPathError("Secret configuration is invalid.")
        return path

    @staticmethod
    def _validate_open_file(path: Path, handle: BinaryIO) -> None:
        """Check the permissions of the file ``handle`` holds open at ``path``."""

        if os.name == "nt":
            SecretLoader._validate_permissions(path)
            SecretLoader._require_same_file(handle, path)
        elif os.name == "posix":
            if not _mode_is_private(os.fstat(handle.fileno()).st_mode):
                raise ValueError("Secret permissions are too broad.")
        else:
            raise ValueError("Unsupported permission platform.")

    @staticmethod
    def _require_same_file(handle: BinaryIO, path: Path) -> None:
        """Refuse unless the held handle and the attested path are one file (both identified)."""

        opened = os.fstat(handle.fileno())
        named = os.stat(path)
        if (
            not opened.st_dev
            or not opened.st_ino
            or (opened.st_dev, opened.st_ino) != (named.st_dev, named.st_ino)
        ):
            raise ValueError("Secret file changed during validation.")

    @staticmethod
    def _validate_permissions(path: Path) -> None:
        """Reject secret files accessible to broad POSIX or Windows principals (by name)."""

        if os.name == "nt":
            sddl, current_sid, current_token = SecretLoader._read_windows_security(path)
            if not SecretLoader._windows_sddl_is_restricted(sddl, current_sid, current_token):
                raise ValueError("Secret permissions are too broad.")
            return
        if os.name == "posix":
            if not _mode_is_private(path.stat().st_mode):
                raise ValueError("Secret permissions are too broad.")
            return
        raise ValueError("Unsupported permission platform.")

    @staticmethod
    def _read_windows_security(path: Path) -> tuple[str, str, str]:
        """Return the file SDDL, the current SID and that SID in the SDDL spelling.

        Both come from in-process Win32 calls. The third value is the OS conversion of the
        current SID, so an account that Windows abbreviates (for example the built-in
        Administrator as ``LA``) is recognised without trusting any alias that was not
        derived here.
        """

        sddl = read_file_sddl(path)
        current_sid, current_token = read_current_identity()
        if (
            "D:" in sddl
            and SecretLoader._current_identity_tokens(current_sid, current_token) is not None
        ):
            return sddl, current_sid, current_token
        raise ValueError("Secret ACL could not be verified.")

    @staticmethod
    def _current_identity_tokens(current_sid: str, current_token: str) -> frozenset[str] | None:
        """Return the SDDL spellings of the current user, or None when they do not bind."""

        if _SID_PATTERN.fullmatch(current_sid) is None:
            return None
        if current_token == current_sid:
            return frozenset({current_sid})
        alias = _CURRENT_IDENTITY_ALIASES.get(current_token)
        if alias is not None and alias.fullmatch(current_sid) is not None:
            return frozenset({current_sid, current_token})
        return None

    @staticmethod
    def _windows_sddl_is_restricted(sddl: str, current_sid: str, current_token: str) -> bool:
        current = SecretLoader._current_identity_tokens(current_sid, current_token)
        if current is None:
            return False
        parsed = _parse_sddl(sddl)
        if parsed is None or parsed.allowed_trustees is None:
            return False
        owner_allowlist = {
            *current,
            "SY",
            "BA",
            "S-1-5-18",
            "S-1-5-32-544",
        }
        if parsed.owner not in owner_allowlist:
            return False
        trustee_allowlist = owner_allowlist | {
            "CO",
            "OW",
            "S-1-3-0",
            "S-1-3-4",
        }
        return all(trustee in trustee_allowlist for trustee in parsed.allowed_trustees)

    def _read_one_line(self, handle: BinaryIO) -> str:
        raw = read_at_most(handle, self.max_bytes + 1)
        if len(raw) > self.max_bytes:
            raise ValueError("Secret exceeds the configured bound.")
        if raw.endswith(b"\r\n"):
            raw = raw[:-2]
        elif raw.endswith(b"\n"):
            raw = raw[:-1]
        if not raw or b"\n" in raw or b"\r" in raw or b"\x00" in raw:
            raise ValueError("Secret must contain exactly one non-empty line.")
        value = raw.decode("utf-8")
        if value != value.strip():
            raise ValueError("Secret must not have leading or trailing whitespace.")
        return value
