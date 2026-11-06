"""The rewritten prompt text of a generation stage, kept by the UI beside the user's label.

Decision 567 (R-267): the service holds the text in memory only and may drop it; the UI copies it
once, while it is still there, to ``prompt-texts/<run>/<case>.json`` under its own root, with the
same run id and case id the user's label uses, so the two pair one to one. The file is
create-only (never overwritten), lies outside the driver's run directory (no evidence digest reads
it) and is not part of the R-261 export. A text the service no longer holds is never replaced by
an invented one: there is simply no file.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from image_correction.test_ui.documents import encode_document
from image_correction.test_ui.ids import check_case_id, check_run_id, contained_child

PROMPT_TEXT_SCHEMA: Final = "r3-test-ui-prompt-text/1"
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
    ) -> bool:
        """Store the text once; False when a file already exists or the text is too large."""

        document = {
            "schema": PROMPT_TEXT_SCHEMA,
            "run_id": run_id,
            "case_id": case_id,
            "job_id": job_id,
            "generator_prompt": generator_prompt,
            "enhanced_prompt": enhanced_prompt,
            "captured_at": datetime.now(UTC).isoformat(),
        }
        # ASCII-escaped JSON round-trips every str, including a lone surrogate the service text
        # may hold, which UTF-8 text cannot encode (the file would be lost or the write fail).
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

    def read(self, run_id: str, case_id: str) -> dict[str, Any] | None:
        """The stored text of a case, or None; a malformed or foreign file counts as none."""

        try:
            path = self._path(run_id, case_id)
            with path.open("rb") as handle:
                raw = handle.read(_MAX_FILE_BYTES + 1)
            document = json.loads(raw) if len(raw) <= _MAX_FILE_BYTES else None
        except (OSError, ValueError):
            return None
        if not (
            isinstance(document, dict)
            and document.get("schema") == PROMPT_TEXT_SCHEMA
            and document.get("run_id") == run_id
            and document.get("case_id") == case_id
            and isinstance(document.get("generator_prompt"), str)
            and isinstance(document.get("enhanced_prompt"), str | None)
        ):
            return None
        return {
            "generator_prompt": document["generator_prompt"],
            "enhanced_prompt": document["enhanced_prompt"],
        }
