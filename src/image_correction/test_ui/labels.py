"""The user's own verdicts for test-UI runs (R-267, 4A) and their export to R-261.

Labels live under the UI's own root, one create-only file per label
(``labels/<run>/<case>/user-label.<n>.json``): a later label never overwrites an earlier one, and
the newest wins when read. A v2 label binds the report case and the UI's ordered image evidence.
An export verifies the evidence again. V1 labels remain readable as legacy.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from image_correction.judging_report import (
    LEGACY_USER_VERDICTS_SCHEMA,
    UI_USER_VERDICTS_SCHEMA,
    ReportError,
    run_evidence,
    ui_case_digest,
    ui_report_digest,
)
from image_correction.test_ui.documents import encode_document, has_lone_surrogate
from image_correction.test_ui.ids import (
    IdRefusedError,
    check_case_id,
    check_run_id,
    contained_child,
)

LEGACY_LABEL_SCHEMA: Final = "r3-test-ui-label/1"
LABEL_SCHEMA: Final = "r3-test-ui-label/2"
_LABEL_FILE: Final = re.compile(r"^user-label\.([0-9]{1,6})\.json$")
# Protocol-bound vocabularies of the R-261 user-verdict document.
_VERDICTS: Final = frozenset({"pass", "fail"})
_CRITERIA: Final = ("T4", "T5", "T7")
_CRITERION_VALUES: Final = frozenset({"pass", "fail", "na"})
# Safety-bound: a label file is read only up to this size.
_MAX_LABEL_BYTES: Final = 65_536


class LabelRefusedError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class LabelStore:
    def __init__(self, labels_root: Path, runs_root: Path, *, max_note_characters: int) -> None:
        if max_note_characters < 0:
            raise ValueError("max_note_characters must not be negative")
        self._labels = labels_root
        self._runs = runs_root
        self._max_note = max_note_characters

    def display_digest(self, run_id: str, case_id: str) -> str:
        run_dir = contained_child(self._runs, check_run_id(run_id))
        case_id = check_case_id(case_id)
        if not run_dir.is_dir() or not contained_child(run_dir, case_id, "terminal.json").is_file():
            raise LabelRefusedError("label_case_unknown")
        try:
            evidence = run_evidence(run_dir)
            if case_id not in evidence.readable_terminals:
                raise LabelRefusedError("label_case_unknown")
            return ui_case_digest(run_dir, evidence, case_id)
        except ReportError:
            raise LabelRefusedError("label_report_unreadable") from None

    def add(
        self,
        run_id: str,
        case_id: str,
        *,
        verdict: object,
        criteria: object,
        note: object,
        expected_display_digest: str | None = None,
    ) -> int:
        """Store one new label and return its ordinal; an existing label is never touched."""

        run_id, case_id = check_run_id(run_id), check_case_id(case_id)
        if verdict not in _VERDICTS:
            raise LabelRefusedError("label_verdict_invalid")
        cleaned: dict[str, str] = {}
        if not isinstance(criteria, Mapping) or set(criteria) - set(_CRITERIA):
            raise LabelRefusedError("label_criteria_invalid")
        for key, value in criteria.items():
            if value not in _CRITERION_VALUES:
                raise LabelRefusedError("label_criteria_invalid")
            cleaned[key] = value
        if (
            not isinstance(note, str)
            or len(note) > self._max_note
            or "\x00" in note
            or any(ord(ch) < 32 and ch not in "\n\t" for ch in note)
            or has_lone_surrogate(note)
        ):
            raise LabelRefusedError("label_note_invalid")
        display_digest = self.display_digest(run_id, case_id)
        if expected_display_digest is not None and expected_display_digest != display_digest:
            raise LabelRefusedError("label_evidence_changed")
        self._labels.mkdir(parents=True, exist_ok=True)
        case_dir = contained_child(self._labels, run_id, case_id)
        case_dir.mkdir(parents=True, exist_ok=True)
        document = {
            "schema": LABEL_SCHEMA,
            "run_id": run_id,
            "case_id": case_id,
            "verdict": verdict,
            "criteria": cleaned,
            "note": note,
            "display_digest": display_digest,
            "created_at": datetime.now(UTC).isoformat(),
        }
        data = encode_document(document)
        for _ in range(64):
            ordinal = max(self._ordinals(case_dir), default=0) + 1
            try:
                descriptor = os.open(
                    case_dir / f"user-label.{ordinal}.json",
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                    0o600,
                )
            except FileExistsError:
                continue  # a concurrent label took this ordinal: take the next one
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
            return ordinal
        raise LabelRefusedError("label_store_busy")

    @staticmethod
    def _ordinals(case_dir: Path) -> list[int]:
        try:
            names = [item.name for item in case_dir.iterdir()]
        except OSError:
            return []
        return sorted(int(m.group(1)) for n in names if (m := _LABEL_FILE.fullmatch(n)))

    def latest(self, run_id: str, case_id: str) -> dict[str, Any] | None:
        """The newest well-formed label of a case, or ``None``; nothing else is returned."""

        run_id, case_id = check_run_id(run_id), check_case_id(case_id)
        case_dir = contained_child(self._labels, run_id, case_id)
        for ordinal in reversed(self._ordinals(case_dir)):
            path = case_dir / f"user-label.{ordinal}.json"
            try:
                with path.open("rb") as handle:
                    raw = handle.read(_MAX_LABEL_BYTES + 1)
                document = json.loads(raw) if len(raw) <= _MAX_LABEL_BYTES else None
            except (OSError, ValueError):
                continue
            if (
                isinstance(document, dict)
                and document.get("schema") in (LABEL_SCHEMA, LEGACY_LABEL_SCHEMA)
                and document.get("run_id") == run_id
                and document.get("case_id") == case_id
            ):
                document["ordinal"] = ordinal
                document["legacy"] = document["schema"] == LEGACY_LABEL_SCHEMA
                return document
        return None

    def case_ids(self, run_id: str) -> list[str]:
        run_dir = contained_child(self._labels, check_run_id(run_id))
        try:
            return sorted(
                item.name
                for item in run_dir.iterdir()
                if item.is_dir() and not item.is_symlink() and item.name.isascii()
            )
        except OSError:
            return []

    def export(self, run_id: str, destination_dir: Path) -> Path:
        """Write the next create-only verdict file for the run."""

        run_id = check_run_id(run_id)
        run_dir = contained_child(self._runs, run_id)
        if not run_dir.is_dir():
            raise LabelRefusedError("label_case_unknown")
        try:
            evidence = run_evidence(run_dir)
        except ReportError:
            raise LabelRefusedError("label_report_unreadable") from None
        verdicts: list[dict[str, Any]] = []
        displays: dict[str, str] = {}
        legacy: list[dict[str, Any]] = []
        for case_id in self.case_ids(run_id):
            try:
                check_case_id(case_id)
            except IdRefusedError:
                continue
            label = self.latest(run_id, case_id)
            if label is None:
                continue
            if case_id not in evidence.terminal_hashes:
                raise LabelRefusedError("label_evidence_changed")
            row = {
                "case_id": case_id,
                "verdict": label["verdict"],
                "criteria": label["criteria"],
                "note": label["note"],
            }
            if label["legacy"]:
                if label.get("terminal_sha256") != evidence.terminal_hashes[case_id]:
                    raise LabelRefusedError("label_evidence_changed")
                legacy.append(row)
                continue
            if case_id not in evidence.readable_terminals:
                raise LabelRefusedError("label_evidence_changed")
            try:
                current = ui_case_digest(run_dir, evidence, case_id)
            except ReportError:
                raise LabelRefusedError("label_evidence_changed") from None
            if label.get("display_digest") != current:
                raise LabelRefusedError("label_evidence_changed")
            displays[case_id] = current
            verdicts.append(row)
        if not verdicts and not legacy:
            raise LabelRefusedError("label_none_to_export")
        document = {
            "schema": UI_USER_VERDICTS_SCHEMA if verdicts else LEGACY_USER_VERDICTS_SCHEMA,
            "run_id": run_id,
            "report_digest": ui_report_digest(evidence, displays)
            if verdicts
            else evidence.legacy_digest,
            "verdicts": verdicts or legacy,
        }
        data = encode_document(document)
        destination_dir.mkdir(parents=True, exist_ok=True)
        base = contained_child(destination_dir, f"{run_id}.user-verdicts")
        for ordinal in range(1, 10_000):
            target = base.with_name(f"{base.name}.{ordinal}.json")
            try:
                descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                continue
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
            return target
        raise LabelRefusedError("label_store_busy")
