"""Labels and aliases of ACTIVE concepts (R3-VN-ALIASES-IMPORT; user decisions 434-438).

An approved concept has no edit route (``PUT /records`` takes drafts only) and a re-import never
changes a stored record. This module is the one supported way to give an ACTIVE concept new
labels: a pinned, user-approved table becomes one ACTIVE-to-ACTIVE revision per concept, written
in a single store transaction, only after the human curator PIN (``set-concept-labels`` in
``knowledge_curator_cli``). It changes the preferred label and the alias mapping and nothing
else: kind, domain, description, lifecycle and the concept id stay as they are.

The same table makes ``import-infor`` idempotent. A keyword equal to a table row's previous or
preferred label rebuilds exactly the stored concept payload (id, label, aliases and derived
``version_id``), so the preflight sees it as already present instead of a duplicate concept or a
conflict.

Fail-closed invariant: every table cell is NFC, free of compatibility forms, hidden characters
and mixed scripts; the alias namespace is disjoint from the label namespace and unique under
casefolding across the whole batch and against every other concept in the store; banned aliases
come from the profile; the batch is all-or-nothing.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, field_validator

from image_correction.json_depth import (
    MAX_STORED_JSON_DEPTH,
    JsonDepthError,
    JsonEncodingError,
    validate_json_bounded,
)
from image_correction.knowledge_contracts import (
    ConceptPayload,
    KnowledgeLifecycleState,
    KnowledgeRecord,
    KnowledgeRecordKind,
    ReviewDecision,
    ReviewState,
    knowledge_payload_sha256,
)
from image_correction.knowledge_curator_import import (
    ConceptLabelRule,
    CuratorImportError,
    describe_validation_error,
)
from image_correction.knowledge_unicode import is_default_ignorable, letter_script_family
from image_correction.paths import ProjectPathError, resolve_project_path, resolve_project_root
from image_correction.references import MAX_CONCEPT_LABEL_CHARACTERS, ReferenceConcept
from image_correction.safe_artifact_io import ProjectArtifactSizeError, read_bounded_project_file

# Protocol-bound: the table schema (any other header refuses the file).
TABLE_COLUMNS = ("concept_id", "previous_label", "preferred_label", "alias")
APPROVAL_SCHEMA = "concept-labels-approval-v1"
# Artifact-bound: the nested concept version id carries this infix; both commands derive it the
# same way so a rebuilt concept equals the stored one.
_VERSION_INFIX = "-lbl-"
_VERSION_DIGEST_CHARS = 16
_CONCEPT_ID = re.compile(r"concept-[0-9a-f]{16}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_UTF8_BOM = "﻿"
# Safety-bound: categories never accepted in a label (controls, format, surrogates, private use,
# unassigned, line and paragraph separators); a space other than U+0020 is refused separately.
_REFUSED_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})
_SHOWN_CHARS = 48
# Safety-bound: reason text stored with every revision (the review reason bound of the store).
_REASON_MAX_CHARS = 4_096
CONCEPT_LABELS_DECISION_MARKER = (
    "set-concept-labels via knowledge_curator_cli (development profile, PIN-checked terminal)"
)


class ConceptLabelError(CuratorImportError):
    """The label table, its approval or the store state cannot be used; ``code`` names why."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def fold(text: str) -> str:
    """The comparison key of a label or alias: NFC, then casefold."""

    return unicodedata.normalize("NFC", text).casefold()


def _shown(value: str) -> str:
    """A bounded, ASCII-escaped excerpt, so a hidden character can never reach a log line."""

    text = value if len(value) <= _SHOWN_CHARS else value[:_SHOWN_CHARS] + "..."
    return text.encode("ascii", "backslashreplace").decode("ascii")


@dataclass(frozen=True, slots=True)
class ConceptLabelEntry:
    """The approved labels of one concept: the label it has today and the labels it gets."""

    concept_id: str
    previous_label: str
    preferred_label: str
    aliases: tuple[str, ...]

    @property
    def labels(self) -> dict[str, str]:
        return {f"alias-{index}": alias for index, alias in enumerate(self.aliases, start=1)}

    @property
    def version_id(self) -> str:
        body = {
            "concept_id": self.concept_id,
            "preferred_label": self.preferred_label,
            "aliases": list(self.aliases),
        }
        data = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(data.encode("utf-8")).hexdigest()[:_VERSION_DIGEST_CHARS]
        return f"{self.concept_id}{_VERSION_INFIX}{digest}"


def check_text(value: str, what: str, *, max_chars: int) -> str:
    """One label cell: strict NFC visible text with single spaces and a single script family."""

    if not value or value != value.strip():
        raise ConceptLabelError("text_blank_or_padded", f"{what} is empty or padded")
    if len(value) > max_chars:
        raise ConceptLabelError("text_too_long", f"{what} exceeds {max_chars} characters")
    if unicodedata.normalize("NFC", value) != value:
        raise ConceptLabelError("text_not_nfc", f"{what} is not NFC text: {_shown(value)!r}")
    if unicodedata.normalize("NFKC", value) != value:
        raise ConceptLabelError(
            "text_compatibility_form", f"{what} holds a compatibility form: {_shown(value)!r}"
        )
    for character in value:
        category = unicodedata.category(character)
        if (
            category in _REFUSED_CATEGORIES
            or is_default_ignorable(character)
            or (category.startswith("Z") and character != " ")
        ):
            raise ConceptLabelError(
                "text_hidden_character",
                f"{what} holds a control, format or invisible character (U+{ord(character):04X})",
            )
    if "  " in value:
        raise ConceptLabelError("text_double_space", f"{what} holds a repeated space")
    families = {
        family for character in value if (family := letter_script_family(character)) is not None
    }
    if len(families) > 1:
        raise ConceptLabelError(
            "text_mixed_script", f"{what} mixes scripts ({', '.join(sorted(families))})"
        )
    return value


def parse_label_table(data: bytes, rule: ConceptLabelRule) -> tuple[ConceptLabelEntry, ...]:
    """The validated entries of a label table; nothing is read from the store here."""

    if len(data) > rule.max_table_bytes:
        raise ConceptLabelError("table_too_large", "the table exceeds max_table_bytes")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ConceptLabelError("table_encoding", "the table must be UTF-8") from None
    text = text.removeprefix(_UTF8_BOM)
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except csv.Error as error:
        raise ConceptLabelError("table_syntax", f"the table is not valid CSV: {error}") from None
    if not rows or tuple(rows[0]) != TABLE_COLUMNS:
        raise ConceptLabelError("table_header", f"the header must be {','.join(TABLE_COLUMNS)}")
    groups: dict[str, tuple[str, str, list[str]]] = {}
    for number, row in enumerate(rows[1:], start=2):
        if len(row) != len(TABLE_COLUMNS):
            raise ConceptLabelError("table_row_shape", f"row {number} needs four columns")
        concept_id, previous, preferred, alias = row
        if _CONCEPT_ID.fullmatch(concept_id) is None:
            raise ConceptLabelError("concept_id_invalid", f"row {number}: {_shown(concept_id)!r}")
        check_text(previous, f"row {number} previous_label", max_chars=MAX_CONCEPT_LABEL_CHARACTERS)
        check_text(
            preferred, f"row {number} preferred_label", max_chars=MAX_CONCEPT_LABEL_CHARACTERS
        )
        group = groups.setdefault(concept_id, (previous, preferred, []))
        if group[:2] != (previous, preferred):
            raise ConceptLabelError(
                "concept_rows_disagree", f"row {number}: {concept_id} names two label pairs"
            )
        if alias:
            check_text(alias, f"row {number} alias", max_chars=rule.max_alias_characters)
        group[2].append(alias)
    if not groups:
        raise ConceptLabelError("table_empty", "the table holds no concept")
    if len(groups) > rule.max_concepts:
        raise ConceptLabelError("too_many_concepts", f"{len(groups)} > max_concepts")
    entries = tuple(
        _entry(concept_id, previous, preferred, aliases, rule)
        for concept_id, (previous, preferred, aliases) in groups.items()
    )
    _check_batch(entries, rule)
    return entries


def _entry(
    concept_id: str, previous: str, preferred: str, aliases: list[str], rule: ConceptLabelRule
) -> ConceptLabelEntry:
    if "" in aliases and len(aliases) != 1:
        raise ConceptLabelError(
            "alias_blank", f"{concept_id}: an empty alias is allowed only as the sole row"
        )
    present = [alias for alias in aliases if alias]
    if len(present) > rule.max_aliases_per_concept:
        raise ConceptLabelError("too_many_aliases", f"{concept_id} exceeds max_aliases_per_concept")
    ordered = tuple(sorted(present, key=lambda alias: (fold(alias), alias)))
    return ConceptLabelEntry(concept_id, previous, preferred, ordered)


def _check_batch(entries: Sequence[ConceptLabelEntry], rule: ConceptLabelRule) -> None:
    banned = {fold(alias) for alias in rule.banned_aliases}
    label_owner: dict[str, str] = {}
    for entry in entries:
        for label in {entry.previous_label, entry.preferred_label}:
            owner = label_owner.setdefault(fold(label), entry.concept_id)
            if owner != entry.concept_id:
                raise ConceptLabelError(
                    "duplicate_label", f"{entry.concept_id} and {owner} share a label"
                )
    alias_owner: dict[str, str] = {}
    for entry in entries:
        for alias in entry.aliases:
            key = fold(alias)
            if key in banned:
                raise ConceptLabelError(
                    "banned_alias", f"{entry.concept_id}: {_shown(alias)!r} is excluded"
                )
            if key in label_owner:
                raise ConceptLabelError(
                    "alias_equals_label",
                    f"{entry.concept_id}: {_shown(alias)!r} is a label of {label_owner[key]}",
                )
            if key in alias_owner:
                raise ConceptLabelError(
                    "duplicate_alias",
                    f"{_shown(alias)!r} appears for {alias_owner[key]} and {entry.concept_id}",
                )
            alias_owner[key] = entry.concept_id


class _ApprovalDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    decision: StrictInt = Field(gt=0)
    date: str
    quote: str = Field(min_length=1, max_length=512)
    scope: str = Field(min_length=1, max_length=1_024)

    @field_validator("date")
    @classmethod
    def validate_date(cls, value: str) -> str:
        datetime.fromisoformat(value)
        return value

    @field_validator("quote", "scope")
    @classmethod
    def validate_text(cls, value: str) -> str:
        check_text(value, "an approval text", max_chars=1_024)
        return value


class ConceptLabelApproval(BaseModel):
    """The user's recorded approval: decision ids and verbatim quotes, bound to the table."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_: Literal["concept-labels-approval-v1"] = Field(alias="schema")
    table_file: str = Field(min_length=1, max_length=255)
    table_sha256: str
    decisions: tuple[_ApprovalDecision, ...] = Field(min_length=1, max_length=16)

    @field_validator("table_sha256")
    @classmethod
    def validate_digest(cls, value: str) -> str:
        if _SHA256.fullmatch(value) is None:
            raise ValueError("table_sha256 must be 64 lowercase hex digits")
        return value


@dataclass(frozen=True, slots=True)
class LabelInputs:
    entries: tuple[ConceptLabelEntry, ...]
    table_sha256: str
    approval: ConceptLabelApproval
    approval_sha256: str


def _read_pinned(root: Path, relative: str, pin: str, what: str, max_bytes: int) -> bytes:
    try:
        path = resolve_project_path(root, relative, approved_directories=None, require_exists=True)
        data = read_bounded_project_file(path, max_bytes=max_bytes, project_root=root)
    except (ProjectPathError, ProjectArtifactSizeError, OSError, ValueError):
        raise ConceptLabelError(f"{what}_unreadable", f"the {what} file cannot be read") from None
    if hashlib.sha256(data).hexdigest() != pin:
        raise ConceptLabelError(
            f"{what}_pin_mismatch", f"the {what} file does not match the profile {what}_sha256"
        )
    return data


def load_label_inputs(rule: ConceptLabelRule, project_root: str | Path) -> LabelInputs:
    """Read the pinned table and approval from inside the project and validate both."""

    root = resolve_project_root(project_root)
    table_bytes = _read_pinned(
        root, rule.table_file, rule.table_sha256, "table", rule.max_table_bytes
    )
    approval_bytes = _read_pinned(
        root, rule.approval_file, rule.approval_sha256, "approval", rule.max_table_bytes
    )
    entries = parse_label_table(table_bytes, rule)
    try:
        approval = validate_json_bounded(
            ConceptLabelApproval, approval_bytes, max_depth=MAX_STORED_JSON_DEPTH
        )
    except ValidationError as error:
        raise ConceptLabelError("approval_invalid", describe_validation_error(error)) from None
    except (JsonDepthError, JsonEncodingError) as error:
        raise ConceptLabelError("approval_invalid", str(error)) from None
    if approval.table_sha256 != rule.table_sha256:
        raise ConceptLabelError("approval_table_mismatch", "the approval names another table")
    return LabelInputs(entries, rule.table_sha256, approval, rule.approval_sha256)


def keyword_bindings(entries: Iterable[ConceptLabelEntry]) -> Mapping[str, ConceptLabelEntry]:
    """Keyword (folded) to entry, by the previous and the preferred label of each entry."""

    bound: dict[str, ConceptLabelEntry] = {}
    for entry in entries:
        bound[fold(entry.previous_label)] = entry
        bound[fold(entry.preferred_label)] = entry
    return bound


def approval_reason(inputs: LabelInputs) -> str:
    """The review reason: decisions, the user's verbatim quotes and the bound digests."""

    quotes = "; ".join(
        f"decision {item.decision} ({item.date}): “{item.quote}”"
        for item in inputs.approval.decisions
    )
    text = (
        f"{CONCEPT_LABELS_DECISION_MARKER}: {quotes}; table sha256 {inputs.table_sha256}; "
        f"approval sha256 {inputs.approval_sha256}"
    )
    if len(text) > _REASON_MAX_CHARS:
        raise ConceptLabelError("reason_too_long", "the approval reason exceeds the store bound")
    return text


# ---------------------------------------------------------------------------- store plan


@dataclass(frozen=True, slots=True)
class LabelChange:
    entry: ConceptLabelEntry
    head: KnowledgeRecord
    action: Literal["apply", "unchanged"]


def _concept_of(record: KnowledgeRecord) -> ReferenceConcept | None:
    return record.payload.concept if isinstance(record.payload, ConceptPayload) else None


def _head_state(entry: ConceptLabelEntry, head: KnowledgeRecord) -> Literal["apply", "unchanged"]:
    concept = _concept_of(head)
    if concept is None or head.kind is not KnowledgeRecordKind.CONCEPT:
        raise ConceptLabelError("not_a_concept", f"{entry.concept_id} is not a concept record")
    if (
        head.lifecycle_state is not KnowledgeLifecycleState.ACTIVE
        or head.review.state is not ReviewState.APPROVED
    ):
        raise ConceptLabelError(
            "concept_not_active", f"{entry.concept_id} is not an approved ACTIVE concept"
        )
    if (
        concept.version_id == entry.version_id
        and concept.preferred_label == entry.preferred_label
        and dict(concept.labels) == entry.labels
    ):
        return "unchanged"
    if concept.preferred_label == entry.previous_label and not concept.labels:
        return "apply"
    raise ConceptLabelError(
        "unexpected_head",
        f"{entry.concept_id} holds label {_shown(concept.preferred_label)!r} with "
        f"{len(concept.labels)} alias(es), not the state the user approved",
    )


def plan_changes(
    entries: Sequence[ConceptLabelEntry],
    heads: Iterable[KnowledgeRecord],
    *,
    max_records_per_transaction: int,
) -> tuple[LabelChange, ...]:
    """Check the whole batch against the store heads; any problem refuses the whole batch."""

    by_id = {head.record_id: head for head in heads}
    batch_ids = {entry.concept_id for entry in entries}
    changes: list[LabelChange] = []
    for entry in entries:
        head = by_id.get(entry.concept_id)
        if head is None:
            raise ConceptLabelError("concept_missing", f"{entry.concept_id} is not in the store")
        changes.append(LabelChange(entry, head, _head_state(entry, head)))
    taken = _store_labels(by_id.values(), batch_ids)
    for entry in entries:
        for label in (entry.preferred_label, *entry.aliases):
            owner = taken.get(fold(label))
            if owner is not None:
                raise ConceptLabelError(
                    "collides_with_store",
                    f"{entry.concept_id}: {_shown(label)!r} is already a label of {owner}",
                )
    actions = {change.action for change in changes}
    if len(actions) > 1:
        raise ConceptLabelError(
            "mixed_state", "some concepts already hold the approved labels and some do not"
        )
    pending = sum(1 for change in changes if change.action == "apply")
    if pending > max_records_per_transaction:
        raise ConceptLabelError(
            "transaction_too_large", f"{pending} concepts exceed max_records_per_transaction"
        )
    return tuple(changes)


def _store_labels(heads: Iterable[KnowledgeRecord], batch_ids: set[str]) -> dict[str, str]:
    taken: dict[str, str] = {}
    for head in heads:
        concept = _concept_of(head)
        if concept is None or head.record_id in batch_ids:
            continue
        for label in (concept.preferred_label, *concept.labels.values()):
            taken.setdefault(fold(label), head.record_id)
    return taken


def revised_records(
    changes: Sequence[LabelChange], *, curator_id: str, reason: str, now: datetime
) -> list[KnowledgeRecord]:
    """One ACTIVE revision per concept to change, approved by the curator."""

    records: list[KnowledgeRecord] = []
    for change in changes:
        if change.action != "apply":
            continue
        head, entry = change.head, change.entry
        concept = _concept_of(head)
        if concept is None:
            raise ConceptLabelError("not_a_concept", f"{entry.concept_id} is not a concept record")
        revised = ReferenceConcept.model_validate(
            {
                **concept.model_dump(mode="python"),
                "version_id": entry.version_id,
                "preferred_label": entry.preferred_label,
                "labels": entry.labels,
            }
        )
        payload = ConceptPayload(concept=revised)
        revision = head.revision_number + 1
        suffix = hashlib.sha256(
            f"{head.version_id}\0{knowledge_payload_sha256(payload)}\0{curator_id}".encode()
        ).hexdigest()[:12]
        records.append(
            KnowledgeRecord(
                record_id=head.record_id,
                version_id=f"{head.record_id}-v{revision}-{suffix}",
                domain=head.domain,
                revision_number=revision,
                revision_of=head.version_id,
                created_at=max(now, head.created_at),
                created_by=curator_id,
                lifecycle_state=KnowledgeLifecycleState.ACTIVE,
                review=ReviewDecision(
                    state=ReviewState.APPROVED,
                    reviewed_by=curator_id,
                    reviewed_at=max(now, head.created_at),
                    reason=reason,
                ),
                payload_sha256=knowledge_payload_sha256(payload),
                payload=payload,
            )
        )
    return records


def change_report(changes: Sequence[LabelChange]) -> list[dict[str, Any]]:
    """One row per concept for the dry run and the final report (labels are not secret)."""

    return [
        {
            "concept_id": change.entry.concept_id,
            "action": change.action,
            "head_version_id": change.head.version_id,
            "previous_label": change.entry.previous_label,
            "preferred_label": change.entry.preferred_label,
            "alias_count": len(change.entry.aliases),
            "new_version_id": change.entry.version_id,
        }
        for change in changes
    ]


def utc_now() -> datetime:
    return datetime.now(UTC)


__all__ = [
    "APPROVAL_SCHEMA",
    "CONCEPT_LABELS_DECISION_MARKER",
    "TABLE_COLUMNS",
    "ConceptLabelApproval",
    "ConceptLabelEntry",
    "ConceptLabelError",
    "LabelChange",
    "LabelInputs",
    "approval_reason",
    "change_report",
    "check_text",
    "fold",
    "keyword_bindings",
    "load_label_inputs",
    "parse_label_table",
    "plan_changes",
    "revised_records",
    "utc_now",
]
