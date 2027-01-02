"""An edit sent without a plan gives the editor the user's sentence once (decision 1064, slice 3).

Invariant under test: a plan-less call carries a user sentence only when the running profile asks
for the direct form on that route, and then it equals the admitted instruction byte for byte; any
other combination refuses or is the checklist of commit fbce9545, unchanged. The builder, the
compilers, the executor, the coordinator and the store are real; the editor adapter, the VLM
transport and the token counters are labelled doubles.
"""

from __future__ import annotations

import hashlib
import io
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from generation_leg_rig import FROM_GENERATION, IMPLIED, JOB, LegRig
from hypothesis import given
from hypothesis import strategies as st
from path_b_rig import PROMPT, STOP, Rig
from PIL import Image
from test_automatic_mode import disposition
from test_openai_images_correction_route import ROUTE
from test_planning_dispatch_generation_leg import first_stop, hidden_target, sent_once
from unplanned_text_cases import (
    DISPATCHES,
    FORMS,
    build,
    compiled,
    descriptor_for,
    golden_digests,
)

import image_correction.openai_images_correction_route as route_module
from image_correction import planning_dispatch as pd
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_pipeline import CorrectionPipeline, _request_binding_problem
from image_correction.editor_contracts import MAX_TEXT, EditRequest, MaskTransport
from image_correction.editor_projection import EditorTextPlan, unplanned_editor_text
from image_correction.reference_prompt_compiler import (
    FLUX_DIRECT_PROMPT_ID,
    GEMINI_DIRECT_PROMPT_ID,
    QWEN_DIRECT_PROMPT_ID,
    ReferencePromptError,
)
from tests.support.cloud_mark_scope import stated_scopes
from tests.unit.prompt_token_fakes import RESERVED_TOKENS, fake_counter
from tests.unit.test_correction_production import _qwen_double
from tests.unit.test_editor_text_direct import SENTENCES

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "tests/fixtures/unplanned_checklist_golden.json"
State = CorrectionJobState
Kind = CorrectionArtifactKind
DIRECT = {"form": "direct", "exclude_changed_from_keep": True}
# The prompt forms that have a direct form, with the prompt id each one records.
DIRECT_FORMS = {
    "flux": FLUX_DIRECT_PROMPT_ID,
    "flux-native-mask": FLUX_DIRECT_PROMPT_ID,
    "qwen-angle": QWEN_DIRECT_PROMPT_ID,
    "qwen-picture": QWEN_DIRECT_PROMPT_ID,
    "gemini": GEMINI_DIRECT_PROMPT_ID,
}


def leading(descriptor: pd.UnplannedEditDispatch, **changes: Any) -> EditorTextPlan:
    """The record a direct profile derives for this dispatch."""

    values = {
        "sentence": descriptor.instruction,
        "user_image_ids": tuple(
            pd.user_reference_id(item.sha256) for item in descriptor.references
        ),
        **changes,
    }
    return EditorTextPlan(**values)


def direct(dispatch: str, transport: MaskTransport, sentence: str | None = None) -> EditRequest:
    descriptor = (
        descriptor_for(dispatch) if sentence is None else descriptor_for(dispatch, sentence)
    )
    return build(descriptor, transport, editor_text=leading(descriptor))


# ------------------------------------------------------------------- the checklist is unchanged


def test_the_checklist_text_and_every_request_hash_equal_the_commit_before() -> None:
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))["digests"]
    assert set(golden["dispatch"]) == set(DISPATCHES) and set(golden["form"]) == set(FORMS)
    for record in (None, EditorTextPlan(sentence=None, user_image_ids=())):

        def make(*args: Any, record: Any = record, **kwargs: Any) -> EditRequest:
            return build(*args, editor_text=record, **kwargs)

        assert golden_digests(make) == golden


def test_the_profile_alone_selects_the_form() -> None:
    profile = "configs/external-sglang-qwen-image-2-1.example.yaml"
    settings = load_runtime_settings(profile, ROOT).settings
    assert settings.correction is not None
    route = settings.correction.candidate_policy.route_chain[0]
    payload = settings.model_dump(mode="python")

    def derived(service_id: str = route, **changes: Any) -> EditorTextPlan | None:
        payload["correction"]["editor_text"] = {
            "form": "checklist",
            "exclude_changed_from_keep": False,
            **changes,
        }
        return unplanned_editor_text(
            RuntimeSettings.model_validate(payload),
            service_id=service_id,
            instruction=PROMPT,
            reference_ids=("user-ref-1",),
        )

    assert derived() is None
    assert derived(exclude_changed_from_keep=True) is None
    assert derived(**DIRECT) == EditorTextPlan(sentence=PROMPT, user_image_ids=("user-ref-1",))
    assert derived("no-such-route", **DIRECT) is None


# ---------------------------------------------------------------------------- the direct text


@pytest.mark.parametrize("form", sorted(DIRECT_FORMS))
@pytest.mark.parametrize("dispatch", sorted(DISPATCHES))
@pytest.mark.parametrize("sentence", SENTENCES)
def test_every_dispatch_sends_the_sentence_once_and_first(
    dispatch: str, form: str, sentence: str
) -> None:
    transport = FORMS[form][2]
    if transport is MaskTransport.NONE and DISPATCHES[dispatch].get("user_mask"):
        with pytest.raises(ValueError, match="user mask cannot be sent"):
            direct(dispatch, transport, sentence)
        return
    request = direct(dispatch, transport, sentence)
    result = compiled(request, form)
    assert result.prompt_id == DIRECT_FORMS[form]
    assert result.text.encode("utf-8").startswith(sentence.encode("utf-8") + b"\n")
    owned = result.text[len(sentence) + 1 :]
    assert sentence not in owned and sentence.strip() not in owned
    # None of the checklist's headings or region words, and one blanket keep line.
    for word in ("Required outcomes", "Changes:", "For:", "Area", "Keep the pose", "the user"):
        assert word not in owned
    assert owned.count("Keep everything else in ") == 1
    # The obligations are the checklist's: only the text differs.
    assert request.user_sentence == sentence
    plain = build(descriptor_for(dispatch, sentence), transport, editor_text=None)
    assert request.model_copy(update={"user_sentence": None}) == plain


@given(sentence=st.text(min_size=1, max_size=200).filter(lambda item: item.strip() != ""))
def test_property_any_sentence_is_sent_whole_or_refused(sentence: str) -> None:
    if "\x00" in sentence:
        with pytest.raises(ValueError, match="sendable instruction"):
            direct("global_edit", MaskTransport.NONE, sentence)
        return
    text = compiled(direct("global_edit", MaskTransport.NONE, sentence), "flux").text
    assert text == (
        f"{sentence}\nKeep everything else in the image unchanged.\n"
        "Return one edited image showing the full scene."
    )


def test_the_whole_text_of_each_image_set() -> None:
    sentence = "In the marked region of image 1 change to the coat of image 2"
    masked = compiled(direct("user_mask", MaskTransport.NATIVE_MASK, sentence), "flux-native-mask")
    assert masked.text.splitlines() == [
        sentence,
        "The native mask marks the only area that may change.",
        "Keep everything else in the image unchanged.",
        "Return one edited image showing the full scene.",
    ]
    plain = compiled(direct("implied_whole_image_scope", MaskTransport.NONE, sentence), "flux")
    assert plain.text.splitlines() == [
        sentence,
        "Image 1 is the image to edit.",
        "Image 2 shows the red coat. Use it as an illustration.",
        "Image 3 shows the blue hat. Use it as an illustration.",
        "Keep everything else in image 1 unchanged.",
        "Return one edited image showing the full scene of image 1.",
    ]


# ------------------------------------------------------------------------- the mask picture


@pytest.mark.parametrize(
    ("form", "tag"),
    [("flux", "{}mage {}"), ("qwen-angle", "<image{1}>"), ("qwen-picture", "Picture {1}")],
)
@pytest.mark.parametrize(
    ("dispatch", "number"), [("user_mask", 2), ("implied_whole_image_scope", 4)]
)
def test_a_mask_picture_is_the_last_image_and_has_one_role_line(
    form: str, tag: str, dispatch: str, number: int
) -> None:
    """Decision 1064, ruling 2: the user's images keep their numbers, the mask picture is last."""

    request = direct(dispatch, MaskTransport.VISUAL_HINT)
    result = compiled(request, form)
    line = (
        f"{tag.format('I', number)} is a mask picture, not content to copy: its white region "
        f"marks the area of {tag.format('i', 1)} to change and its black region marks the area "
        "to keep."
    )
    assert result.text.splitlines().count(line) == 1 and "native mask" not in result.text
    assert request.region_guide is not None
    assert len(result.images) == number
    assert result.images[-1].descriptor == request.region_guide.image.descriptor
    # The same prompt form without a mask picture hashes another template.
    other = compiled(direct("implied_whole_image_scope", MaskTransport.NONE), form)
    assert other.prompt_id == result.prompt_id
    assert other.template_sha256 != result.template_sha256
    assert "mask picture" not in other.text


def test_the_mask_picture_is_drawn_as_its_line_says() -> None:
    request = direct("user_mask", MaskTransport.VISUAL_HINT)
    assert request.region_guide is not None
    with Image.open(io.BytesIO(request.region_guide.image.data)) as picture:
        # ``MASK`` of the cases marks the left half as the region to change.
        assert [picture.getpixel((x, 0)) for x in range(4)] == [255, 255, 0, 0]


@pytest.mark.parametrize("form", sorted(DIRECT_FORMS))
def test_a_mask_picture_and_its_transport_must_agree(form: str) -> None:
    guided = direct("user_mask", MaskTransport.VISUAL_HINT)
    plain = direct("global_edit", MaskTransport.NONE)
    for broken in (
        guided.model_copy(update={"region_guide": None}),
        plain.model_copy(update={"region_guide": guided.region_guide}),
    ):
        with pytest.raises(ReferencePromptError) as caught:
            compiled(broken, form)
        assert caught.value.code == "prompt_mask_transport_unsupported"


# --------------------------------------------------------------------------------- the binding


@pytest.mark.parametrize(
    ("instruction", "changes", "match"),
    [
        ("Café", {"sentence": "Cafe\u0301"}, "sendable instruction"),
        ("two hats", {"sentence": "two hats "}, "sendable instruction"),
        ("do not touch it", {"sentence": "touch it"}, "sendable instruction"),
        ("a\x00b", {}, "sendable instruction"),
        ("hat", {"user_image_ids": ()}, "other user images"),
        ("hat", {"user_image_ids": "reversed"}, "other user images"),
    ],
)
def test_the_builder_refuses_another_sentence_or_other_images(
    instruction: str, changes: dict[str, Any], match: str
) -> None:
    descriptor = descriptor_for("implied_whole_image_scope", instruction)
    record = leading(descriptor)
    if changes.get("user_image_ids") == "reversed":
        changes = {"user_image_ids": record.user_image_ids[::-1]}
    with pytest.raises(ValueError, match=match):
        build(descriptor, MaskTransport.NONE, editor_text=record.model_copy(update=changes))


def test_a_request_is_bound_only_to_the_form_the_profile_asked_for() -> None:
    descriptor = descriptor_for("user_mask")
    record = leading(descriptor)
    sentence = build(descriptor, MaskTransport.NATIVE_MASK, editor_text=record)
    checklist = build(descriptor, MaskTransport.NATIVE_MASK, editor_text=None)
    assert sentence.native_mask is not None
    support = sentence.native_mask.image.data

    def bound(request: EditRequest, text: EditorTextPlan | None) -> bool:
        return pd.unplanned_request_is_bound(
            descriptor, request, support_mask_png=support, editor_text=text
        )

    assert bound(sentence, record) and bound(checklist, None)
    assert not bound(sentence, None) and not bound(checklist, record)
    for forged in ("other words", descriptor.instruction + " "):
        assert not bound(sentence.model_copy(update={"user_sentence": forged}), record)
    # A forged record never makes a forged request bound: both must be the admitted instruction.
    twin = record.model_copy(update={"sentence": "other words"})
    assert not bound(sentence.model_copy(update={"user_sentence": "other words"}), twin)


# ------------------------------------------------------- the entries: correction API, generation


def set_form(rig: Rig, **values: Any) -> None:
    """Give the running route this ``correction.editor_text`` block, as a restart would."""

    resolved = rig.executor._resolved
    correction = resolved.settings.correction
    block = type(correction.editor_text).model_validate(values)
    rig.executor._resolved = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={"correction": correction.model_copy(update={"editor_text": block})}
        ),
    )


def masked_rig(root: Path, patch: pytest.MonkeyPatch, **options: Any) -> Rig:
    """A native-mask FLUX route whose prompt projection has a direct form."""

    rig = Rig(root, patch, reference_free=False, **options)
    assert rig.executor._config.prompt_projection == "flux_reference_compact_v2"
    set_form(rig, **DIRECT)
    return rig


def recorded_prompt(rig: Rig, job_id: str) -> dict[str, Any]:
    """The one ``editor_prompt`` record the coordinator stored for the attempt."""

    found = []
    for item in rig.store.artifacts_for_job(job_id):
        data = rig.store.read_artifact(item.artifact_id)
        if data.startswith(b"{") and b'"editor_prompt"' in data:
            found.append(json.loads(data)["editor_prompt"])
    (record,) = found
    return dict(record)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stop", "keys", "carried"),
    [
        (STOP, (), {}),
        (pd.TRIGGER_TARGET_UNOBSERVED, ("after_unobserved_target",), {}),
        (STOP, ("carry_unsent_inputs",), {"enhanced_prompt": "A scene nobody asked for."}),
    ],
    ids=["planner-stop", "unobserved-target", "unsent-inputs"],
)
async def test_a_correction_job_sends_and_records_the_same_direct_text(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    stop: str,
    keys: tuple[str, ...],
    carried: dict[str, Any],
) -> None:
    rig = masked_rig(project_tmp, monkeypatch, generation_keys=keys)
    rig.planning("direct", **carried)
    final = await rig.run(rig.settle("direct", stop))
    assert final.state is State.COMPLETED_UNVERIFIED, disposition(rig.store, "direct")
    ((request, instruction),) = rig.editor.calls
    assert instruction.text == (
        f"{PROMPT}\nThe native mask marks the only area that may change.\n"
        "Keep everything else in the image unchanged.\n"
        "Return one edited image showing the full scene."
    )
    assert request.user_sentence == PROMPT
    record = recorded_prompt(rig, "direct")
    assert (record["prompt_id"], record["text"], record["sha256"]) == (
        FLUX_DIRECT_PROMPT_ID,
        instruction.text,
        instruction.sha256,
    )
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_the_planless_path_states_its_own_cloud_mark_scope(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = masked_rig(project_tmp, monkeypatch)
    rig.planning("scope")
    stated = stated_scopes(monkeypatch, route_module)
    await rig.run(rig.settle("scope", STOP))
    (scope,) = stated
    assert scope.job_id == "scope" and scope.allow_cloud is False
    assert scope.original_prompt_sha256 == hashlib.sha256(PROMPT.encode()).hexdigest()
    # No reviewed plan vouches for a linked SOURCE here.
    assert scope.generated_source is None
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_a_generation_edit_sends_the_direct_text_with_its_images(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    keys = (FROM_GENERATION, IMPLIED, "after_unobserved_target")
    rig = LegRig(project_tmp, monkeypatch, keys=keys, replies=hidden_target)
    set_form(rig, **DIRECT)
    outcome = await rig.correct(edit_scope=None)
    assert first_stop(rig)[0] == pd.TRIGGER_TARGET_UNOBSERVED
    await sent_once(rig, outcome, "planning_dispatch_unplanned_implied")
    ((_request, instruction),) = rig.editor.calls
    assert instruction.text == (
        f"{rig.prompt}\nImage 1 is the image to edit.\n"
        "Image 2 shows the sample 1. Use it as an illustration.\n"
        "Image 3 shows the sample 2. Use it as an illustration.\n"
        + (
            "The native mask marks the only area that may change.\n"
            if rig.capabilities.mask_transport is MaskTransport.NATIVE_MASK
            else ""
        )
        + "Keep everything else in image 1 unchanged.\n"
        "Return one edited image showing the full scene of image 1."
    )
    assert recorded_prompt(rig, JOB)["text"] == instruction.text
    await rig.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("has_form", [True, False], ids=["checklist-profile", "no-direct-form"])
async def test_the_other_profile_and_the_other_route_keep_the_checklist(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, has_form: bool
) -> None:
    """A route without a direct form falls back as in slice 2; nothing is refused."""

    if has_form:
        rig = Rig(project_tmp, monkeypatch, reference_free=False)
    else:
        rig = Rig(project_tmp, monkeypatch)
        set_form(rig, **DIRECT)
        assert not rig.executor._resolved.settings.route_has_direct_editor_text(ROUTE)
    rig.planning("plain")
    final = await rig.run(rig.settle("plain"))
    assert final.state is State.COMPLETED_UNVERIFIED
    ((request, instruction),) = rig.editor.calls
    assert request.user_sentence is None and "user_sentence" not in request.model_dump()
    assert instruction.text.count(PROMPT) == 3 and not instruction.text.startswith(PROMPT)
    await rig.runtime.close()


# ----------------------------------------------------------------------------------- lifecycle


@pytest.mark.asyncio
@pytest.mark.parametrize("to_direct", [True, False])
async def test_a_restart_with_the_other_form_sends_and_records_the_running_form(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, to_direct: bool
) -> None:
    rig = masked_rig(project_tmp, monkeypatch)
    today = {"form": "checklist", "exclude_changed_from_keep": False}
    set_form(rig, **(today if to_direct else DIRECT))
    rig.planning("restart")
    queued = rig.settle("restart")
    set_form(rig, **(DIRECT if to_direct else today))
    final = await rig.run(queued)
    assert final.state is State.COMPLETED_UNVERIFIED
    ((_request, instruction),) = rig.editor.calls
    assert instruction.text.startswith(PROMPT + "\n") is to_direct
    assert recorded_prompt(rig, "restart")["text"] == instruction.text
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_a_form_that_changes_inside_an_attempt_sends_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = masked_rig(project_tmp, monkeypatch)
    real = type(rig.executor)._send

    def switched(self: Any, *args: Any) -> Any:
        set_form(rig, form="checklist", exclude_changed_from_keep=False)
        return real(self, *args)

    monkeypatch.setattr(type(rig.executor), "_send", switched)
    rig.planning("switched")
    final = await rig.run(rig.settle("switched"))
    assert final.state is State.FAILED and rig.editor.calls == []
    assert rig.artifacts("switched", Kind.DELIVERABLE) == []
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_the_pipeline_refuses_a_sentence_the_route_did_not_give(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = masked_rig(project_tmp, monkeypatch)
    seen: list[Any] = []
    real = CorrectionPipeline.run

    def capture(self: Any, work: Any, *args: Any, **kwargs: Any) -> Any:
        seen.append(work)
        return real(self, work, *args, **kwargs)

    monkeypatch.setattr(CorrectionPipeline, "run", capture)
    rig.planning("bound")
    await rig.run(rig.settle("bound"))
    (work,) = seen
    request = work.edit_request
    assert _request_binding_problem(work, request) is None
    for forged in (None, "Remove the shirt.", PROMPT + " "):
        changed = request.model_copy(update={"user_sentence": forged})
        assert _request_binding_problem(work, changed) == "edit_request_plan_mismatch"
    work._editor_text = None
    assert _request_binding_problem(work, request) == "edit_request_plan_mismatch"
    await rig.runtime.close()


# ------------------------------------------------------------------------- the counted text


@pytest.mark.asyncio
async def test_the_flux_limit_counts_the_direct_text_and_never_cuts_it(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = f"{PROMPT}\nThe native mask marks the only area that may change.\n" + (
        "Keep everything else in the image unchanged.\n"
        "Return one edited image showing the full scene."
    )
    needed = fake_counter(limit=1).count(text)
    rig = masked_rig(project_tmp, monkeypatch)
    codes: dict[str, list[str]] = {}
    for job_id, limit, form in (
        ("fits", needed, DIRECT),
        ("over", needed - 1, DIRECT),
        # The checklist repeats the sentence, so it does not fit where the direct text does.
        ("checklist", needed, {"form": "checklist", "exclude_changed_from_keep": False}),
    ):
        set_form(rig, **form)
        rig.executor._prompt_token_counter = fake_counter(limit=limit)
        rig.planning(job_id)
        settled = rig.settle(job_id)
        if settled.state is State.CANDIDATE_QUEUED:
            await rig.run(settled)
        codes[job_id] = disposition(rig.store, job_id)["reason_codes"]
    ((_request, instruction),) = rig.editor.calls
    assert instruction.text == text
    assert pd.REFUSED_PROMPT_UNFIT not in codes["fits"]
    assert pd.REFUSED_PROMPT_UNFIT in codes["over"]
    assert pd.REFUSED_PROMPT_UNFIT in codes["checklist"]
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_the_qwen_check_reads_the_direct_text(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real Qwen counter class over a labelled check: it is given the exact compiled text."""

    rig = masked_rig(project_tmp, monkeypatch)
    counted: list[str] = []
    rig.executor._config = rig.executor._config.model_copy(
        update={"prompt_projection": "qwen_image_indexed_v1", "reference_tag_style": "qwen_angle"}
    )
    rig.executor._prompt_token_counter = _qwen_double(
        lambda prompt, **_kwargs: counted.append(prompt)
    )
    rig.planning("qwen")
    final = await rig.run(rig.settle("qwen"))
    assert final.state is State.COMPLETED_UNVERIFIED
    ((_request, instruction),) = rig.editor.calls
    assert instruction.prompt_id == QWEN_DIRECT_PROMPT_ID
    # Once at admission and once right before the send.
    assert counted == [instruction.text, instruction.text]
    assert instruction.text.startswith(PROMPT + "\n")
    await rig.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "sentence",
    [f"Make it red {RESERVED_TOKENS[0]}", "x" * (MAX_TEXT + 1), "red\x00blue"],
    ids=["reserved-token", "too-long", "nul"],
)
async def test_a_sentence_that_cannot_be_sent_whole_stops_the_job_by_name(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, sentence: str
) -> None:
    rig = masked_rig(project_tmp, monkeypatch)
    rig.planning("unfit", original_prompt=sentence)
    rig.settle("unfit")
    job = rig.store.get_job("unfit")
    assert job is not None and job.state is State.FAILED
    assert pd.REFUSED_PROMPT_UNFIT in disposition(rig.store, "unfit")["reason_codes"]
    assert rig.editor.calls == [] and rig.artifacts("unfit", Kind.UNPLANNED_DISPATCH) == []
    await rig.runtime.close()
