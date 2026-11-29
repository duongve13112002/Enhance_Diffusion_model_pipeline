"""The rewritten prompt text of a generation stage, kept by the UI beside the user's label.

Decision 567 (R-267): the service holds the text in memory only and may drop it; the UI copies it
once, while it is still there, to ``prompt-texts/<run>/<case>.json`` under its own root, with the
same run id and case id the user's label uses, so the two pair one to one. The file is
create-only (never overwritten), lies outside the driver's run directory (no evidence digest reads
it) and is not part of the R-261 export. A text the service no longer holds is never replaced by
an invented one: there is simply no file.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from image_correction.generation_http_client import (
    DETAILS_RESPONSE_LIMIT,
    RemoteRequirement,
    parse_requirement_items,
)
from image_correction.test_ui.documents import encode_document, read_document
from image_correction.test_ui.ids import (
    IdRefusedError,
    check_case_id,
    check_run_id,
    contained_child,
)

PROMPT_TEXT_SCHEMA: Final = "r3-test-ui-prompt-text/2"
_LEGACY_SCHEMA: Final = "r3-test-ui-prompt-text/1"
_SIDECAR_LIMIT: Final = "sidecar_limit"
_DIRECTORY: Final = "prompt-texts"
# Safety-bound: a stored text file is read and written only up to this size.
_MAX_FILE_BYTES: Final = 2_097_152


class PromptTextStore:
    def __init__(self, ui_root: Path) -> None:
        self._root = ui_root

    def _path(self, run_id: str, case_id: str) -> Path:
        run_id, case_id = check_run_id(run_id), check_case_id(case_id)
        return contained_child(self._root / _DIRECTORY, run_id, f"{case_id}.json")

    def write(
        self,
        run_id: str,
        case_id: str,
        *,
        job_id: str,
        generator_prompt: str,
        enhanced_prompt: str | None,
        requirements: tuple[RemoteRequirement, ...] | None = None,
        requirements_omitted: str | None = None,
    ) -> bool:
        """Store the text once; False when a file already exists or the text is too large."""

        document = {
            "schema": PROMPT_TEXT_SCHEMA,
            "run_id": run_id,
            "case_id": case_id,
            "job_id": job_id,
            "generator_prompt": generator_prompt,
            "enhanced_prompt": enhanced_prompt,
            "requirements": None
            if requirements is None
            else [row.document() for row in requirements],
            "requirements_omitted": requirements_omitted,
            "captured_at": datetime.now(UTC).isoformat(),
        }
        # ASCII-escaped JSON round-trips every str, including a lone surrogate the service text
        # may hold, which UTF-8 text cannot encode (the file would be lost or the write fail).
        data = encode_document(document)
        if requirements is not None and len(data) > _MAX_FILE_BYTES:
            document["requirements"] = None
            document["requirements_omitted"] = _SIDECAR_LIMIT
            data = encode_document(document)
        if len(data) > _MAX_FILE_BYTES:
            return False
        (self._root / _DIRECTORY).mkdir(parents=True, exist_ok=True)
        path = self._path(run_id, case_id)
        path.parent.mkdir(exist_ok=True)
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return False
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
        return True

    def read(
        self, run_id: str, case_id: str, *, expected_job_id: str | None = None
    ) -> dict[str, Any] | None:
        """The stored text of a case, or None; a malformed or foreign file counts as none."""

        try:
            path = self._path(run_id, case_id)
        except IdRefusedError:
            return None
        document = read_document(path, max_bytes=_MAX_FILE_BYTES)
        if not (
            isinstance(document, dict)
            and document.get("schema") in (PROMPT_TEXT_SCHEMA, _LEGACY_SCHEMA)
            and document.get("run_id") == run_id
            and document.get("case_id") == case_id
            and isinstance(document.get("job_id"), str)
            and (expected_job_id is None or document["job_id"] == expected_job_id)
            and isinstance(document.get("generator_prompt"), str)
            and isinstance(document.get("enhanced_prompt"), str | None)
        ):
            return None
        result: dict[str, Any] = {
            "generator_prompt": document["generator_prompt"],
            "enhanced_prompt": document["enhanced_prompt"],
        }
        if document["schema"] == _LEGACY_SCHEMA:
            return result
        items = document.get("requirements")
        omitted = document.get("requirements_omitted")
        if items is not None:
            if omitted is not None:
                return None
            try:
                result["requirements"] = [row.document() for row in parse_requirement_items(items)]
            except ValueError:
                return None
        elif omitted in (DETAILS_RESPONSE_LIMIT, _SIDECAR_LIMIT):
            result["requirements_omitted"] = omitted
        elif omitted is not None:
            return None
        return result
