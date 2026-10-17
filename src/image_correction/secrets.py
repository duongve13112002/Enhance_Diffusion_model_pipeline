"""Opaque, project-local runtime credential loading."""

from __future__ import annotations

import logging
import os
import re
import stat
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from .paths import ProjectPathError, ProjectPaths
from .windows_acl_adapter import (
    POWERSHELL_PIPE_ENCODING,
    POWERSHELL_PIPE_ERRORS,
    POWERSHELL_READ_PATH,
    encode_powershell_path,
    trusted_powershell,
    trusted_powershell_environment,
    trusted_powershell_working_directory,
)

_LOGGER = logging.getLogger(__name__)
_SDDL_ACE_PATTERN = re.compile(
    r"\((?P<type>[^;]+);[^;]*;(?P<rights>[^;]*);[^;]*;[^;]*;"
    r"(?P<trustee>[^;)]+)[^)]*\)"
)
_SDDL_OWNER_PATTERN = re.compile(r"O:(?P<owner>.*?)(?=(?:G|D|S):|$)")
_WINDOWS_ALLOW_ACE_TYPES = frozenset({"A", "OA", "XA", "ZA"})
# Protocol-bound SID text grammar (S-1-<authority>-<subauthorities>).
_SID_PATTERN = re.compile(r"S-1-\d+(?:-\d+){1,14}")
# Safety-bound: Windows prints some account SIDs as SDDL aliases, so the identity of the
# current user has two spellings. An alias is trusted only when the probe derived it from
# the current SID and the SID has exactly the shape the alias stands for; a bare alias
# that belongs to another account is never accepted.
_CURRENT_IDENTITY_ALIASES = {
    "SY": re.compile(r"S-1-5-18"),
    "LS": re.compile(r"S-1-5-19"),
    "NS": re.compile(r"S-1-5-20"),
    "LA": re.compile(r"S-1-5-21-\d+-\d+-\d+-500"),
    "LG": re.compile(r"S-1-5-21-\d+-\d+-\d+-501"),
}
# Safety-bound, not a user setting: it only stops a hung fail-closed ACL probe. The probe
# starts PowerShell, whose cold start exceeded 5 seconds on a loaded CI runner and refused
# a valid credential; a healthy host answers in well under a second.
_WINDOWS_ACL_PROBE_TIMEOUT_SECONDS = 30.0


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
class SecretLoader:
    """Load one bounded credential from the validated project ``.secrets`` directory."""

    paths: ProjectPaths
    max_bytes: int = 8192

    def __post_init__(self) -> None:
        if type(self.max_bytes) is not int or self.max_bytes < 1:
            raise ValueError("max_bytes must be positive.")

    def load(self, configured_path: str | Path) -> LoadedSecret:
        """Read a configured secret without exposing its location or contents in errors."""

        stage = "path"
        started = time.monotonic()
        try:
            path = self._validate_path(configured_path)
            stage = "permissions"
            self._validate_permissions(path)
            stage = "read"
            value = self._read_one_line(path)
        except (
            OSError,
            UnicodeError,
            ProjectPathError,
            ValueError,
            subprocess.SubprocessError,
        ) as error:
            # Only the stage, the exception class and the elapsed time are logged (never the
            # path, the text or the value), so a refusal caused by a stalled Windows ACL probe
            # (``TimeoutExpired`` after the full probe timeout) differs from a real policy one.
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
        project only proves containment and restricted permissions here.
        """

        try:
            path = self._validate_path(configured_path)
            self._validate_permissions(path)
            if path.stat().st_size < 1 or path.stat().st_size > self.max_bytes:
                raise ValueError("Secret file size is outside its bound.")
        except (OSError, ProjectPathError, ValueError, subprocess.SubprocessError):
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
    def _validate_permissions(path: Path) -> None:
        """Reject secret files accessible to broad POSIX or Windows principals."""

        if os.name == "nt":
            sddl, current_sid, current_token = SecretLoader._read_windows_security(path)
            if not SecretLoader._windows_sddl_is_restricted(sddl, current_sid, current_token):
                raise ValueError("Secret permissions are too broad.")
            return
        if os.name == "posix":
            mode = stat.S_IMODE(path.stat().st_mode)
            if mode & (stat.S_IRWXG | stat.S_IRWXO):
                raise ValueError("Secret permissions are too broad.")

    @staticmethod
    def _read_windows_security(path: Path) -> tuple[str, str, str]:
        """Return the file SDDL, the current SID and that SID in the SDDL spelling.

        The third line comes from the same Win32 conversion that renders the file SDDL,
        so an account that Windows abbreviates (for example the built-in Administrator
        as ``LA``) is recognised without trusting any alias that was not derived here.
        """
        script = (
            f"& {{ $ErrorActionPreference='Stop'; {POWERSHELL_READ_PATH}; "
            "$identity=[Security.Principal.WindowsIdentity]::GetCurrent(); "
            "(Get-Acl -LiteralPath $p).Sddl; $identity.User.Value; "
            "([Security.AccessControl.RawSecurityDescriptor]::new("
            "'O:'+$identity.User.Value+'D:')).GetSddlForm('Owner').Substring(2) }"
        )
        executable = trusted_powershell()
        completed = subprocess.run(
            [str(executable), "-NoProfile", "-NonInteractive", "-Command", script],
            check=False,
            capture_output=True,
            # Explicit codec on both pipe ends; never the ANSI code page.
            encoding=POWERSHELL_PIPE_ENCODING,
            errors=POWERSHELL_PIPE_ERRORS,
            timeout=_WINDOWS_ACL_PROBE_TIMEOUT_SECONDS,
            input=encode_powershell_path(path),
            env=trusted_powershell_environment(),
            cwd=trusted_powershell_working_directory(),
        )
        lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
        if (
            completed.returncode == 0
            and len(lines) == 3
            and "D:" in lines[0]
            and SecretLoader._current_identity_tokens(lines[1], lines[2]) is not None
        ):
            return lines[0], lines[1], lines[2]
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
        if "D:NO_ACCESS_CONTROL" in sddl or "D:" not in sddl:
            return False
        owner_match = _SDDL_OWNER_PATTERN.search(sddl)
        if owner_match is None:
            return False
        owner = owner_match.group("owner")
        owner_allowlist = {
            *current,
            "SY",
            "BA",
            "S-1-5-18",
            "S-1-5-32-544",
        }
        if owner not in owner_allowlist:
            return False
        trustee_allowlist = owner_allowlist | {
            "CO",
            "OW",
            "S-1-3-0",
            "S-1-3-4",
        }
        for match in _SDDL_ACE_PATTERN.finditer(sddl):
            ace_type = match.group("type")
            trustee = match.group("trustee")
            if ace_type in _WINDOWS_ALLOW_ACE_TYPES and trustee not in trustee_allowlist:
                return False
        return True

    def _read_one_line(self, path: Path) -> str:
        with path.open("rb") as handle:
            raw = handle.read(self.max_bytes + 1)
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
