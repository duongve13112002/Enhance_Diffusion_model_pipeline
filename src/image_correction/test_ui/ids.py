"""Id grammars and path containment of the R3 test UI (R-267).

Every id that reaches a path is matched against a fixed ASCII grammar first, and a child path is
then resolved and required to stay below its root with no link on the way. A request can name
only ids; it never names a path.
"""

from __future__ import annotations

from pathlib import Path

from image_correction.test_ui.settings import CASE_ID, PROFILE_ID, RUN_ID


class IdRefusedError(ValueError):
    """An id or path outside its grammar or root (fixed ``code``, never the offending text)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def check_run_id(value: object) -> str:
    if not isinstance(value, str) or not value.isascii() or RUN_ID.fullmatch(value) is None:
        raise IdRefusedError("run_id_invalid")
    return value


def check_case_id(value: object) -> str:
    if not isinstance(value, str) or not value.isascii() or CASE_ID.fullmatch(value) is None:
        raise IdRefusedError("case_id_invalid")
    return value


def check_profile_id(value: object) -> str:
    if not isinstance(value, str) or not value.isascii() or PROFILE_ID.fullmatch(value) is None:
        raise IdRefusedError("profile_id_invalid")
    return value


def contained_child(root: Path, *names: str) -> Path:
    """``root / names`` after proving it stays inside ``root`` with no symlink or junction.

    Each name must be a single plain component. The root itself must exist; the child may not."""

    base = root.resolve(strict=True)
    current = base
    for name in names:
        if (
            not name
            or name in {".", ".."}
            or "/" in name
            or "\\" in name
            or "\x00" in name
            or ":" in name
        ):
            raise IdRefusedError("path_refused")
        current = current / name
        if current.is_symlink():
            raise IdRefusedError("path_refused")
        if current.exists():
            resolved = current.resolve(strict=True)
            if resolved != current or not resolved.is_relative_to(base):
                raise IdRefusedError("path_refused")
    return current
