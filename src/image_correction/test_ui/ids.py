"""Id grammars and path containment of the R3 test UI (R-267).

Every id that reaches a path is matched against a fixed ASCII grammar first, and a child path is
then resolved and required to stay below its root with no link on the way. A request can name
only ids; it never names a path. Names the platform reserves (Windows device names such as
``nul``, with or without an extension; a trailing dot or space), a path longer than the safety
bound, and any operating-system error while probing a child are refused with the same fixed
``path_refused`` / ``*_id_invalid`` code, never a 500.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from image_correction.test_ui.settings import CASE_ID, PROFILE_ID, RUN_ID

# Safety-bound: the Windows MAX_PATH of 260 less the terminating NUL and a margin for the
# temporary suffix of an atomic write; applied on every platform so a result never depends on it.
MAX_PATH_CHARACTERS: Final = 240
# Safety-bound: device names every Windows file API reserves (also with an extension).
_RESERVED_STEMS: Final = frozenset(
    {"con", "prn", "aux", "nul", "conin$", "conout$"}
    | {f"com{digit}" for digit in range(1, 10)}
    | {f"lpt{digit}" for digit in range(1, 10)}
)


class IdRefusedError(ValueError):
    """An id or path outside its grammar or root (fixed ``code``, never the offending text)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def is_reserved_name(name: str) -> bool:
    """Whether a single path component is a platform-reserved device name or ends in dot/space."""

    if name != name.rstrip(" ."):
        return True
    return name.split(".", 1)[0].rstrip(" ").lower() in _RESERVED_STEMS


def check_run_id(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value.isascii()
        or RUN_ID.fullmatch(value) is None
        or is_reserved_name(value)
    ):
        raise IdRefusedError("run_id_invalid")
    return value


def check_case_id(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value.isascii()
        or CASE_ID.fullmatch(value) is None
        or is_reserved_name(value)
    ):
        raise IdRefusedError("case_id_invalid")
    return value


def check_profile_id(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value.isascii()
        or PROFILE_ID.fullmatch(value) is None
        or is_reserved_name(value)
    ):
        raise IdRefusedError("profile_id_invalid")
    return value


def contained_child(root: Path, *names: str) -> Path:
    """``root / names`` after proving it stays inside ``root`` with no symlink or junction.

    Each name must be a single plain component. The root itself must exist; the child may not."""

    try:
        base = root.resolve(strict=True)
    except OSError:
        raise IdRefusedError("path_refused") from None
    current = base
    for name in names:
        if (
            not name
            or name in {".", ".."}
            or "/" in name
            or "\\" in name
            or "\x00" in name
            or ":" in name
            or is_reserved_name(name)
        ):
            raise IdRefusedError("path_refused")
        current = current / name
        if len(str(current)) > MAX_PATH_CHARACTERS:
            raise IdRefusedError("path_refused")
        try:
            if current.is_symlink():
                raise IdRefusedError("path_refused")
            if current.exists():
                resolved = current.resolve(strict=True)
                if resolved != current or not resolved.is_relative_to(base):
                    raise IdRefusedError("path_refused")
        except OSError:
            # A name the platform cannot even probe (a reserved device name that slipped past the
            # grammar, an invalid component): refused, never an internal error.
            raise IdRefusedError("path_refused") from None
    return current
