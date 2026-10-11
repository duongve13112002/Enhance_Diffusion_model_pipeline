"""Curator PIN: the human-only factor that guards terminal review decisions.

An agent can run any command a user can, so a terminal check alone cannot tell a person from a
process. A decision therefore also needs a PIN that only the user knows. ``set-pin`` (run by the
user in their own terminal) stores a salted ``hashlib.scrypt`` hash as one line in a project-local
``.secrets/`` file, checked by the project ``SecretLoader`` for containment and owner-only
permissions. The PIN is read only with ``getpass`` from a real console, compared in constant time,
and never reaches argv, the environment, logs or reports.

Failed attempts are counted in the filesystem before the PIN is compared, one empty
``<pin file>.attempt-<k>`` file per attempt created with ``O_EXCL``, so parallel or repeated
processes share one budget and a crash counts as a failure. A correct PIN clears the budget. To
recover from a lockout the user deletes the attempt files, or the PIN file and runs ``set-pin``.

Residual risk (not closed here): a process running as the same operating-system user can create
a PIN file before the user does, or delete the attempt files. Project rule: agents never run
``set-pin`` and never open ``.secrets/``.
"""

from __future__ import annotations

import getpass
import hashlib
import hmac
import os
import re
import secrets as token_source
import subprocess
import sys
import unicodedata
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pydantic import TypeAdapter, ValidationError

from image_correction.contracts import RegistryId
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.secrets import (
    _WINDOWS_ACL_PROBE_TIMEOUT_SECONDS,
    SecretLoader,
    SecretLoadError,
)
from image_correction.windows_acl_adapter import (
    POWERSHELL_PIPE_ENCODING,
    POWERSHELL_PIPE_ERRORS,
    POWERSHELL_READ_PATH,
    encode_powershell_path,
    trusted_powershell,
    trusted_powershell_environment,
    trusted_powershell_working_directory,
)

# Artifact-bound: the stored line format; a different format is refused, never converted.
PIN_FORMAT = "curator-pin-scrypt-v1"
# Safety-bound: scrypt cost for new PINs (N=2**17, r=8, p=1 is the OWASP password-storage
# minimum for scrypt; about 128 MiB and a few tenths of a second on one core).
SCRYPT_N = 2**17
SCRYPT_R = 8
SCRYPT_P = 1
# Protocol-bound: derived key and salt sizes.
SCRYPT_DKLEN = 32
SCRYPT_SALT_BYTES = 16
# Parser bounds for a stored line: a file below the floor is refused as too weak, and one above
# the ceiling cannot make verification allocate unbounded memory.
SCRYPT_MIN_N = 2**14
SCRYPT_MAX_N = 2**18
SCRYPT_MAX_R = 16
SCRYPT_MAX_P = 4
# hashlib.scrypt refuses to run above ``maxmem``; twice the 128*N*r working set is ample.
_SCRYPT_MEMORY_FACTOR = 128 * 2
# Parser bounds for the PIN text. The minimum length is a profile setting.
PIN_MAX_CHARS = 128
PIN_FILE_PATTERN = re.compile(r"\.secrets/[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_SLOT_SUFFIX = ".attempt-"
_HEX = re.compile(r"[0-9a-f]+")


_REGISTRY_ID = TypeAdapter(RegistryId)


class CuratorPinError(ValueError):
    """The PIN is missing, wrong, locked out or cannot be stored safely."""


def _check_curator_id(curator_id: str) -> None:
    try:
        _REGISTRY_ID.validate_python(curator_id, strict=True)
    except ValidationError:
        raise CuratorPinError("the curator id is not a valid registry id") from None


class CuratorConsole(Protocol):
    """Where a person types. The system console reads the real terminal only."""

    def is_interactive(self) -> bool: ...

    def read_secret(self, prompt: str) -> str: ...


class SystemConsole:
    """The process console: both standard streams must be terminals, and input is not echoed."""

    def is_interactive(self) -> bool:
        return sys.stdin.isatty() and sys.stdout.isatty()

    def read_secret(self, prompt: str) -> str:
        # getpass falls back to echoing stdin with a warning when it has no terminal; that
        # fallback would read a pipe, so the warning is an error here.
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                return getpass.getpass(prompt)
            except (getpass.GetPassWarning, EOFError, OSError, KeyboardInterrupt) as error:
                raise CuratorPinError("no secure terminal prompt is available") from error


@dataclass(frozen=True, slots=True)
class ScryptCost:
    n: int = SCRYPT_N
    r: int = SCRYPT_R
    p: int = SCRYPT_P

    def validate(self) -> None:
        n_ok = SCRYPT_MIN_N <= self.n <= SCRYPT_MAX_N and self.n & (self.n - 1) == 0
        if not (n_ok and 1 <= self.r <= SCRYPT_MAX_R and 1 <= self.p <= SCRYPT_MAX_P):
            raise CuratorPinError("the stored PIN uses scrypt parameters outside the allowed range")


def normalize_pin(pin: str, *, min_length: int) -> bytes:
    """Fold compatibility forms (NFKC) so the same keys always give the same bytes."""

    folded = unicodedata.normalize("NFKC", pin)
    if not folded.isprintable() or not min_length <= len(folded) <= PIN_MAX_CHARS:
        raise CuratorPinError(
            f"the PIN must be {min_length} to {PIN_MAX_CHARS} printable characters"
        )
    return folded.encode("utf-8")


def _derive(pin: bytes, salt: bytes, cost: ScryptCost) -> bytes:
    return hashlib.scrypt(
        pin,
        salt=salt,
        n=cost.n,
        r=cost.r,
        p=cost.p,
        dklen=SCRYPT_DKLEN,
        maxmem=_SCRYPT_MEMORY_FACTOR * cost.n * cost.r,
    )


def encode_pin_line(
    curator_id: str, pin: bytes, *, cost: ScryptCost | None = None, salt: bytes | None = None
) -> str:
    _check_curator_id(curator_id)
    chosen = cost or ScryptCost()
    chosen.validate()
    salt = token_source.token_bytes(SCRYPT_SALT_BYTES) if salt is None else salt
    digest = _derive(pin, salt, chosen)
    return "$".join(
        (
            PIN_FORMAT,
            curator_id,
            str(chosen.n),
            str(chosen.r),
            str(chosen.p),
            salt.hex(),
            digest.hex(),
        )
    )


@dataclass(frozen=True, slots=True)
class StoredPin:
    curator_id: str
    cost: ScryptCost
    salt: bytes
    digest: bytes

    def matches(self, pin: bytes) -> bool:
        return hmac.compare_digest(_derive(pin, self.salt, self.cost), self.digest)


def parse_pin_line(line: str) -> StoredPin:
    """Strict parse of the stored line; anything unexpected fails closed."""

    parts = line.split("$")
    if len(parts) != 7 or parts[0] != PIN_FORMAT:
        raise CuratorPinError("the PIN file is not in the expected format")
    _, curator_id, n_text, r_text, p_text, salt_hex, digest_hex = parts
    numbers = (n_text, r_text, p_text)
    if not all(text.isascii() and text.isdecimal() and len(text) <= 9 for text in numbers):
        raise CuratorPinError("the PIN file is not in the expected format")
    cost = ScryptCost(int(n_text), int(r_text), int(p_text))
    cost.validate()
    if (
        _HEX.fullmatch(salt_hex) is None
        or len(salt_hex) != 2 * SCRYPT_SALT_BYTES
        or _HEX.fullmatch(digest_hex) is None
        or len(digest_hex) != 2 * SCRYPT_DKLEN
    ):
        raise CuratorPinError("the PIN file is not in the expected format")
    _check_curator_id(curator_id)
    return StoredPin(curator_id, cost, bytes.fromhex(salt_hex), bytes.fromhex(digest_hex))


def _restrict_windows_permissions(path: Path) -> None:
    """Replace the DACL with current-user access, as the credential provisioner does.

    A file created in a directory with inherited broad grants would otherwise be refused by
    ``SecretLoader``. Only the protected DACL is written; the owner stays as assigned.
    """

    script = (
        f"& {{ $ErrorActionPreference='Stop'; {POWERSHELL_READ_PATH}; "
        "$sid=[Security.Principal.WindowsIdentity]::GetCurrent().User; "
        "$acl=[Security.AccessControl.FileSecurity]::new(); "
        "$acl.SetAccessRuleProtection($true,$false); "
        "$rule=[Security.AccessControl.FileSystemAccessRule]::new("
        "$sid,[Security.AccessControl.FileSystemRights]::FullControl,"
        "[Security.AccessControl.AccessControlType]::Allow); "
        "$acl.AddAccessRule($rule); [System.IO.File]::SetAccessControl($p,$acl) }"
    )
    subprocess.run(
        [str(trusted_powershell()), "-NoProfile", "-NonInteractive", "-Command", script],
        check=True,
        capture_output=True,
        encoding=POWERSHELL_PIPE_ENCODING,
        errors=POWERSHELL_PIPE_ERRORS,
        timeout=_WINDOWS_ACL_PROBE_TIMEOUT_SECONDS,
        input=encode_powershell_path(path),
        env=trusted_powershell_environment(),
        cwd=trusted_powershell_working_directory(),
    )


def _restrict_permissions(path: Path) -> None:
    if os.name == "nt":
        _restrict_windows_permissions(path)
    else:
        path.chmod(0o600)  # Safety-bound: current user read/write only.


class PinVault:
    """One curator PIN file plus its attempt budget, both direct children of ``.secrets/``."""

    def __init__(
        self,
        paths: ProjectPaths,
        pin_file: str,
        *,
        max_attempts: int,
        min_length: int,
        cost: ScryptCost | None = None,
    ) -> None:
        if PIN_FILE_PATTERN.fullmatch(pin_file) is None:
            raise CuratorPinError("the PIN file must be a direct child of .secrets/")
        if max_attempts < 1:
            raise CuratorPinError("the PIN attempt limit must be at least one")
        self._paths = paths
        self._relative = pin_file
        self._max_attempts = max_attempts
        self._min_length = min_length
        self._cost = cost
        try:
            self._target = paths.resolve(pin_file, approved_directories={".secrets"})
        except ProjectPathError as error:
            raise CuratorPinError("the PIN file location is not allowed") from error
        self._loader = SecretLoader(paths)

    # -- reading ---------------------------------------------------------------------------

    def exists(self) -> bool:
        return self._target.is_file()

    def _stored(self) -> StoredPin:
        if not self.exists():
            raise CuratorPinError("no curator PIN is set; run set-pin in your own terminal first")
        try:
            line = self._loader.load(self._relative).value
        except SecretLoadError:
            raise CuratorPinError(
                "the PIN file is unreadable or its permissions are too broad"
            ) from None
        return parse_pin_line(line)

    # -- attempt budget --------------------------------------------------------------------

    def _slot(self, index: int) -> Path:
        return self._target.with_name(f"{self._target.name}{_SLOT_SUFFIX}{index}")

    def _reserve_attempt(self) -> None:
        for index in range(self._max_attempts):
            try:
                os.close(os.open(self._slot(index), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            except FileExistsError:
                continue
            except OSError as error:
                raise CuratorPinError("the PIN attempt budget could not be recorded") from error
            return
        raise CuratorPinError(
            "too many wrong PIN attempts; the PIN is locked. Delete the "
            f"{self._target.name}{_SLOT_SUFFIX}* files in .secrets/ yourself to unlock it"
        )

    def _clear_attempts(self) -> None:
        for candidate in self._target.parent.glob(f"{self._target.name}{_SLOT_SUFFIX}*"):
            if candidate.is_file() and not candidate.is_symlink():
                candidate.unlink(missing_ok=True)

    # -- verification ----------------------------------------------------------------------

    def verify(self, console: CuratorConsole, *, curator_id: str, action: str) -> None:
        """Prompt up to the attempt budget; return only after a correct PIN."""

        stored = self._stored()
        if stored.curator_id != curator_id:
            raise CuratorPinError("the PIN file belongs to a different curator id")
        failed = 0
        while True:
            self._reserve_attempt()
            entered = console.read_secret(f"Curator PIN to {action}: ")
            try:
                accepted = stored.matches(normalize_pin(entered, min_length=self._min_length))
            except CuratorPinError:
                accepted = False
            if accepted:
                self._clear_attempts()
                return
            failed += 1
            if failed >= self._max_attempts:
                raise CuratorPinError("the PIN is wrong; no attempts are left")

    # -- creation --------------------------------------------------------------------------

    def set_pin(self, console: CuratorConsole, *, curator_id: str) -> None:
        """Create the PIN; replacing an existing one needs the current PIN first."""

        if not self._target.parent.is_dir():
            raise CuratorPinError("the project .secrets/ directory does not exist")
        replacing = self.exists()
        if replacing:
            self.verify(console, curator_id=curator_id, action="change it")
        first = console.read_secret("New curator PIN: ")
        pin = normalize_pin(first, min_length=self._min_length)
        if not hmac.compare_digest(
            pin, normalize_pin(console.read_secret("Repeat: "), min_length=1)
        ):
            raise CuratorPinError("the two PIN entries differ")
        line = encode_pin_line(curator_id, pin, cost=self._cost)
        self._write(line, replace=replacing)
        self._clear_attempts()

    def _write(self, line: str, *, replace: bool) -> None:
        staged = self._target.with_name(f"{self._target.name}.new")
        staged.unlink(missing_ok=True)
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
        destination = staged if replace else self._target
        try:
            descriptor = os.open(destination, flags, 0o600)
        except FileExistsError:
            raise CuratorPinError(
                "a PIN file already exists; enter the current PIN to change it"
            ) from None
        except OSError as error:
            raise CuratorPinError("the PIN file could not be created") from error
        with os.fdopen(descriptor, "w", encoding="ascii", newline="\n") as handle:
            handle.write(line + "\n")
        try:
            _restrict_permissions(destination)
            self._loader.validate_file(f".secrets/{destination.name}")
        except (SecretLoadError, OSError, subprocess.SubprocessError):
            destination.unlink(missing_ok=True)
            raise CuratorPinError(
                "the .secrets/ directory permissions are too broad for a PIN file"
            ) from None
        if replace:
            os.replace(staged, self._target)
