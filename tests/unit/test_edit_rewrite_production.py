"""Production wiring of the edit rewrite: the merged target and the fit check (R3-MERGED-VLM M3b).

Pre-mortem class 7 (budget): the merged call is told the smallest guarded route budget of the
chain (no new key: each route's own configured counter), and the gate drops a rewrite that does
not fit every guarded route with the plan. Counters, assets and the runtime are labelled doubles
of the production composition tests; nothing here is live evidence.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from prompt_token_fakes import fake_counter
from test_audit_plan import valid_plan, validate

from image_correction.contracts import ImageSize
from image_correction.correction_production import CorrectionProductionError, _merged_edit_target
from image_correction.editor_contracts import MaskTransport, RewrittenIntent
from image_correction.flux_prompt_preflight import compile_flux_plan_prompt
from image_correction.prompt_budget import PromptBudgetRoute
from image_correction.qwen_prompt_contract import qwen_prompt_contract
from image_correction.reference_prompt_compiler import ReferencePromptError
from tests.unit.test_correction_production import (
    _budget_route,
    _patch_compile,
    _pre_review_budget_check,
    _qwen_double,
)

REWRITE = "A distinctive restated request"


def flux_route(limit: int, route_id: str = "f") -> PromptBudgetRoute:
    return _budget_route(
        fake_counter(limit=limit),
        route_id=route_id,
        projection="flux_reference_compact_v2",
        size_multiple=16,
        tag_style=None,
    )


def qwen_route(limit: int, route_id: str = "q") -> PromptBudgetRoute:
    counter = _qwen_double()
    counter.contract = qwen_prompt_contract(max_prompt_tokens=limit, condition_resolution=512)
    return _budget_route(counter, route_id=route_id)


def resolved_for(chain: tuple[str, ...], mode: str | None = "on") -> Any:
    return SimpleNamespace(
        settings=SimpleNamespace(
            merged_vlm=None if mode is None else SimpleNamespace(mode=mode),
            correction=SimpleNamespace(candidate_policy=SimpleNamespace(route_chain=chain)),
        )
    )


# ----------------------------------------------------------------------------- merged target


def test_smallest_guarded_route_budget_enforced_at_gate() -> None:
    chain = ("big-flux", "small-qwen", "mid-flux")
    target = _merged_edit_target(
        resolved_for(chain),
        {
            "big-flux": flux_route(512),
            "mid-flux": flux_route(256),
            "small-qwen": qwen_route(128),
        },
    )

    assert target is not None
    assert target.max_prompt_tokens == 128
    # The family is the first guarded route's of the chain.
    assert target.family == "flux2"


def test_the_family_follows_the_first_guarded_route_of_the_chain() -> None:
    target = _merged_edit_target(
        resolved_for(("sdxl", "q", "f")),
        {"f": flux_route(512), "q": qwen_route(1024)},
    )

    assert target is not None and target.family == "qwen_image"
    assert target.max_prompt_tokens == 512


@pytest.mark.parametrize("mode", [None, "off"])
def test_there_is_no_target_while_the_step_is_off(mode: str | None) -> None:
    assert _merged_edit_target(resolved_for(("f",), mode), {"f": flux_route(512)}) is None


def test_a_chain_without_a_guarded_route_has_no_budget_and_is_refused() -> None:
    with pytest.raises(CorrectionProductionError, match="guarded tokenizer-bound route"):
        _merged_edit_target(resolved_for(("gemini", "sdxl")), {})


def test_a_budget_route_outside_the_chain_never_lowers_the_target() -> None:
    target = _merged_edit_target(
        resolved_for(("f",)), {"f": flux_route(512), "other": flux_route(8, "other")}
    )

    assert target is not None and target.max_prompt_tokens == 512


# ----------------------------------------------------------------------------- the fit check


def captured_for(
    monkeypatch: pytest.MonkeyPatch, *, routes: tuple[str, ...], counter_check: Any, mode: str
) -> dict[str, Any]:
    captured: dict[str, Any] = {}
    _pre_review_budget_check(
        monkeypatch,
        route_ids=routes,
        cloud_route_ids=frozenset(),
        load_request_assets=lambda *_a, **_k: SimpleNamespace(
            references=None, request=SimpleNamespace(source_size=ImageSize(width=256, height=256))
        ),
        counter_check=counter_check,
        family="flux",
        merged_mode=mode,
        captured_out=captured,
    )
    return captured


def fit(captured: dict[str, Any], text: str = REWRITE) -> bool:
    payload = valid_plan()
    payload["edits"][0]["reference_ids"] = []
    plan = validate(payload)
    invocation = SimpleNamespace(request=SimpleNamespace(request_id="job-1"))
    intent = RewrittenIntent(text=text, keep_pose=True, keep_layout=True)
    return captured["rewrite_fit_check"](plan, invocation, intent)


def test_the_fit_check_counts_the_plan_with_the_rewrite_on_every_guarded_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prompts: list[str] = []

    def counting(prompt: str, **_kwargs: Any) -> bool:
        prompts.append(prompt)
        return True

    captured = captured_for(
        monkeypatch, routes=("first", "second"), counter_check=counting, mode="on"
    )

    assert fit(captured) is True
    assert len(prompts) == 2 and all(REWRITE in prompt for prompt in prompts)
    assert captured["merged_target"].max_prompt_tokens == 512


def test_one_route_that_does_not_fit_withdraws_the_rewrite(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = iter([True, False])
    captured = captured_for(
        monkeypatch,
        routes=("first", "second"),
        counter_check=lambda *_a, **_k: next(answers),
        mode="on",
    )

    assert fit(captured) is False


def test_the_plan_alone_fitting_does_not_make_the_rewrite_fit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The check is the real compiler on plan plus rewrite: a token limit sees the section."""

    payload = valid_plan()
    payload["edits"][0]["reference_ids"] = []
    plan = validate(payload)

    def prompt_for(text: str) -> str:
        return compile_flux_plan_prompt(
            plan,
            projection="flux_reference_compact_v2",
            mask_transport=MaskTransport.NONE,
            references=None,
            rewritten_intent=RewrittenIntent(text=text, keep_pose=True, keep_layout=True),
        )

    # The limit sits exactly at the plan with the short rewrite: the plan alone is far below it.
    limit = len(prompt_for("short"))
    assert limit > len(
        compile_flux_plan_prompt(
            plan,
            projection="flux_reference_compact_v2",
            mask_transport=MaskTransport.NONE,
            references=None,
        )
    )

    captured = captured_for(
        monkeypatch,
        routes=("only",),
        counter_check=lambda prompt, **_kwargs: len(prompt) <= limit,
        mode="on",
    )

    assert fit(captured, "short") is True
    assert fit(captured, "a much longer restated request than the short one") is False


def test_a_compiler_refusal_propagates_to_the_gate_which_withdraws_the_rewrite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refusing(*_args: Any, **_kwargs: Any) -> str:
        raise ReferencePromptError("prompt_index_token_in_plan_text", "private payload")

    _patch_compile(monkeypatch, refusing)
    captured = captured_for(
        monkeypatch, routes=("only",), counter_check=lambda *_a, **_k: True, mode="on"
    )

    with pytest.raises(ReferencePromptError):
        fit(captured)


def test_the_step_off_composition_passes_no_merged_target(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = captured_for(
        monkeypatch,
        routes=("only",),
        counter_check=lambda *_a, **_k: True,
        mode=None,  # type: ignore[arg-type]
    )

    assert captured["merged_target"] is None
