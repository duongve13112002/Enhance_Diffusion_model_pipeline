"""E1c (decision 497): user-supplied references of a reference-guided edit.

Covers the declaration grammar, the per-route-attempt read, the editor binding (order, budget,
capability), the cloud rule, the route-only authorization field, the reserved allocation slots
and the durable runtime round trip. Fail-closed invariant: a user reference is sent first to an
editor that takes references or the job is refused by name; it is never dropped or reordered.
"""

from __future__ import annotations

import hashlib
import io
import json
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

import image_correction.support_assembly as assembly_module
import image_correction.user_supplied_references as user_references_module
from image_correction.auto_reference_execution import attach_user_references
from image_correction.correction_jobs import CorrectionArtifactKind
from image_correction.correction_pipeline import SupportStatus
from image_correction.correction_runtime import CorrectionRuntimeError
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import MAX_REFERENCE_SUBJECT, MaskTransport, ReferenceSupport
from image_correction.reference_pipeline import InputRefusalCode
from image_correction.references import BindingDecision, ReferenceRole
from image_correction.reviewed_authorizations import _encode_authorization
from image_correction.support_assembly import (
    ReferenceImageEvidence,
    assemble_correction_pipeline_input,
)
from image_correction.user_supplied_references import (
    MAX_DISPOSITION_BYTES,
    USER_NOT_SENT_NO_REFERENCE_SUPPORT,
    USER_NOT_SENT_OVER_EDITOR_LIMIT,
    USER_NOT_SENT_UNREADABLE,
    USER_REFERENCE_DIGESTS_KEY,
    USER_REFERENCE_MODE_KEY,
    USER_REFERENCE_NEUTRAL_SUBJECT,
    USER_REFERENCE_SUBJECTS_KEY,
    USER_REFERENCES_CLOUD_NOT_ALLOWED,
    USER_REFERENCES_UNAVAILABLE,
    UserReferenceError,
    UserSuppliedReference,
    declare_user_references,
    declared_user_references,
    is_user_supplied_binding,
    read_user_references,
    sendable_user_references,
    stored_unsent_reason,
    unsent_reason,
    user_reference_id,
)
from tests.unit.test_correction_runtime import composed_runtime, png_bytes, request
from tests.unit.test_support_assembly import (
    SamExecutor,
    _approved,
    _capabilities,
    _mask,
    _png,
    _reference_binding,
    _request,
)

MULTIPLE = _capabilities(MaskTransport.VISUAL_HINT, ReferenceSupport.MULTIPLE)
NONE_CAPABILITIES = _capabilities(MaskTransport.VISUAL_HINT, ReferenceSupport.NONE)


def user_reference(
    seed: int = 1, subject: str = "red coat", media_type: str = "image/png"
) -> UserSuppliedReference:
    data = _png((seed, 50 + seed, 90))
    return UserSuppliedReference(
        sha256=hashlib.sha256(data).hexdigest(), media_type=media_type, subject=subject, data=data
    )


def assemble(support: Any) -> Any:
    executor = SamExecutor((_mask((1, 1, 7, 7)),))
    return assemble_correction_pipeline_input(
        _approved(support, executor),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )


# --- declaration grammar ---------------------------------------------------------------------


def test_no_user_references_declare_nothing_so_the_request_bytes_are_unchanged() -> None:
    assert declare_user_references(()) == {}
    assert declared_user_references({"generation_job_id": "g"}) == ()


def test_the_declaration_round_trips_order_digests_and_subjects() -> None:
    first, second = user_reference(1, "red coat"), user_reference(2, "blue hat")
    declared = declare_user_references((first, second))
    assert declared_user_references(declared) == (
        (first.sha256, "red coat"),
        (second.sha256, "blue hat"),
    )
    assert list(declared) == [USER_REFERENCE_DIGESTS_KEY, USER_REFERENCE_SUBJECTS_KEY]
    reordered = declare_user_references((second, first))
    assert declared != reordered


def test_a_duplicate_reference_is_refused_never_merged() -> None:
    item = user_reference()
    with pytest.raises(UserReferenceError) as caught:
        declare_user_references((item, item))
    assert caught.value.code == USER_REFERENCES_UNAVAILABLE


@pytest.mark.parametrize(
    "metadata",
    [
        {USER_REFERENCE_DIGESTS_KEY: "a" * 64},
        {USER_REFERENCE_SUBJECTS_KEY: '["x"]'},
        {USER_REFERENCE_DIGESTS_KEY: "a" * 64, USER_REFERENCE_SUBJECTS_KEY: "not json"},
        {USER_REFERENCE_DIGESTS_KEY: "a" * 64, USER_REFERENCE_SUBJECTS_KEY: '["x","y"]'},
        {USER_REFERENCE_DIGESTS_KEY: "a" * 64, USER_REFERENCE_SUBJECTS_KEY: '{"x":1}'},
        {USER_REFERENCE_DIGESTS_KEY: "A" * 64, USER_REFERENCE_SUBJECTS_KEY: '["x"]'},
        {
            USER_REFERENCE_DIGESTS_KEY: ("a" * 64 + ",") * 2 + "a" * 64,
            USER_REFERENCE_SUBJECTS_KEY: '["x","y","z"]',
        },
        {USER_REFERENCE_DIGESTS_KEY: "a" * 64, USER_REFERENCE_SUBJECTS_KEY: '[""]'},
        {USER_REFERENCE_DIGESTS_KEY: "a" * 64, USER_REFERENCE_SUBJECTS_KEY: '["bad\\u0007"]'},
        {USER_REFERENCE_DIGESTS_KEY: 7, USER_REFERENCE_SUBJECTS_KEY: '["x"]'},
        {USER_REFERENCE_DIGESTS_KEY: "a" * 64, USER_REFERENCE_SUBJECTS_KEY: "[" * 65 + "]" * 65},
    ],
    ids=[
        "digests-only",
        "subjects-only",
        "subjects-not-json",
        "length-mismatch",
        "subjects-not-a-list",
        "uppercase-digest",
        "duplicate-digest",
        "empty-subject",
        "control-character",
        "digests-not-a-string",
        "subjects-too-deep",
    ],
)
def test_a_malformed_declaration_is_refused_by_name(metadata: dict[str, Any]) -> None:
    with pytest.raises(UserReferenceError) as caught:
        declared_user_references(metadata)
    assert caught.value.code == USER_REFERENCES_UNAVAILABLE


def test_an_oversize_subjects_string_is_refused_before_any_parse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def parsed(*_: Any, **__: Any) -> Any:
        raise AssertionError("the subjects string was parsed")

    monkeypatch.setattr(user_references_module, "loads_bounded", parsed)
    oversize = '["' + "x" * (MAX_REFERENCE_SUBJECT * 12 + 8) + '"]'
    with pytest.raises(UserReferenceError) as caught:
        declared_user_references(
            {USER_REFERENCE_DIGESTS_KEY: "a" * 64, USER_REFERENCE_SUBJECTS_KEY: oversize}
        )
    assert caught.value.code == USER_REFERENCES_UNAVAILABLE


@given(
    subjects=st.lists(
        st.text(
            alphabet=st.characters(blacklist_categories=("Cc", "Cs")),
            min_size=1,
            max_size=MAX_REFERENCE_SUBJECT,
        ).filter(lambda text: bool(text.strip())),
        min_size=1,
        max_size=4,
    )
)
def test_any_safe_subject_set_round_trips_through_the_declaration(subjects: list[str]) -> None:
    items = tuple(
        UserSuppliedReference(
            sha256=hashlib.sha256(bytes([index])).hexdigest(),
            media_type="image/png",
            subject=subject,
            data=bytes([index]),
        )
        for index, subject in enumerate(subjects, start=1)
    )
    declared = declare_user_references(items)
    assert declared_user_references(json.loads(json.dumps(declared))) == tuple(
        (item.sha256, item.subject) for item in items
    )


def test_a_reference_must_hash_to_its_declared_digest_and_type() -> None:
    data = _png()
    good = hashlib.sha256(data).hexdigest()
    for kwargs in (
        {"sha256": "0" * 64, "media_type": "image/png", "data": data},
        {"sha256": good, "media_type": "image/gif", "data": data},
        {"sha256": good, "media_type": "image/png", "data": b""},
        {"sha256": good.upper(), "media_type": "image/png", "data": data},
    ):
        with pytest.raises(UserReferenceError):
            UserSuppliedReference(subject="x", **kwargs)
    with pytest.raises(UserReferenceError):
        UserSuppliedReference(sha256=good, media_type="image/png", subject=" ", data=data)


def test_only_a_payload_derived_id_with_the_class_role_is_a_user_binding() -> None:
    item = user_reference()
    role = ReferenceRole.ILLUSTRATION
    assert is_user_supplied_binding(item.reference_id, role, item.sha256)
    assert not is_user_supplied_binding(
        item.reference_id, ReferenceRole.IDENTITY_REFERENCE, item.sha256
    )
    assert not is_user_supplied_binding("user-ref-0000000000000000", role, item.sha256)
    assert not is_user_supplied_binding(user_reference_id("f" * 64), role, "not-a-digest")


# --- the editor binding ----------------------------------------------------------------------


def test_a_user_reference_is_sent_to_an_editor_that_takes_references() -> None:
    # Example C1: input_image + one user reference, local editor with reference capability.
    item = user_reference()
    support = replace(_request(capabilities=MULTIPLE), user_references=(item,))
    work = assemble(support)
    assert work.edit_request is not None, work.support_reason_code
    (bound,) = work.edit_request.references
    assert bound.reference_id == item.reference_id and bound.image.data == item.data
    assert bound.role is ReferenceRole.ILLUSTRATION and bound.subject == "red coat"
    assert bound.requirement_ids and bound.edit_ids == ("ed1",)
    assert bound.allowed_transfers == () and bound.do_not_transfer


def test_the_pipelines_own_request_binding_check_accepts_the_user_references() -> None:
    # The pipeline re-derives each edit's reference ids from the work (reviewed + automatic) and
    # refuses a request that differs; the user class must be part of that derivation.
    from image_correction.correction_pipeline import _request_binding_problem

    support = replace(_request(capabilities=MULTIPLE), user_references=(user_reference(),))
    work = assemble(support)
    assert work.edit_request is not None, work.support_reason_code
    assert _request_binding_problem(work, work.edit_request) is None
    assert work.user_reference_ids == (user_reference().reference_id,)
    forged = work.edit_request.model_copy(
        update={
            "edits": (work.edit_request.edits[0].model_copy(update={"reference_ids": ("other",)}),)
        }
    )
    assert _request_binding_problem(work, forged) == "edit_request_binding_mismatch"


def test_user_references_lead_in_request_order_and_before_the_reviewed_ones() -> None:
    # Example C2: user references first (in the order given), then the plan's own.
    first, second = user_reference(1, "red coat"), user_reference(2, "blue hat")
    support = _request(reference=True, capabilities=MULTIPLE)
    assert support.evidence is not None
    support = replace(
        support,
        user_references=(first, second),
        evidence=replace(
            support.evidence,
            reference_bindings=(_reference_binding(BindingDecision.ACCEPTED),),
            reference_images={
                "ref1": ReferenceImageEvidence("ref1", "reference-image-1", _png((80, 90, 100)))
            },
        ),
    )
    work = assemble(support)
    assert work.edit_request is not None, work.support_reason_code
    assert [item.reference_id for item in work.edit_request.references] == [
        first.reference_id,
        second.reference_id,
        "ref1",
    ]


def test_an_editor_without_reference_capability_refuses_instead_of_dropping() -> None:
    # Example C3: the editor takes no references; nothing is sent and the reason is by name.
    support = replace(_request(capabilities=_capabilities()), user_references=(user_reference(),))
    work = assemble(support)
    assert work.support_status is SupportStatus.UNSUPPORTED
    assert work.support_reason_code == "references_unsupported" and work.edit_request is None


def test_the_request_reference_budget_counts_user_references_and_never_trims() -> None:
    items = (user_reference(1), user_reference(2))
    support = _request(capabilities=MULTIPLE)
    for budget, ready in ((1, False), (2, True)):
        policy = support.policy.model_copy(update={"max_reference_images": budget})
        assert support.evidence is not None
        evidence = replace(support.evidence, policy_sha256=assembly_module.policy_sha256(policy))
        work = assemble(replace(support, policy=policy, evidence=evidence, user_references=items))
        if ready:
            assert work.edit_request is not None and len(work.edit_request.references) == 2
        else:
            assert work.support_reason_code == "reference_limit_exceeded"
            assert work.edit_request is None


@pytest.mark.parametrize(
    "value",
    [(), [user_reference()], (user_reference(), user_reference()), ("not a reference",)],
    ids=["empty", "list", "duplicate", "wrong-type"],
)
def test_support_refuses_a_malformed_user_reference_set(value: Any) -> None:
    with pytest.raises(ValueError, match="user references"):
        replace(_request(capabilities=MULTIPLE), user_references=value)


# --- the route seam --------------------------------------------------------------------------


def test_a_job_without_user_references_is_unchanged_by_the_route_seam() -> None:
    support = _request(capabilities=MULTIPLE)
    assert attach_user_references(support, (), cloud_route=True) is support
    assert support.user_references is None


def test_a_local_editor_gets_the_references_with_or_without_allow_cloud() -> None:
    item = user_reference()
    support = _request(capabilities=MULTIPLE)
    for allow_cloud in (False, True):
        policy = support.policy.model_copy(update={"allow_cloud": allow_cloud})
        attached = attach_user_references(
            replace(support, policy=policy), (item,), cloud_route=False
        )
        assert attached.user_references == (item,)


def test_a_cloud_editor_gets_the_references_only_under_allow_cloud() -> None:
    # Examples C4 and C5.
    item = user_reference()
    support = _request(capabilities=MULTIPLE)
    allowed = replace(support, policy=support.policy.model_copy(update={"allow_cloud": True}))
    assert attach_user_references(allowed, (item,), cloud_route=True).user_references == (item,)
    with pytest.raises(UserReferenceError) as refused:
        attach_user_references(
            replace(support, policy=support.policy.model_copy(update={"allow_cloud": False})),
            (item,),
            cloud_route=True,
        )
    assert refused.value.code == USER_REFERENCES_CLOUD_NOT_ALLOWED


def test_an_authorization_never_carries_the_user_references() -> None:
    support = replace(_request(capabilities=MULTIPLE), user_references=(user_reference(),))
    with pytest.raises(Exception, match="route overlay"):
        _encode_authorization(SimpleNamespace(support_request=support))  # type: ignore[arg-type]


# --- the durable round trip ------------------------------------------------------------------


def stored_request(references: tuple[UserSuppliedReference, ...]) -> Any:
    source = png_bytes()
    return source, request(source).model_copy(
        update={
            "request_id": "user-ref-job",
            "output_dir": "runs/user-ref-job",
            "upstream_metadata": {"fixture": "runtime", **declare_user_references(references)},
        }
    )


def submit(runtime: Any, references: tuple[UserSuppliedReference, ...], key: str = "k") -> Any:
    source, correction = stored_request(references)
    return runtime.submit(
        correction,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key=key,
        evaluated_at=datetime.now(UTC),
    )


def assets(runtime: Any) -> Any:
    return runtime.load_request_assets(
        "user-ref-job", cloud_editor=False, evaluated_at=datetime.now(UTC)
    )


def png_with(color: tuple[int, int, int]) -> UserSuppliedReference:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(buffer, format="PNG")
    data = buffer.getvalue()
    return UserSuppliedReference(
        sha256=hashlib.sha256(data).hexdigest(),
        media_type="image/png",
        subject=USER_REFERENCE_NEUTRAL_SUBJECT,
        data=data,
    )


def test_stored_references_are_reread_in_declared_order(project_tmp: Any) -> None:
    runtime = composed_runtime(project_tmp)
    items = (png_with((9, 9, 9)), png_with((200, 10, 10)))
    submitted = submit(runtime, items)
    runtime.store_user_references(submitted.job.job_id, items)
    assert assets(runtime).user_references == items
    # A repeated store of the same set (an idempotent replay) keeps exactly one copy of each.
    runtime.store_user_references(submitted.job.job_id, items)
    assert assets(runtime).user_references == items


def test_the_same_key_replays_with_the_same_references_and_conflicts_with_other_ones(
    project_tmp: Any,
) -> None:
    # Example C12: the references are part of the digest-bound request, not a side channel.
    from image_correction.correction_jobs import CorrectionJobConflictError

    runtime = composed_runtime(project_tmp)
    items = (png_with((9, 9, 9)),)
    first = submit(runtime, items, key="same")
    again = submit(runtime, items, key="same")
    assert first.created and not again.created and first.job.job_id == again.job.job_id
    with pytest.raises(CorrectionJobConflictError):
        submit(runtime, (png_with((200, 10, 10)),), key="same")
    with pytest.raises(CorrectionJobConflictError):
        submit(runtime, (), key="same")


def test_a_job_without_references_loads_none(project_tmp: Any) -> None:
    runtime = composed_runtime(project_tmp)
    submit(runtime, ())
    assert assets(runtime).user_references == ()


def test_a_missing_or_extra_or_altered_reference_is_refused_never_skipped(
    project_tmp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Examples C7 and C8.
    runtime = composed_runtime(project_tmp)
    items = (png_with((9, 9, 9)), png_with((200, 10, 10)))
    submit(runtime, items)
    runtime.store_user_references("user-ref-job", items[:1])
    with pytest.raises(CorrectionRuntimeError) as missing:
        assets(runtime)
    assert missing.value.reason_code == InputRefusalCode.RECOVERY_INVALID
    runtime.store_user_references("user-ref-job", items[1:])
    assert assets(runtime).user_references == items
    runtime.store_user_references("user-ref-job", (png_with((1, 2, 3)),))
    with pytest.raises(CorrectionRuntimeError):
        assets(runtime)
    store = runtime.store
    original_read = store.read_artifact
    original_list = store.artifacts_for_job
    monkeypatch.setattr(
        store,
        "artifacts_for_job",
        lambda job_id: tuple(
            item for item in original_list(job_id) if item.sha256 != png_with((1, 2, 3)).sha256
        ),
    )
    ids = {
        item.artifact_id
        for item in store.artifacts_for_job("user-ref-job")
        if item.kind is CorrectionArtifactKind.USER_REFERENCE_IMAGE
    }
    monkeypatch.setattr(
        store,
        "read_artifact",
        lambda artifact_id: b"not an image" if artifact_id in ids else original_read(artifact_id),
    )
    with pytest.raises(CorrectionRuntimeError):
        assets(runtime)


@pytest.mark.parametrize(("bound", "accepted"), [(64, True), (63, False)])
def test_the_reread_honours_the_profiles_source_pixel_bound(
    project_tmp: Any, bound: int, accepted: bool
) -> None:
    # E1c audit row: the bound is `max_source_image_pixels`; the references are 8 x 8 = 64 pixels.
    runtime = composed_runtime(project_tmp)
    items = (png_with((9, 9, 9)),)
    submit(runtime, items)
    runtime.store_user_references("user-ref-job", items)
    read = partial(
        read_user_references,
        runtime.store,
        "user-ref-job",
        declare_user_references(items),
        max_image_pixels=bound,
    )
    if accepted:
        assert tuple(item.sha256 for item in read()) == (items[0].sha256,)
    else:
        with pytest.raises(UserReferenceError) as caught:
            read()
        assert caught.value.code == USER_REFERENCES_UNAVAILABLE


def test_reading_without_artifacts_for_a_declaration_refuses(project_tmp: Any) -> None:
    runtime = composed_runtime(project_tmp)
    items = (png_with((9, 9, 9)),)
    submit(runtime, items)
    with pytest.raises(UserReferenceError) as caught:
        read_user_references(
            runtime.store,
            "user-ref-job",
            declare_user_references(items),
            max_image_pixels=1_000_000,
        )
    assert caught.value.code == USER_REFERENCES_UNAVAILABLE


def test_the_runtime_refuses_references_over_the_request_byte_bound(project_tmp: Any) -> None:
    runtime = composed_runtime(project_tmp)
    items = (png_with((9, 9, 9)),)
    submit(runtime, items)
    object.__setattr__(runtime._settings, "max_request_bytes", len(items[0].data) - 1)
    with pytest.raises(ValueError, match="byte bound"):
        runtime.store_user_references("user-ref-job", items)


def test_the_runtime_refuses_a_media_type_its_bytes_do_not_have(project_tmp: Any) -> None:
    runtime = composed_runtime(project_tmp)
    item = png_with((9, 9, 9))
    wrong = UserSuppliedReference(
        sha256=item.sha256, media_type="image/jpeg", subject=item.subject, data=item.data
    )
    submit(runtime, (item,))
    with pytest.raises(ValueError, match="media type"):
        runtime.store_user_references("user-ref-job", (wrong,))


# --- generation-flow (optional) references: decision 497, bound to the whole job ----------------


def optional(*items: UserSuppliedReference) -> tuple[UserSuppliedReference, ...]:
    return tuple(replace(item, required=False) for item in items)


def test_an_optional_set_declares_its_mode_and_a_required_one_declares_none() -> None:
    items = (user_reference(1), user_reference(2))
    assert USER_REFERENCE_MODE_KEY not in declare_user_references(items)
    declared = declare_user_references(optional(*items))
    assert declared[USER_REFERENCE_MODE_KEY] == "optional"
    # A set is all one mode: a mixed one cannot be declared.
    with pytest.raises(UserReferenceError) as mixed:
        declare_user_references((items[0], *optional(items[1])))
    assert mixed.value.code == USER_REFERENCES_UNAVAILABLE


def test_the_mode_is_read_back_from_the_bound_metadata(project_tmp: Any) -> None:
    runtime = composed_runtime(project_tmp)
    items = optional(png_with((9, 9, 9)), png_with((200, 10, 10)))
    submit(runtime, items)
    runtime.store_user_references("user-ref-job", items)
    loaded = assets(runtime).user_references
    assert loaded == items and [item.required for item in loaded] == [False, False]


@pytest.mark.parametrize(
    "metadata",
    [
        {USER_REFERENCE_MODE_KEY: "optional"},
        {USER_REFERENCE_MODE_KEY: "required"},
        {USER_REFERENCE_MODE_KEY: ["optional"]},
    ],
    ids=["mode-without-references", "unknown-mode", "unhashable-mode"],
)
def test_a_malformed_mode_is_refused_by_name(project_tmp: Any, metadata: dict[str, Any]) -> None:
    runtime = composed_runtime(project_tmp)
    with pytest.raises(UserReferenceError) as caught:
        read_user_references(runtime.store, "user-ref-job", metadata, max_image_pixels=1_000_000)
    assert caught.value.code == USER_REFERENCES_UNAVAILABLE


@pytest.mark.parametrize(
    ("references", "capabilities", "reason"),
    [
        (optional(user_reference(1)), NONE_CAPABILITIES, USER_NOT_SENT_NO_REFERENCE_SUPPORT),
        (
            optional(*(user_reference(seed) for seed in range(1, 6))),
            MULTIPLE,
            USER_NOT_SENT_OVER_EDITOR_LIMIT,
        ),
        (optional(*(user_reference(seed) for seed in range(1, 5))), MULTIPLE, None),
        (optional(user_reference(1)), MULTIPLE, None),
        ((user_reference(1),), NONE_CAPABILITIES, None),
        ((), NONE_CAPABILITIES, None),
    ],
    ids=["no-capability", "over-the-editor-limit", "at-the-limit", "taken", "required", "none"],
)
def test_only_an_optional_set_the_editor_cannot_take_is_left_out(
    references: tuple[UserSuppliedReference, ...], capabilities: Any, reason: str | None
) -> None:
    assert unsent_reason(references, capabilities) == reason


def test_leaving_references_out_is_recorded_on_the_job_and_read_back(project_tmp: Any) -> None:
    runtime = composed_runtime(project_tmp)
    items = optional(png_with((9, 9, 9)))
    submit(runtime, items)
    assert stored_unsent_reason(runtime.store, "user-ref-job") is None
    registry = SimpleNamespace(store=runtime.store)
    taken = sendable_user_references(registry, "user-ref-job", items, MULTIPLE)
    assert taken == items and stored_unsent_reason(runtime.store, "user-ref-job") is None
    left = sendable_user_references(registry, "user-ref-job", items, NONE_CAPABILITIES)
    assert left == ()
    assert stored_unsent_reason(runtime.store, "user-ref-job") == USER_NOT_SENT_NO_REFERENCE_SUPPORT
    # A second route attempt writes the same content-addressed record: still one reason.
    sendable_user_references(registry, "user-ref-job", items, NONE_CAPABILITIES)
    assert stored_unsent_reason(runtime.store, "user-ref-job") == USER_NOT_SENT_NO_REFERENCE_SUPPORT


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b'{"reason": ["x"]}',
        b'{"reason": "invented"}',
        b'{"reason":' + b"[" * 65 + b"]" * 65 + b"}",
        # A valid record padded past the byte cap would read as its reason without the cap.
        b'{"reason":"'
        + USER_NOT_SENT_NO_REFERENCE_SUPPORT.encode("ascii")
        + b'"}'
        + b" " * MAX_DISPOSITION_BYTES,
    ],
    ids=["not-json", "reason-not-text", "unknown-reason", "too-deep", "over-the-byte-cap"],
)
def test_an_unreadable_or_unknown_record_never_reads_as_sent(project_tmp: Any, body: bytes) -> None:
    runtime = composed_runtime(project_tmp)
    submit(runtime, ())
    runtime.store.add_artifact(
        "user-ref-job", CorrectionArtifactKind.USER_REFERENCE_DISPOSITION, "application/json", body
    )
    assert stored_unsent_reason(runtime.store, "user-ref-job") == USER_NOT_SENT_UNREADABLE
