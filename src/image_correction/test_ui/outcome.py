"""What a test-UI run ended with, read from the stage results and never from the lifecycle word.

``state`` of a flow says whether the run machinery finished (``completed``) or broke (``failed``,
``cancelled``, ``interrupted``); it says nothing about the image. The outcome of a stage comes
from the stage's own result: the deliverable label the service returned (the shared vocabulary of
``deliverable_label.py``) and the ``passed`` flag the backend derived from the stored terminal row.
A stage that did not pass never reads as a success word, and an unknown or contradictory record
reads ``unknown`` instead of being guessed (R-267).

The rule lives here once; the page prints the tokens it is given and holds no copy of it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, Final

from image_correction.deliverable_label import DELIVERABLE_LABELS, LABEL_PASSED

OUTCOME_UNKNOWN: Final = "unknown"
OUTCOME_NOT_PASSED: Final = "not_passed"
OUTCOME_NOT_RUN: Final = "not_run"
OUTCOME_RUNNING: Final = "running"
# Lifecycle words of a stage or a flow that already name the end (nothing was delivered or judged).
_LIFECYCLE_ENDS: Final = frozenset({"failed", "cancelled", "interrupted"})
# Protocol-bound token shape of a label, a reason code or a stage status in a terminal row.
_TOKEN: Final = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
# Safety-bound: how many reason codes one stage entry keeps.
MAX_REASON_CODES: Final = 16
# Protocol-bound: stored in place of a label that is not a token (never a vocabulary member).
LABEL_UNRECOGNISED: Final = "unrecognised"
_SKIP_TEXT: Final = {"no_pass": "generation not passed"}


def clean_token(value: object) -> str | None:
    """The value when it is a lower-case token, else None (a service text is never kept)."""

    return value if isinstance(value, str) and _TOKEN.fullmatch(value) else None


def stored_label(value: object) -> str | None:
    """The label to keep in a stage entry: None only when the service returned none; a label
    outside the token grammar is kept as ``LABEL_UNRECOGNISED`` (never as None, which would
    let the ``passed`` flag alone read as a pass)."""

    if value is None:
        return None
    return clean_token(value) or LABEL_UNRECOGNISED


def clean_reason_codes(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    tokens = [token for token in (clean_token(item) for item in value) if token is not None]
    return tokens[:MAX_REASON_CODES]


def stage_outcome(stage: Mapping[str, Any]) -> str:
    """One token for one stage entry: ``passed``, another label of the shared vocabulary,
    ``not_passed`` (the stage says it did not pass and returned no label), ``not_run``, a
    lifecycle end, ``running`` or ``unknown``."""

    state = stage.get("state")
    if state == "skipped":
        return OUTCOME_NOT_RUN
    if state in _LIFECYCLE_ENDS:
        return str(state)
    if state == "running":
        return OUTCOME_RUNNING
    if state != "finished":
        return OUTCOME_UNKNOWN
    passed = stage.get("passed")
    if not isinstance(passed, bool):
        return OUTCOME_UNKNOWN
    label = stage.get("label")
    # Legacy rule: a record without any label (written before the labels existed, or a service
    # that returned none) is judged by the flag alone, which the backend derives from a completed
    # status, ``pipeline_passed`` and the delivered digest. Any label that is present must be a
    # token of the shared vocabulary and agree with the flag: an unrecognised one reads unknown.
    if label is None:
        return LABEL_PASSED if passed else OUTCOME_NOT_PASSED
    if not isinstance(label, str) or label not in DELIVERABLE_LABELS:
        return OUTCOME_UNKNOWN
    # The label and the verified flag must agree: only a pass reads "passed".
    if (label == LABEL_PASSED) != passed:
        return OUTCOME_UNKNOWN
    return str(label)


def stage_passed(stage: Mapping[str, Any]) -> bool:
    """Whether the stage's own outcome is ``passed``. The one reader of the passed token for the
    run controller (a contradictory label and flag read ``unknown``, so never a pass)."""

    return stage_outcome(stage) == LABEL_PASSED


def flow_outcome(state: object, stages: Sequence[Mapping[str, Any]]) -> str:
    """The outcome of the stage that decided the run: the last one that ran. A run that did not
    complete keeps its lifecycle word."""

    if state == "running":
        return OUTCOME_RUNNING
    if state != "completed":
        return state if isinstance(state, str) and state in _LIFECYCLE_ENDS else OUTCOME_UNKNOWN
    for stage in reversed(stages):
        outcome = stage_outcome(stage)
        if outcome != OUTCOME_NOT_RUN:
            return outcome
    return OUTCOME_UNKNOWN


def _stage_note(stage: Mapping[str, Any]) -> str | None:
    if stage.get("state") != "skipped":
        return None
    reason = clean_token(stage.get("reason"))
    return "not run (" + _SKIP_TEXT.get(reason or "", reason or "no reason recorded") + ")"


def _summary(document: Mapping[str, Any], stages: Sequence[Mapping[str, Any]], outcome: str) -> str:
    state = document.get("state")
    if state != "completed":
        code = clean_token(document.get("error_code"))
        return f"run {state}" + (f" ({code})" if code else "")
    parts: list[str] = []
    for stage in stages:
        note = _stage_note(stage)
        if note is not None:
            parts.append(f"{stage.get('kind')} {note}")
            continue
        text = f"{stage.get('kind')} stage: {stage.get('outcome')}"
        reasons = stage.get("reason_codes")
        if isinstance(reasons, list) and reasons:
            text += " (reasons: " + ", ".join(str(item) for item in reasons) + ")"
        parts.append(text)
    return "; ".join(parts) if parts else f"outcome {outcome}"


def with_outcome(document: Mapping[str, Any]) -> dict[str, Any]:
    """The flow document plus ``outcome`` and ``summary`` and, per stage, ``outcome`` (and a
    ``note`` for a stage that did not run). Computed from what the record holds: a stage reads
    ``passed`` only with the flag true and either the label ``passed`` or, for a legacy record,
    no label at all; a label that is not in the vocabulary reads ``unknown``."""

    raw = document.get("stages")
    stages: list[dict[str, Any]] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        entry = dict(item)
        entry["outcome"] = stage_outcome(entry)
        note = _stage_note(entry)
        if note is not None:
            entry["note"] = note
        stages.append(entry)
    outcome = flow_outcome(document.get("state"), stages)
    summary = _summary(document, stages, outcome)
    return {**document, "stages": stages, "outcome": outcome, "summary": summary}
