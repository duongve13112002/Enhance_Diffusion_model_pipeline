"""A FLUX edit prompt that holds a chat control token is refused by name, as Qwen's is.

The encoder's tokenizer reads such text as control text (it can close the user turn), and the
direct editor text sends the user's sentence as written. The tokenizer is the labelled fake of
``prompt_token_fakes``; the approved files' own control list is read by
``test_generation_prompt_budget``.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from path_b_rig import PROMPT as PLANLESS_PROMPT
from path_b_rig import Rig
from prompt_token_fakes import RESERVED_TOKENS, WordTokenizer, fake_counter
from test_automatic_mode import disposition
from test_editor_text_direct import NATIVE, SENTENCES, compiled, direct_support, edit_request

from image_correction import planning_dispatch as pd
from image_correction.editor_contracts import MaskTransport
from image_correction.flux_prompt_tokens import FluxPromptTokenCounter
from image_correction.prompt_budget import PromptBudgetFinding, PromptBudgetRoute, SentEnvelope

REFUSED = PromptBudgetFinding("budget_unsupported", "prompt_reserved_token")
PLACES = ["{token}Make it blue", "Make {token}it blue", "Make it blue{token}"]


def check_sent(counter: FluxPromptTokenCounter, prompt: str, **changes: Any) -> Any:
    return counter.check_sent(
        prompt,
        **{
            "sizes": [(8, 8)],
            "max_prompt_characters": 16_384,
            "envelope": SentEnvelope(),
            **changes,
        },
    )


def preflight(counter: FluxPromptTokenCounter, sentence: str) -> Any:
    support = direct_support(sentence)
    return counter.preflight(
        PromptBudgetRoute(
            route_id="flux-double",
            model_family=counter.model_family,
            counter=counter,
            projection="flux_reference_compact_v2",
            mask_transport=MaskTransport.NATIVE_MASK,
            max_prompt_characters=16_384,
            max_reference_images=0,
            size_multiple=8,
            max_resolution=None,
            reference_tag_style=None,
        ),
        support.reviewed_plan.plan,
        source_size=(8, 8),
        references=None,
        support_request=None,
        rewritten_intent=None,
        glossary=None,
        editor_text=support.editor_text,
    )


@pytest.mark.parametrize("token", RESERVED_TOKENS)
@pytest.mark.parametrize("place", PLACES)
def test_a_control_token_anywhere_in_the_text_is_refused_by_name(place: str, token: str) -> None:
    sentence = place.format(token=token)
    counter = fake_counter()
    assert preflight(counter, sentence) == REFUSED
    request = edit_request(replace(direct_support(sentence), capabilities=NATIVE))
    sent = compiled(request, "flux_reference_compact_v2").text
    assert sentence in sent
    assert check_sent(counter, sent) == REFUSED


@pytest.mark.parametrize("sentence", [*SENTENCES, "Write <|im start|> and im_end on the sign"])
def test_text_without_a_control_token_is_never_refused_for_one(sentence: str) -> None:
    counter = fake_counter()
    assert preflight(counter, sentence) is None
    assert check_sent(counter, sentence) is None


def test_the_length_refusal_still_comes_first() -> None:
    finding = check_sent(fake_counter(), RESERVED_TOKENS[0], max_prompt_characters=3)
    assert (finding.outcome, finding.code) == ("characters_exceeded", "prompt_too_long")


@pytest.mark.parametrize("listed", [(), None, ("",), ["<|im_end|>"]])
def test_an_unreadable_control_list_is_a_setup_refusal_and_never_a_fit(listed: Any) -> None:
    class Broken(WordTokenizer):
        def reserved_tokens(self) -> tuple[str, ...]:
            return listed

    counter = FluxPromptTokenCounter(
        model_variant="flux2-klein-4b", manifest_sha256="0" * 64, tokenizer=Broken(), limit=512
    )
    for finding in (check_sent(counter, "Make it blue"), preflight(counter, "Make it blue")):
        assert (finding.outcome, finding.code) == (
            "compile_failed",
            "prompt_tokenizer_setup_required",
        )


@pytest.mark.asyncio
async def test_the_plan_less_path_refuses_it_before_any_editor_call(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``unplanned_prompt_fits`` runs the same send-time check on the user's instruction."""

    rig = Rig(project_tmp, monkeypatch)
    checked: list[Any] = []
    counter = rig.executor._prompt_token_counter

    def recorded(*args: Any, **kwargs: Any) -> Any:
        checked.append(counter.check_sent(*args, **kwargs))
        return checked[-1]

    rig.executor._prompt_token_counter = SimpleNamespace(check_sent=recorded)
    rig.planning("control", original_prompt=f"{PLANLESS_PROMPT} {RESERVED_TOKENS[1]}")
    rig.settle("control")
    assert checked == [REFUSED]
    assert pd.REFUSED_PROMPT_UNFIT in disposition(rig.store, "control")["reason_codes"]
    assert rig.editor.calls == []
    await rig.runtime.close()
