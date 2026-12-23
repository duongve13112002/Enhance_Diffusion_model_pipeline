"""Project a validated audit plan into the obligations of one editor call."""

from __future__ import annotations

import hashlib
import unicodedata
from collections.abc import Collection, Iterable
from typing import TYPE_CHECKING, Final

from pydantic import Field

from image_correction.audit_plan import (
    AuditPlan,
    EditOperation,
    EditOperationKind,
    ObservationType,
    Requirement,
    RequirementKind,
    RequirementStatus,
)
from image_correction.change_kinds import ChangeKind
from image_correction.contracts import RegistryId
from image_correction.editor_contracts import (
    MAX_TRANSPORT_PROMPT,
    EditorContractModel,
    PreservationBinding,
    RequirementBinding,
    RequirementDisposition,
    verbatim_text_is_sendable,
)
from image_correction.requirement_reconciliation import (
    pending_ids_from_rows,
    plan_counted_removal_source_ids,
    plan_replaced_entity_ids,
)
from image_correction.user_supplied_references import declared_user_references, user_reference_id

if TYPE_CHECKING:
    from image_correction.config import RuntimeSettings
    from image_correction.contracts import CorrectionRequest, CorrectionRequestV06

# Protocol-bound closed refusal names of a user sentence that support assembly cannot admit.
SENTENCE_MISMATCH: Final = "editor_user_sentence_mismatch"
SENTENCE_INVALID: Final = "editor_user_sentence_invalid"
SENTENCE_TOO_LONG: Final = "editor_user_sentence_too_long"


class UnboundPreservationError(ValueError):
    """A legacy goal cannot be classified against excluded requirement identities."""


class EditorTextPlan(EditorContractModel):
    """How one job's editor text differs from the plain checklist (EDITTEXT, decision 1064).

    Its presence selects the cleaned checklist. ``sentence`` is the user's own prompt, set only
    for a typed edit job on a route with a direct form; ``user_image_ids`` are the images that
    prompt may name by number, in the user's order. ``None`` in place of the record is today's
    text (``correction.editor_text.exclude_changed_from_keep: false``). A plan-less dispatch
    takes its record from ``unplanned_editor_text``.
    """

    sentence: str | None = Field(repr=False)
    user_image_ids: tuple[RegistryId, ...]


def editor_text_plan(
    settings: RuntimeSettings,
    *,
    service_id: str,
    plan: AuditPlan,
    request: CorrectionRequest | CorrectionRequestV06,
) -> EditorTextPlan | None:
    """Derive the record from the profile and the job; the mint and the registry both call it."""

    correction = settings.correction
    if correction is None or not correction.editor_text.exclude_changed_from_keep:
        return None
    # A generate-then-edit plan carries no edit marker: its prompt describes a scene, so the
    # fixes alone are sent (decision 1064, Q1).
    if (
        correction.editor_text.form != "direct"
        or plan.edit_job is None
        or not settings.route_has_direct_editor_text(service_id)
    ):
        return EditorTextPlan(sentence=None, user_image_ids=())
    return EditorTextPlan(
        sentence=request.original_prompt,
        user_image_ids=tuple(
            user_reference_id(digest)
            for digest, _ in declared_user_references(request.upstream_metadata)
        ),
    )


def unplanned_editor_text(
    settings: RuntimeSettings, *, service_id: str, instruction: str, reference_ids: tuple[str, ...]
) -> EditorTextPlan | None:
    """The record of a plan-less edit: its instruction leads, or ``None`` for the checklist.

    ``instruction`` is the typed edit instruction the dispatch was admitted with, sent whole, and
    ``reference_ids`` are its user images. Without a plan there is no kept object to clean, so
    ``exclude_changed_from_keep`` changes nothing here and any other profile keeps its text.
    """

    correction = settings.correction
    if (
        correction is None
        or correction.editor_text.form != "direct"
        or not settings.route_has_direct_editor_text(service_id)
    ):
        return None
    return EditorTextPlan(sentence=instruction, user_image_ids=reference_ids)


def sentence_problem(text: EditorTextPlan | None, prompt_sha256: str) -> str | None:
    """The refusal name of a carried sentence that is not the bound prompt or cannot be sent."""

    if text is None or text.sentence is None:
        return None
    if hashlib.sha256(text.sentence.encode("utf-8")).hexdigest() != prompt_sha256:
        return SENTENCE_MISMATCH
    if not verbatim_text_is_sendable(text.sentence):
        return SENTENCE_INVALID
    return SENTENCE_TOO_LONG if len(text.sentence) > MAX_TRANSPORT_PROMPT else None


def plan_covers_request(plan: AuditPlan) -> bool:
    """Whether the plan's edits serve every requirement the image does not meet yet.

    An unmet requirement no edit serves is a part of the request that this plan withholds.
    """

    served = {identifier for edit in plan.edits for identifier in edit.requirement_ids}
    settled = served | membership_excluded_ids(plan, plan.edits)
    unmet = {RequirementStatus.VIOLATED, RequirementStatus.UNVERIFIABLE}
    return bool(plan.edits) and all(
        item.id in settled for item in plan.requirements if item.status in unmet
    )


def direct_sentence(
    text: EditorTextPlan | None,
    plan: AuditPlan,
    *,
    whole_plan: bool,
    sent_reference_ids: tuple[str, ...] | None,
) -> str | None:
    """The sentence this editor call sends first, or ``None`` for the checklist form.

    The whole sentence asks for the whole request, so it is sent only when this call performs
    all of it: ``whole_plan`` is false for a reference pass, an edit round or a dropped edit.
    The user's image numbers must stay true, so every declared user image is sent, first and in
    order; ``sent_reference_ids`` is ``None`` before the images are attached (the preflight).
    """

    if text is None or text.sentence is None or plan.edit_job is None or not whole_plan:
        return None
    images = text.user_image_ids
    if sent_reference_ids is not None and sent_reference_ids[: len(images)] != images:
        return None
    return text.sentence if plan_covers_request(plan) else None


def membership_targets(edit: EditOperation) -> tuple[str, ...]:
    """Decision 409 exempts only targets of the admitted membership-changing operation."""
    if edit.operation in (
        EditOperationKind.ADD,
        EditOperationKind.REMOVE,
        EditOperationKind.REPLACE,
    ):
        return edit.target_entity_ids
    return ()


def _edit_is_removal(item: Requirement, edit: EditOperation) -> bool:
    change_kind = getattr(edit, "change_kind", None)
    if change_kind is not None:
        return change_kind is ChangeKind.OBJECT_REMOVE
    return edit.operation is EditOperationKind.REMOVE and item.kind is not RequirementKind.COUNT


def _is_removal_requirement(item: Requirement, bound_edits: Collection[EditOperation]) -> bool:
    """True when a repair requirement names a target to remove rather than a present state."""
    if item.kind is RequirementKind.NEGATIVE:
        return True
    return bool(bound_edits) and all(_edit_is_removal(item, edit) for edit in bound_edits)


def bound_requirement_ids(
    requirement_ids: Collection[str], excluded: Collection[str]
) -> tuple[str, ...]:
    """The ids of an edit or region that the editor request binds (excluded ids have no row)."""
    return tuple(identifier for identifier in requirement_ids if identifier not in excluded)


def attribute_edit_subject_ids(plan: AuditPlan, edits: tuple[EditOperation, ...]) -> frozenset[str]:
    """Return the exact observed subjects of approved, in-place attribute edits."""

    by_id = {item.id: item for item in plan.requirements}
    subjects: set[str] = set()
    for edit in edits:
        if (
            edit.operation is not EditOperationKind.ATTRIBUTE
            or edit.change_kind is not ChangeKind.ATTRIBUTE
        ):
            continue
        for requirement_id in edit.requirement_ids:
            requirement = by_id[requirement_id]
            if (
                requirement.kind is not RequirementKind.ATTRIBUTE
                or len(requirement.depends_on) != 1
            ):
                continue
            target = by_id[requirement.depends_on[0]]
            if (
                target.kind is RequirementKind.ENTITY
                and target.status is RequirementStatus.SATISFIED
                and target.observation_type is ObservationType.VISIBLE
            ):
                subjects.add(target.id)
    return frozenset(subjects)


def _same_text(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def changed_requirement_ids(plan: AuditPlan, edits: Iterable[EditOperation]) -> frozenset[str]:
    """The requirements ``edits`` change: the bound ones and all they reach by ``depends_on``.

    Identity only, never words: an edit of a scarf's colour binds the colour requirement, which
    depends on the scarf, so the scarf changes too. An editor sees no ids, so a row whose exact
    (NFC) text equals a changed row's text reads as the same thing and counts as changed.
    """

    by_id = {item.id: item for item in plan.requirements}
    pending = [identifier for edit in edits for identifier in edit.requirement_ids]
    reached: set[str] = set()
    while pending:
        identifier = pending.pop()
        if identifier in by_id and identifier not in reached:
            reached.add(identifier)
            pending.extend(by_id[identifier].depends_on)
    texts = {_same_text(by_id[identifier].text) for identifier in reached}
    return frozenset(item.id for item in plan.requirements if _same_text(item.text) in texts)


def membership_excluded_ids(
    plan: AuditPlan, edits: tuple[EditOperation, ...], *, withheld: Collection[str] = ()
) -> frozenset[str]:
    """The withheld ids plus every id an add, remove or replace leaves without a fixed state."""

    excluded = frozenset(withheld)
    if not any(membership_targets(edit) for edit in edits):
        return excluded
    repair_ids = {identifier for edit in edits for identifier in edit.requirement_ids}
    current = plan.model_copy(update={"edits": edits})
    pending = pending_ids_from_rows(
        ((item.id, item.kind, item.depends_on) for item in plan.requirements),
        {item.id: item.status for item in plan.requirements},
        repair_ids,
    )
    return excluded | (
        plan_replaced_entity_ids(current)
        | (plan_counted_removal_source_ids(current) - repair_ids)
        | pending
        | frozenset(
            item.id
            for item in plan.requirements
            if item.status is RequirementStatus.NOT_APPLICABLE and item.id not in repair_ids
        )
    )


def editor_requirements(
    plan: AuditPlan,
    edits: tuple[EditOperation, ...],
    *,
    withheld: Collection[str] = (),
    exclude_changed: bool = False,
) -> tuple[tuple[RequirementBinding, ...], frozenset[str]]:
    """The requirement rows of one editor call, and the plan ids left without a row.

    ``exclude_changed`` is the profile's ``correction.editor_text.exclude_changed_from_keep``:
    a requirement the edits change gets no protect row, and one text is protected once. The
    verifier still receives every omitted requirement, rebuilt from the reviewed plan.
    """

    repair_ids = {identifier for edit in edits for identifier in edit.requirement_ids}
    edits_by_requirement: dict[str, list[EditOperation]] = {}
    for edit in edits:
        for identifier in edit.requirement_ids:
            edits_by_requirement.setdefault(identifier, []).append(edit)
    membership_change = any(membership_targets(edit) for edit in edits)
    excluded = membership_excluded_ids(plan, edits, withheld=withheld)
    # An edit's own replacement source is bound to that edit by design (the observe step marks
    # the still-visible source violated) and stays excluded from the prompt bindings; any other
    # excluded id bound by a repair is a real conflict. An edit with nothing left to bind after
    # the projection has no request row either, so every caller refuses it for this one reason.
    for edit in edits:
        if (set(edit.requirement_ids) - {edit.replacement_source_id}) & excluded:
            raise ValueError("an editor repair binds an inapplicable requirement")
        if not bound_requirement_ids(edit.requirement_ids, excluded):
            raise ValueError("an editor edit binds no requirement after projection")
    bindings = []
    attribute_subjects = attribute_edit_subject_ids(plan, edits)
    changed = changed_requirement_ids(plan, edits) if exclude_changed else frozenset()
    unprotected: set[str] = set()
    protected_texts: set[str] = set()
    for item in plan.requirements:
        if item.id in excluded:
            continue
        removal = False
        text = item.text
        if item.id in repair_ids:
            if item.negative_target == "predicate":
                raise ValueError("a bound constraint cannot authorize an editor repair")
            disposition = RequirementDisposition.REPAIR
            removal = _is_removal_requirement(item, edits_by_requirement.get(item.id, ()))
        elif (
            membership_change
            and item.kind is RequirementKind.NEGATIVE
            and item.negative_target != "predicate"
        ):
            disposition = RequirementDisposition.CONSTRAINT
        else:
            disposition = RequirementDisposition.PROTECT
            if exclude_changed:
                if item.id in changed or _same_text(item.text) in protected_texts:
                    unprotected.add(item.id)
                    continue
                protected_texts.add(_same_text(item.text))
            if item.id in attribute_subjects:
                text = (
                    f"Keep the same subject and placement: {item.text}. "
                    "Preserve its other properties. Apply only the requested attribute change."
                )
        bindings.append(
            RequirementBinding(
                requirement_id=item.id,
                text=text,
                disposition=disposition,
                mandatory=True,
                removal=removal,
            )
        )
    return tuple(bindings), excluded | unprotected


def preservation_bindings(
    edits: tuple[EditOperation, ...],
) -> tuple[tuple[PreservationBinding, ...], dict[str, str]]:
    # Preserve the existing goal order and wire IDs. Merge equal display strings only for
    # rendering: every contributing requirement identity stays available for scoping.
    grouped: dict[str, list[tuple[str, ...] | None]] = {}
    for edit in edits:
        groups = edit.preserve_requirement_ids
        for index, content in enumerate(edit.preserve_content):
            grouped.setdefault(content, []).append(None if groups is None else groups[index])
    by_text = {
        text: f"preserve-{hashlib.sha256(text.encode()).hexdigest()[:24]}" for text in grouped
    }
    if len(set(by_text.values())) != len(by_text):
        raise ValueError("preservation identity collision")
    bindings = []
    for content, groups_for_content in grouped.items():
        if () in groups_for_content:
            bound: tuple[str, ...] | None = ()
        elif None in groups_for_content:
            bound = None
        else:
            bound = tuple(
                dict.fromkeys(
                    identifier for group in groups_for_content if group for identifier in group
                )
            )
        bindings.append(
            PreservationBinding(
                preservation_id=by_text[content],
                text=content,
                mandatory=True,
                bound_requirement_ids=bound,
            )
        )
    return tuple(bindings), by_text


def scope_preservation(
    bindings: tuple[PreservationBinding, ...], excluded: Collection[str]
) -> tuple[PreservationBinding, ...]:
    if not excluded:
        return bindings
    scoped = []
    for item in bindings:
        ids = item.bound_requirement_ids
        if ids is None:
            raise UnboundPreservationError("editor preservation provenance is unbound")
        if not ids or any(identifier not in excluded for identifier in ids):
            scoped.append(item)
    return tuple(scoped)


def editor_preservation(
    bindings: tuple[PreservationBinding, ...],
    excluded: Collection[str],
    plan: AuditPlan,
    edits: tuple[EditOperation, ...],
    *,
    exclude_changed: bool = False,
) -> tuple[PreservationBinding, ...]:
    """Project keep goals, using the property-scoped instruction for an edited subject.

    With ``exclude_changed`` a goal is kept only when it adds something: one that names a changed
    requirement, or repeats the text of a requirement row, is left out. A remaining goal without
    provenance cannot be classified and is refused.
    """

    if exclude_changed:
        changed = changed_requirement_ids(plan, edits)
        texts = {_same_text(item.text) for item in plan.requirements}
        goals = tuple(item for item in bindings if _same_text(item.text) not in texts)
        if any(item.bound_requirement_ids is None for item in goals):
            raise UnboundPreservationError("editor preservation provenance is unbound")
        return scope_preservation(
            tuple(item for item in goals if changed.isdisjoint(item.bound_requirement_ids or ())),
            excluded,
        )
    subjects = attribute_edit_subject_ids(plan, edits)
    return tuple(
        item
        for item in scope_preservation(bindings, excluded)
        if not item.bound_requirement_ids or not subjects.issuperset(item.bound_requirement_ids)
    )
