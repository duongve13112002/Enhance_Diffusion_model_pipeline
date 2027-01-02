"""CPU tests of the compact FLUX.2 Klein reference prompt projection (R2 WP12-B2b decision 54).

R3-A1 replaces v1 with ``flux_reference_compact_v2``: image 1 is the canvas, each reference
is named by its sent position and its plan-bound subject, and every sentence is positive.

Evidence class: ``unit``. The fake tokenizer tests always run. The pinned-tokenizer test
counts tokens with the checked-out FLUX.2 Klein Qwen3 tokenizer and chat template when
its files are present locally, and is skipped otherwise; it loads no model weights.
"""

from __future__ import annotations

import hashlib
from types import SimpleNamespace
from typing import Any

import pytest
from test_flux2_editor import _PINNED_FLUX_TOKENIZER, FAKE_TEMPLATE_WORDS, FakeFluxTokenizer
from test_flux2_private_http import _asymmetric_png, _reference_capabilities
from test_images_edit_mock_contracts import request_for, route_config
from test_images_edit_qualification import _flux_capabilities, _probe, _reference_png
from test_local_editor import png
from test_openai_images_editor import edit_request

import image_correction.flux2_private_http as private_http
import image_correction.reference_prompt_compiler as compiler_module
from image_correction.contracts import ImageSize
from image_correction.edit_compiler import compile_edit_instruction
from image_correction.editor_contracts import (
    EditRequest,
    MaskTransport,
    RequirementBinding,
    RequirementDisposition,
)
from image_correction.flux2_editor import (
    require_prompts_within_encoder_limit,
)
from image_correction.flux_reference_prompt import (
    FLUX_REFERENCE_PROMPT_PROJECTION,
    compile_flux_reference_instruction,
)
from image_correction.images_edit_qualification import reference_case_request
from image_correction.local_editor import LocalEditorError
from image_correction.openai_images_editor import openai_images_capabilities_from_config
from image_correction.reference_prompt_compiler import prompt_image_indexes
from tests.support.qualification import TEST_FIXTURE_PLAN

# Test-only budget of the historical 512-token fixtures.
FIXTURE_PROMPT_LIMIT = 512
# The operator prompt of the WP12-B2 three-reference run that V06 refused at 622 tokens.
LIVE_PROMPT = "Paint the mug cobalt blue."
_IDENTIFIER_FRAGMENTS = ("reference-", "requirement-", "edit-", "region-", "preserve-", "plan-")


def _http_reference_request(count: int = 3, prompt: str = LIVE_PROMPT) -> EditRequest:
    """The private HTTP qualification's ordered-reference request (native mask)."""

    return private_http._reference_request(
        _asymmetric_png(),
        png(64, 64, color=255),
        ImageSize(width=64, height=64),
        SimpleNamespace(capabilities=_reference_capabilities()),  # type: ignore[arg-type]
        prompt=prompt,
        seed=7,
        count=count,
        fixture_plan=TEST_FIXTURE_PLAN,
    )


def _served_reference_request(count: int = 3, prompt: str = LIVE_PROMPT) -> EditRequest:
    """The served qualification's reference case (native mask, ``count`` references)."""

    colors = ((10, 200, 30), (30, 10, 200), (200, 30, 10))
    probe = _probe(
        "http://127.0.0.1:1",
        model="flux.2-klein-4b",
        strength=None,
        prompt=prompt,
        references=tuple(_reference_png(color) for color in colors[:count]),
        served_reference_limit=count,
        reference_prompt_projection=FLUX_REFERENCE_PROMPT_PROJECTION,
    )
    return reference_case_request(probe, _flux_capabilities(count))


def _instruction_only_request() -> EditRequest:
    """A vLLM-Omni-shaped request: three references and no mask."""

    config = route_config("vllm_omni", "http://127.0.0.1:9/v1")
    return request_for(openai_images_capabilities_from_config(config), references=3)


def _with_requirement_text(request: EditRequest, text: str) -> EditRequest:
    payload = request.model_dump(mode="python")
    payload["requirements"] = tuple(
        RequirementBinding.model_validate({**item, "text": text})
        if item["disposition"] is not RequirementDisposition.PROTECT
        else RequirementBinding.model_validate(item)
        for item in payload["requirements"]
    )
    payload["transport_prompt"] = None
    return EditRequest.model_validate(payload)


def test_projection_renders_every_binding_in_reference_order() -> None:
    request = _http_reference_request()
    text = compile_flux_reference_instruction(request)
    lines = text.splitlines()
    assert lines[0] == "Edit image 1. It is the canvas; change only what is listed."
    # This private HTTP fixture sends a full white mask.
    assert "The native mask marks the only area that may change." not in lines
    assert lines[-1] == "Return one edited image showing the full scene of image 1."
    # Every required outcome, change and kept item is rendered verbatim.
    for item in request.requirements:
        assert item.text in text
    for item in request.preservation:
        assert item.text in text
    for number, edit in enumerate(request.edits, start=1):
        assert edit.change_instruction in text
        change_line = next(line for line in lines if line.startswith(f"{number}. "))
        for requirement_id in edit.requirement_ids:
            requirement = next(
                item for item in request.requirements if item.requirement_id == requirement_id
            )
            suffix = "" if requirement.mandatory else " (optional)"
            assert f"For: {requirement.text}{suffix}" in change_line
    for region in request.regions:
        assert region.description in text
    # References follow the canvas as images 2, 3 and 4, in request order, each named
    # by its bound subject; the change line uses each one by the same position.
    rendered = [line for line in lines if line.startswith("Image ")]
    assert [line.split(" ", 2)[1] for line in rendered] == ["2", "3", "4"]
    uses = []
    for index, (line, reference) in enumerate(
        zip(rendered, request.references, strict=True), start=2
    ):
        assert line == (
            f"Image {index} shows the {reference.subject}. Use it as an illustration; "
            "take only its color, lighting and material."
        )
        assert reference.allowed_transfers == ("color", "lighting", "material")
        uses.append(f"the {reference.subject} from image {index}")
    assert f"Use {uses[0]}, {uses[1]} and {uses[2]}." in text
    assert set(prompt_image_indexes(text)) == {1, 2, 3, 4}
    # v2 restates no reference appearance and states no prohibition.
    for reference in request.references:
        assert reference.role_description not in text
    assert "never" not in text.casefold() and "do not" not in text.casefold()
    # No opaque identifier or digest reaches the text encoder.
    for fragment in _IDENTIFIER_FRAGMENTS:
        assert fragment not in text
    assert request.plan_sha256 not in text
    assert request.source.descriptor.sha256 not in text


def test_projection_is_deterministic_and_leaves_v06_unchanged() -> None:
    request = _http_reference_request()
    v06 = compile_edit_instruction(request).text
    compact = compile_flux_reference_instruction(request)
    assert compile_flux_reference_instruction(request) == compact
    assert compile_edit_instruction(request).text == v06
    assert compact != v06 and len(compact) < len(v06)
    # The HTTP qualification sends exactly this projection as its transport prompt.
    assert request.transport_prompt == compact
    assert FLUX_REFERENCE_PROMPT_PROJECTION == "flux_reference_compact_v2"


def test_projection_marks_optional_items_and_region_support() -> None:
    base = edit_request()
    payload = base.model_dump(mode="python")
    payload["requirements"] = (
        {**payload["requirements"][0], "mandatory": False},
        payload["requirements"][1],
    )
    optional = EditRequest.model_validate(payload)
    text = compile_flux_reference_instruction(optional)
    assert f"- {optional.requirements[0].text} (optional)" in text
    assert f"For: {optional.requirements[0].text} (optional)" in text
    assert f"- {optional.requirements[1].text}" in text
    assert f"{optional.requirements[1].text} (optional)" not in text
    # A visible region is an "Area"; other support kinds are named.
    assert f"Area: {optional.regions[0].description}" in text
    assert compiler_module._area_label(optional.regions[0].support_kind) == "Area"


def test_instruction_only_and_reference_free_requests_are_projected() -> None:
    no_mask = _instruction_only_request()
    text = compile_flux_reference_instruction(no_mask)
    assert no_mask.selected_mask_transport is MaskTransport.NONE
    assert "native mask" not in text
    assert set(prompt_image_indexes(text)) == {1, 2, 3, 4}
    assert (
        "Use the reviewed emblem (1) from image 2, the reviewed emblem (2) from "
        "image 3 and the reviewed emblem (3) from image 4." in text
    )
    payload = no_mask.model_dump(mode="python")
    payload["references"] = ()
    payload["edits"][0]["reference_ids"] = ()
    reference_free = compile_flux_reference_instruction(EditRequest.model_validate(payload))
    # Without references the FLUX form still names the canvas, and only the canvas.
    assert set(prompt_image_indexes(reference_free)) == {1}
    assert " shows the " not in reference_free and " from image " not in reference_free


def test_projection_refuses_a_region_guide_and_an_oversized_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _http_reference_request()
    guided = SimpleNamespace(region_guide=object(), selected_mask_transport=MaskTransport.NONE)
    with pytest.raises(ValueError, match="no region-guide form"):
        compile_flux_reference_instruction(guided)  # type: ignore[arg-type]
    hinted = SimpleNamespace(region_guide=None, selected_mask_transport=MaskTransport.VISUAL_HINT)
    with pytest.raises(ValueError, match="no region-guide form"):
        compile_flux_reference_instruction(hinted)  # type: ignore[arg-type]
    size = len(compile_flux_reference_instruction(request).encode("utf-8"))
    monkeypatch.setattr(compiler_module, "_MAX_PROMPT_UTF8_BYTES", size)
    assert len(compile_flux_reference_instruction(request).encode("utf-8")) == size
    monkeypatch.setattr(compiler_module, "_MAX_PROMPT_UTF8_BYTES", size - 1)
    with pytest.raises(ValueError, match="exceeds its UTF-8 bound"):
        compile_flux_reference_instruction(request)


def test_a_long_compact_prompt_fails_closed_instead_of_truncating() -> None:
    """Fake tokenizer (one token per word): the exact count refuses, never shortens."""

    pipeline = SimpleNamespace(tokenizer=FakeFluxTokenizer())
    request = _http_reference_request()
    compact = compile_flux_reference_instruction(request)
    words = len(compact.split()) + FAKE_TEMPLATE_WORDS
    assert words <= FIXTURE_PROMPT_LIMIT
    require_prompts_within_encoder_limit(pipeline, [compact], limit=FIXTURE_PROMPT_LIMIT)
    long_text = " ".join(["cobalt"] * FIXTURE_PROMPT_LIMIT)
    inflated = compile_flux_reference_instruction(_with_requirement_text(request, long_text))
    # The whole reviewed text is kept; the projection never cuts it.
    assert long_text in inflated
    with pytest.raises(LocalEditorError) as caught:
        require_prompts_within_encoder_limit(pipeline, [inflated], limit=FIXTURE_PROMPT_LIMIT)
    assert caught.value.code == "prompt_too_long"


def _pinned_tokenizer() -> Any:
    if not (_PINNED_FLUX_TOKENIZER / "tokenizer.json").is_file():
        pytest.skip("pinned FLUX.2 Klein tokenizer files are not present locally")
    transformers = pytest.importorskip("transformers")
    return transformers.AutoTokenizer.from_pretrained(
        str(_PINNED_FLUX_TOKENIZER), local_files_only=True, trust_remote_code=False
    )


def _templated_count(tokenizer: Any, prompt: str) -> int:
    text = tokenizer.apply_chat_template(
        [{"role": "user", "content": prompt}],
        tokenize=False,
        add_generation_prompt=True,
        enable_thinking=False,
    )
    return len(tokenizer(text, truncation=False)["input_ids"])


def test_three_reference_compact_prompt_fits_the_pinned_encoder() -> None:
    """Decision 54 acceptance: three ordered references fit; V06 does not; overflow refuses."""

    tokenizer = _pinned_tokenizer()
    pipeline = SimpleNamespace(tokenizer=tokenizer)
    counts: dict[str, dict[str, int]] = {}
    for name, build in (
        ("private_http", _http_reference_request),
        ("served_case", _served_reference_request),
    ):
        request = build(3)
        compact = compile_flux_reference_instruction(request)
        v06 = compile_edit_instruction(request).text
        counts[name] = {
            "compact": _templated_count(tokenizer, compact),
            "v06": _templated_count(tokenizer, v06),
        }
        assert counts[name]["compact"] <= FIXTURE_PROMPT_LIMIT, counts
        require_prompts_within_encoder_limit(pipeline, [compact], limit=FIXTURE_PROMPT_LIMIT)
    # The V06 text of the exact private HTTP request is what WP12-B2 refused (622 tokens).
    assert counts["private_http"]["v06"] > FIXTURE_PROMPT_LIMIT, counts
    with pytest.raises(LocalEditorError) as caught:
        require_prompts_within_encoder_limit(
            pipeline,
            [compile_edit_instruction(_http_reference_request(3)).text],
            limit=FIXTURE_PROMPT_LIMIT,
        )
    assert caught.value.code == "prompt_too_long"
    # A reviewed text too long for the encoder fails closed with the exact count.
    long_text = " ".join(["cobalt"] * FIXTURE_PROMPT_LIMIT)
    inflated = compile_flux_reference_instruction(
        _with_requirement_text(_http_reference_request(3), long_text)
    )
    assert _templated_count(tokenizer, inflated) > FIXTURE_PROMPT_LIMIT
    with pytest.raises(LocalEditorError) as caught:
        require_prompts_within_encoder_limit(pipeline, [inflated], limit=FIXTURE_PROMPT_LIMIT)
    assert caught.value.code == "prompt_too_long"
    # Fewer references only shorten the compact text.
    shorter = [
        _templated_count(tokenizer, compile_flux_reference_instruction(_http_reference_request(n)))
        for n in (1, 2, 3)
    ]
    assert shorter == sorted(shorter) and shorter[-1] == counts["private_http"]["compact"]


def test_served_reference_case_prompt_binds_the_compact_projection() -> None:
    request = _served_reference_request(3)
    compact = compile_flux_reference_instruction(request)
    assert LIVE_PROMPT in compact
    assert (
        "Use the reference object (1) from image 2, the reference object (2) from "
        "image 3 and the reference object (3) from image 4." in compact
    )
    digest = hashlib.sha256(compact.encode("utf-8")).hexdigest()
    again = hashlib.sha256(
        compile_flux_reference_instruction(_served_reference_request(3)).encode("utf-8")
    ).hexdigest()
    assert digest == again
    # The digest binds the operator prompt: another prompt projects to other bytes.
    red = compile_flux_reference_instruction(_served_reference_request(3, "Paint the mug red."))
    assert hashlib.sha256(red.encode("utf-8")).hexdigest() != digest
    assert "Paint the mug red." in red and LIVE_PROMPT not in red
