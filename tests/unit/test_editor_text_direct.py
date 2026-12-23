"""``correction.editor_text.form: direct``: the user's sentence leads the editor text.

The assembler, the compilers, the counters and the binding checks are real; the plans, the images
and the segmentation replies are labelled doubles. Decision 1064 gives the rulings under test.
"""

from __future__ import annotations

import hashlib
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.correction_pipeline import _request_binding_problem
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.edit_compiler import compile_edit_instruction
from image_correction.editor_contracts import (
    MAX_TRANSPORT_PROMPT,
    EditRequest,
    MaskTransport,
    ReferenceSupport,
)
from image_correction.editor_projection import EditorTextPlan, direct_sentence
from image_correction.evaluation_replay import ReviewedPlanReplay, canonical_plan_sha256
from image_correction.flux_correction_prompt import compile_flux_correction_instruction
from image_correction.flux_prompt_preflight import compile_flux_plan_prompt
from image_correction.openai_images_editor import compile_images_edit_instruction
from image_correction.prompt_budget import PromptBudgetRoute
from image_correction.reference_prompt_compiler import (
    FLUX_DIRECT_PROMPT_ID,
    GEMINI_DIRECT_PROMPT_ID,
    QWEN_DIRECT_PROMPT_ID,
    compile_gemini_instruction,
)
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    decode_reviewed_execution_authorization,
    encode_reviewed_execution_authorization,
)
from image_correction.support_assembly import (
    SupportAssemblyRequest,
    SupportStatus,
    assemble_correction_pipeline_input,
)
from tests.unit.prompt_token_fakes import fake_counter
from tests.unit.test_correction_production import _qwen_double
from tests.unit.test_reviewed_authorizations import _stored_review_probe
from tests.unit.test_support_assembly import (
    PROMPT,
    SamExecutor,
    _approved,
    _capabilities,
    _mask,
    _request,
)
from tests.unit.test_user_supplied_references import user_reference

GUIDED = _capabilities(MaskTransport.VISUAL_HINT, ReferenceSupport.MULTIPLE)
NATIVE = _capabilities(MaskTransport.NATIVE_MASK, ReferenceSupport.MULTIPLE)
INSTRUCTION_ONLY = _capabilities(MaskTransport.NONE)
# Sentences no part of the code may read, repair, translate or expand.
SENTENCES = [
    "Change the scarf in image 2 to <image3> blue, keep {CANVAS} and {{USER}} %s",
    "  Đổi khăn quàng sang màu xanh,\n\tgiữ nguyên áo dài.  ",
    "Cambia la bufanda roja por una azul",
    "把围巾换成蓝色 🧣",
    "Cafe\u0301 sign: remove it\r\n",
]


def direct_support(
    sentence: str = PROMPT,
    *,
    carried: EditorTextPlan | None = None,
    edit_job: str | None = "edit-v1",
    images: tuple[Any, ...] = (),
    capabilities: Any = GUIDED,
) -> SupportAssemblyRequest:
    """A support request of an edit job whose bound prompt is ``sentence``."""

    base = _request(capabilities=capabilities)
    plan = base.reviewed_plan.plan.model_copy(update={"edit_job": edit_job})
    digest = canonical_plan_sha256(plan)
    provenance = base.reviewed_plan.provenance.model_copy(
        update={
            "plan_sha256": digest,
            "prompt_sha256": hashlib.sha256(sentence.encode("utf-8")).hexdigest(),
        }
    )
    assert base.evidence is not None
    return replace(
        base,
        reviewed_plan=ReviewedPlanReplay(plan=plan, provenance=provenance),
        evidence=replace(base.evidence, plan_sha256=digest),
        user_references=images or None,
        editor_text=carried
        or EditorTextPlan(
            sentence=sentence, user_image_ids=tuple(item.reference_id for item in images)
        ),
    )


def assemble(support: SupportAssemblyRequest) -> Any:
    executor = SamExecutor((_mask((1, 1, 7, 7)),))
    return assemble_correction_pipeline_input(
        _approved(support, executor),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )


def edit_request(support: SupportAssemblyRequest) -> EditRequest:
    work = assemble(support)
    assert work.edit_request is not None, work.support_reason_code
    assert _request_binding_problem(work, work.edit_request) is None
    return work.edit_request


def compiled(request: EditRequest, route: str) -> Any:
    if route == "gemini":
        return compile_gemini_instruction(request)
    return compile_images_edit_instruction(
        request,
        projection=route,
        reference_tag_style="qwen_angle" if route.startswith("qwen") else None,
    )


# ---------------------------------------------------------------------------- the sent text


@pytest.mark.parametrize("sentence", SENTENCES)
@pytest.mark.parametrize(
    ("route", "prompt_id"),
    [
        ("flux_reference_compact_v2", FLUX_DIRECT_PROMPT_ID),
        ("qwen_image_indexed_v1", QWEN_DIRECT_PROMPT_ID),
        ("gemini", GEMINI_DIRECT_PROMPT_ID),
    ],
)
def test_the_text_starts_with_the_users_sentence_byte_for_byte(
    sentence: str, route: str, prompt_id: str
) -> None:
    """Also ruling 4: a sentence in another language is sent as written."""

    capabilities = GUIDED if route == "gemini" else NATIVE
    request = edit_request(direct_support(sentence, capabilities=capabilities))
    assert request.user_sentence == sentence and request.rewritten_intent is None
    result = compiled(request, route)
    assert result.prompt_id == prompt_id
    assert result.text.encode("utf-8").startswith(sentence.encode("utf-8") + b"\n")
    owned = result.text[len(sentence) + 1 :]
    # The plan's own wording of the edit and of its keep goals is not sent a second time.
    assert "Apply only the reviewed correction." not in owned
    assert "Everything outside approved support." not in owned
    assert "Keep everything else in " in owned
    assert result.sha256 == hashlib.sha256(result.text.encode("utf-8")).hexdigest()


def test_a_scene_job_sends_only_the_fixes() -> None:
    """Ruling 1: a generate-then-edit plan carries no edit marker, so its prompt stays home."""

    request = edit_request(direct_support(edit_job=None, capabilities=NATIVE))
    assert request.user_sentence is None
    text = compiled(request, "flux_reference_compact_v2").text
    assert PROMPT not in text.splitlines()
    assert "Apply only the reviewed correction." in text


def test_the_users_images_keep_their_numbers_and_the_mask_picture_goes_last() -> None:
    """Ruling 2."""

    images = (user_reference(1, "red coat"), user_reference(2, "blue hat"))
    sentence = "Put image 3 on the person who wears image 2"
    request = edit_request(direct_support(sentence, images=images))
    result = compiled(request, "gemini")
    lines = result.text.splitlines()
    assert lines[0] == sentence and lines[1] == "Image 1 is the image to edit."
    coat = next(index for index, line in enumerate(lines) if "red coat" in line)
    hat = next(index for index, line in enumerate(lines) if "blue hat" in line)
    guide = next(index for index, line in enumerate(lines[1:], 1) if "mage 4" in line)
    assert "mage 2" in lines[coat] and "mage 3" in lines[hat]
    assert coat < hat < guide
    sent = [item.descriptor.sha256 for item in result.images]
    assert request.region_guide is not None
    assert sent == [
        request.source.descriptor.sha256,
        images[0].sha256,
        images[1].sha256,
        request.region_guide.image.descriptor.sha256,
    ]


def test_a_users_image_that_is_not_sent_in_place_withholds_the_sentence() -> None:
    images = (user_reference(1, "red coat"), user_reference(2, "blue hat"))
    ids = tuple(item.reference_id for item in images)
    plan = direct_support().reviewed_plan.plan
    text = EditorTextPlan(sentence=PROMPT, user_image_ids=ids)

    def sentence(sent: tuple[str, ...] | None) -> str | None:
        return direct_sentence(text, plan, whole_plan=True, sent_reference_ids=sent)

    assert sentence((*ids, "plan-reference")) == PROMPT
    for wrong in ((), ids[:1], ids[::-1], ("plan-reference", *ids)):
        assert sentence(wrong) is None
    # The same through the assembler: the job declares two images and the route sends none.
    support = direct_support(carried=text)
    assert edit_request(support).user_sentence is None


def test_a_partial_permission_sends_only_the_allowed_part() -> None:
    """Ruling 3: the whole sentence is withheld whenever the plan leaves part of it out."""

    support = direct_support()
    plan = support.reviewed_plan.plan
    text = support.editor_text
    assert direct_sentence(text, plan, whole_plan=True, sent_reference_ids=()) == PROMPT
    # A dropped edit, a reference pass and an edit round all arrive as ``whole_plan=False``.
    assert direct_sentence(text, plan, whole_plan=False, sent_reference_ids=()) is None
    # A second unmet requirement that no edit serves was refused by the permission gate.
    refused = plan.requirements[0].model_copy(update={"id": "q2", "text": "Remove the hat."})
    partial = plan.model_copy(update={"requirements": (*plan.requirements, refused)})
    assert direct_sentence(text, partial, whole_plan=True, sent_reference_ids=()) is None

    digest = canonical_plan_sha256(partial)
    assert support.evidence is not None
    support = replace(
        support,
        capabilities=NATIVE,
        reviewed_plan=ReviewedPlanReplay(
            plan=partial,
            provenance=support.reviewed_plan.provenance.model_copy(update={"plan_sha256": digest}),
        ),
        evidence=replace(support.evidence, plan_sha256=digest),
    )
    request = edit_request(support)
    assert request.user_sentence is None
    sent = compiled(request, "flux_reference_compact_v2").text
    assert "Apply only the reviewed correction." in sent


# ------------------------------------------------------------------------------- refusals


@pytest.mark.parametrize(
    ("bound", "carried", "status", "code"),
    [
        (PROMPT, "Fix item ", SupportStatus.NEEDS_REVIEW, "editor_user_sentence_mismatch"),
        ("Café", "Cafe\u0301", SupportStatus.NEEDS_REVIEW, "editor_user_sentence_mismatch"),
        ("a\x00b", "a\x00b", SupportStatus.NEEDS_REVIEW, "editor_user_sentence_invalid"),
        (" \n", " \n", SupportStatus.NEEDS_REVIEW, "editor_user_sentence_invalid"),
        (
            "x" * (MAX_TRANSPORT_PROMPT + 1),
            "x" * (MAX_TRANSPORT_PROMPT + 1),
            SupportStatus.UNSUPPORTED,
            "editor_user_sentence_too_long",
        ),
    ],
    ids=["other-words", "other-normal-form", "nul", "blank", "too-long"],
)
def test_a_wrong_or_unsendable_sentence_is_refused_by_name(
    bound: str, carried: str, status: SupportStatus, code: str
) -> None:
    support = direct_support(bound, carried=EditorTextPlan(sentence=carried, user_image_ids=()))
    executor = SamExecutor((_mask((1, 1, 7, 7)),))
    work = assemble_correction_pipeline_input(
        support,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.edit_request is None
    assert (work.support_status, work.support_reason_code) == (status, code)
    assert executor.calls == 0


@pytest.mark.parametrize("forged", [None, "Fix item!", "Remove the item"])
def test_the_pipeline_refuses_a_request_whose_sentence_changed(forged: str | None) -> None:
    work = assemble(direct_support())
    assert work.edit_request is not None
    request = work.edit_request.model_copy(update={"user_sentence": forged})
    assert _request_binding_problem(work, request) == "edit_request_user_sentence_mismatch"


def test_the_pipeline_refuses_a_sentence_the_job_did_not_carry() -> None:
    support = direct_support(carried=EditorTextPlan(sentence=None, user_image_ids=()))
    for candidate in (support, replace(support, editor_text=None)):
        work = assemble(candidate)
        assert work.edit_request is not None and work.edit_request.user_sentence is None
        request = work.edit_request.model_copy(update={"user_sentence": PROMPT})
        assert _request_binding_problem(work, request) == "edit_request_user_sentence_mismatch"


def test_a_text_over_the_editor_limit_is_refused_and_never_cut() -> None:
    support = direct_support()
    plan = support.reviewed_plan.plan
    counted = compile_flux_plan_prompt(
        plan,
        projection="flux_reference_compact_v2",
        mask_transport=MaskTransport.NATIVE_MASK,
        editor_text=support.editor_text,
    )
    # The counted text is the sent text.
    sent = compiled(
        edit_request(replace(support, capabilities=NATIVE)), "flux_reference_compact_v2"
    )
    assert counted == sent.text and counted.startswith(PROMPT + "\n")
    needed = fake_counter(limit=1).count(counted)

    def finding(*, tokens: int, characters: int) -> Any:
        counter = fake_counter(limit=tokens)
        route = PromptBudgetRoute(
            route_id="flux-double",
            model_family=counter.model_family,
            counter=counter,
            projection="flux_reference_compact_v2",
            mask_transport=MaskTransport.NATIVE_MASK,
            max_prompt_characters=characters,
            max_reference_images=0,
            size_multiple=8,
            max_resolution=None,
            reference_tag_style=None,
        )
        return counter.preflight(
            route,
            plan,
            source_size=(8, 8),
            references=None,
            support_request=None,
            rewritten_intent=None,
            glossary=None,
            editor_text=support.editor_text,
        )

    assert finding(tokens=needed, characters=len(counted)) is None
    tokens = finding(tokens=needed - 1, characters=len(counted))
    assert (tokens.outcome, tokens.code) == ("tokens_exceeded", "prompt_too_long")
    characters = finding(tokens=needed, characters=len(counted) - 1)
    assert (characters.outcome, characters.code) == ("characters_exceeded", "prompt_too_long")


@pytest.mark.parametrize(
    ("projection", "style"),
    [("flux_reference_compact_v2", None), ("qwen_image_indexed_v1", "qwen_angle")],
)
@pytest.mark.parametrize(("limit", "sends_the_images"), [(0, False), (1, False), (2, True)])
def test_the_preflight_counts_the_checklist_when_the_users_images_are_left_out(
    monkeypatch: pytest.MonkeyPatch,
    projection: str,
    style: str | None,
    limit: int,
    sends_the_images: bool,
) -> None:
    """A route that cannot take every user image sends none of them, and then the checklist."""

    from image_correction import flux_prompt_preflight as preflight_module

    images = (user_reference(1, "red coat"), user_reference(2, "blue hat"))
    support = direct_support(images=images)
    counter: Any = _qwen_double(lambda *_args, **_kwargs: None) if style else fake_counter()
    counted: list[str] = []
    compile_plan = preflight_module.compile_flux_plan_prompt

    def recorded(*args: Any, **kwargs: Any) -> str:
        counted.append(compile_plan(*args, **kwargs))
        return counted[-1]

    monkeypatch.setattr(preflight_module, "compile_flux_plan_prompt", recorded)
    counter.preflight(
        PromptBudgetRoute(
            route_id="double",
            model_family=counter.model_family,
            counter=counter,
            projection=projection,
            mask_transport=MaskTransport.NONE,
            max_prompt_characters=16_384,
            max_reference_images=limit,
            size_multiple=8,
            max_resolution=None,
            reference_tag_style=style,
        ),
        support.reviewed_plan.plan,
        source_size=(8, 8),
        references=None,
        support_request=None,
        rewritten_intent=None,
        glossary=None,
        editor_text=support.editor_text,
    )

    # What the route sends once the images are left out: the assembler's own checklist.
    left_out = compiled(
        edit_request(replace(support, user_references=None, capabilities=INSTRUCTION_ONLY)),
        projection,
    ).text
    assert not left_out.startswith(PROMPT)
    (text,) = counted
    assert text.startswith(PROMPT + "\n") if sends_the_images else text == left_out


def test_a_renderer_without_a_direct_form_refuses_a_carried_sentence() -> None:
    request = edit_request(direct_support(capabilities=NATIVE))
    for compile_text in (compile_edit_instruction, compile_flux_correction_instruction):
        with pytest.raises(ValueError, match="direct"):
            compile_text(request)


def test_the_request_field_is_exclusive_validated_and_absent_from_old_dumps() -> None:
    request = edit_request(direct_support(capabilities=NATIVE))
    values = {name: getattr(request, name) for name in EditRequest.model_fields}
    assert EditRequest(**values) == request
    for update in ({"transport_prompt": "Other text"}, {"user_sentence": " "}):
        with pytest.raises(ValueError):
            EditRequest(**{**values, **update})
    plain = EditRequest(**{**values, "user_sentence": None})
    assert "user_sentence" not in plain.model_dump()
    assert request.model_dump()["user_sentence"] == PROMPT


# --------------------------------------------------------------------- the stored authorization


def test_a_stored_authorization_keeps_its_bytes_without_the_plan_and_round_trips_with_it() -> None:
    _, _, authorization, _ = _stored_review_probe()
    baseline = encode_reviewed_execution_authorization(authorization)
    assert b"editor_text" not in baseline
    text = EditorTextPlan(sentence=PROMPT, user_image_ids=("user-ref-1",))
    updated = replace(
        authorization, support_request=replace(authorization.support_request, editor_text=text)
    )
    encoded = encode_reviewed_execution_authorization(updated)
    assert encoded != baseline
    assert decode_reviewed_execution_authorization(encoded).support_request.editor_text == text


def test_a_registry_without_the_profile_admits_only_the_plain_checklist() -> None:
    _, registry, authorization, _ = _stored_review_probe()
    binding = {"request": SimpleNamespace(original_prompt=PROMPT, upstream_metadata={})}
    registry._validate_editor_text(authorization, binding)
    text = EditorTextPlan(sentence=None, user_image_ids=())
    forged = replace(
        authorization, support_request=replace(authorization.support_request, editor_text=text)
    )
    with pytest.raises(ReviewedAuthorizationError, match="configuration is unavailable"):
        registry._validate_editor_text(forged, binding)


def test_the_registry_rebuilds_the_plan_and_refuses_any_other_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction import reviewed_authorizations as module

    _, registry, _, _ = _stored_review_probe()

    class Resolved:
        """Labelled double of the resolved profile: only its editor text settings are read."""

        settings = SimpleNamespace(
            correction=SimpleNamespace(
                editor_text=SimpleNamespace(form="direct", exclude_changed_from_keep=True)
            ),
            route_has_direct_editor_text=lambda service_id: service_id == "sdxl",
        )

    monkeypatch.setattr(module, "ResolvedRuntimeSettings", Resolved)
    monkeypatch.setattr(registry, "_resolved", Resolved())
    support = direct_support()
    binding = {"request": SimpleNamespace(original_prompt=PROMPT, upstream_metadata={})}

    def check(text: EditorTextPlan | None) -> None:
        candidate = SimpleNamespace(
            service_id="sdxl", support_request=replace(support, editor_text=text)
        )
        registry._validate_editor_text(candidate, binding)

    check(EditorTextPlan(sentence=PROMPT, user_image_ids=()))
    for forged in (
        None,
        EditorTextPlan(sentence=None, user_image_ids=()),
        EditorTextPlan(sentence="Remove the item", user_image_ids=()),
        EditorTextPlan(sentence=PROMPT, user_image_ids=("user-ref-1",)),
    ):
        with pytest.raises(ReviewedAuthorizationError, match="editor text changed"):
            check(forged)
