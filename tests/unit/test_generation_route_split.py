"""Images Generations and ``canvas=none`` serve ``n`` above the per-call ``max_n`` (review F-2).

Decision 278: the count is not a product limit. Fail-closed invariant: a request whose ``n``
exceeds ``max_n`` is split into consecutive-seed calls of at most ``max_n``
(``plan_generation_calls``), run in order inside one deadline, and answered all or nothing;
the only refusals are the route parser bound, the seed range, a measured deadline
infeasibility and admission backpressure. The backends are the labelled doubles of
``test_image_generation``; the ``canvas=none`` listener cases live in
``test_reference_generation`` (its labelled precision ownership); no model runs.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_image_generation import GenerationBoundaryDouble, generated, image_service, settings
from test_images_edit_endpoint import Settings as EditSettings

from image_correction import editor_service
from image_correction.editor_service import create_editor_app
from image_correction.image_generation import (
    ROUTE_N_PARSER_BOUND,
    GenerationError,
    generation_calls_response,
    normalize_generation,
    normalize_generation_calls,
)

HEADERS = {"Authorization": "Bearer dummy-key"}


def calls_of(raw: dict[str, Any], **updates: Any) -> Any:
    return normalize_generation_calls(
        {"prompt": "plain", **raw}, settings(**updates), request_id="r"
    )


def test_n_up_to_max_n_is_one_unchanged_request() -> None:
    for n in (1, 2):
        (only,) = calls_of({"n": n})
        assert only == normalize_generation({"prompt": "plain", "n": n}, settings(), request_id="r")


def test_n_above_max_n_splits_into_consecutive_seed_calls() -> None:
    calls = calls_of({"n": 3})
    assert [(call.n, call.seed, call.request_id) for call in calls] == [
        (2, 5, "r-0"),
        (1, 7, "r-1"),
    ]
    # The worker's per-call bound is unchanged: one call above max_n stays refused.
    with pytest.raises(GenerationError, match="inference_setting_out_of_bounds"):
        normalize_generation({"prompt": "plain", "n": 3}, settings(), request_id="r")


def test_only_the_parser_bound_and_the_seed_range_refuse_a_count() -> None:
    wide = {"max_seed": 2_000_000, "max_n": 8}
    assert sum(call.n for call in calls_of({"n": ROUTE_N_PARSER_BOUND}, **wide)) == 999_999
    with pytest.raises(GenerationError) as caught:
        calls_of({"n": ROUTE_N_PARSER_BOUND + 1}, **wide)
    assert caught.value.code == "inference_setting_out_of_bounds"
    assert caught.value.detail == "n: 1000000 requested, request parser bound 999999"
    for bad in (0, -1, True, 2.0, "9", None):
        with pytest.raises(GenerationError, match="inference_setting_out_of_bounds"):
            calls_of({"n": bad})
    assert len(calls_of({"n": 95})) == 48  # seeds 5..99 fit max_seed 99
    with pytest.raises(GenerationError, match="inference_setting_out_of_bounds"):
        calls_of({"n": 96})


@given(n=st.integers(1, 400), max_n=st.integers(1, 8), seed=st.integers(0, 50))
def test_property_split_calls_cover_exactly_the_requested_seeds(
    n: int, max_n: int, seed: int
) -> None:
    calls = calls_of({"n": n, "seed": seed}, max_n=max_n, max_seed=1_000)
    seeds = [call.seed + k for call in calls for k in range(call.n)]
    assert seeds == list(range(seed, seed + n))
    assert all(1 <= call.n <= max_n for call in calls)
    assert len({call.request_id for call in calls}) == len(calls)


def test_merged_response_refuses_a_seed_gap_and_an_empty_call_list() -> None:
    identity = {"provider": "p", "runtime": "r", "model": "m"}
    calls = calls_of({"n": 4})
    finished = [(call, generated(call, identity)) for call in calls]
    body = generation_calls_response(finished, identity=identity, max_bytes=100_000)
    assert len(body["data"]) == 4 and len(body["generation"]["calls"]) == 2
    with pytest.raises(GenerationError, match="invalid_output"):
        generation_calls_response(finished[::-1], identity=identity, max_bytes=100_000)
    with pytest.raises(GenerationError, match="invalid_output"):
        generation_calls_response([], identity=identity, max_bytes=100_000)


class FailingAtSeed(GenerationBoundaryDouble):
    """Labelled double: the call starting at ``fail_seed`` fails."""

    fail_seed = 9

    def generate_batch(self, items: Any) -> Any:
        if any(item.request.seed == self.fail_seed for item in items):
            self.record.setdefault("failed", []).append(self.fail_seed)
            raise GenerationError("runtime_failed", 500)
        return super().generate_batch(items)


async def generations(double_type: type | None, payload: dict[str, Any], tmp_path: Path) -> Any:
    service, double, record = image_service()
    if double_type is not None:
        double = double_type(service, record)
        service._registries[0]._backends[double.backend_id] = double
    app = create_editor_app(
        service,
        images_edit=EditSettings("none", ("seed",)),
        images_generations=settings(),
        generation_root=tmp_path,
        generation_deployment={"test": "labelled-double"},
        authorization_value="dummy-key",
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            body = {"model": service.capabilities.model_id, "prompt": "plain", **payload}
            response = await client.post("/v1/images/generations", json=body, headers=HEADERS)
    finally:
        double.release.set()
        service.close()
    return response, record


@pytest.mark.asyncio
async def test_generation_route_serves_n_9_with_batch_2_in_five_calls(tmp_path: Path) -> None:
    response, record = await generations(None, {"n": 9}, tmp_path)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["data"]) == 9 and len(body["generation"]["image_sha256s"]) == 9
    sent = [request for batch in record["gen_batches"] for request in batch]
    assert [(request.seed, request.n) for request in sent] == [
        (5, 2),
        (7, 2),
        (9, 2),
        (11, 2),
        (13, 1),
    ]
    assert [call["request_sha256"] for call in body["generation"]["calls"]] == [
        request.digest for request in sent
    ]


@pytest.mark.asyncio
async def test_generation_route_fails_the_whole_request_when_one_call_fails(
    tmp_path: Path,
) -> None:
    response, record = await generations(FailingAtSeed, {"n": 9}, tmp_path)
    assert response.status_code == 500, response.text
    assert "data" not in response.json()
    sent = [request.seed for batch in record.get("gen_batches", []) for request in batch]
    assert sent == [5, 7] and record["failed"] == [9]  # nothing after the failed call


@pytest.mark.asyncio
async def test_generation_route_refuses_only_above_the_parser_bound(tmp_path: Path) -> None:
    response, record = await generations(None, {"n": ROUTE_N_PARSER_BOUND + 1}, tmp_path)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "inference_setting_out_of_bounds"
    assert "gen_batches" not in record


@pytest.mark.asyncio
async def test_generation_route_answers_deadline_infeasibility_with_its_own_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def infeasible(*_: Any, **__: Any) -> Any:
        raise editor_service._ItemsDeadlineInfeasibleError(9, 4)

    monkeypatch.setattr(editor_service, "_run_items_in_order", infeasible)
    response, _ = await generations(None, {"n": 9}, tmp_path)
    assert response.status_code == 504
    error = response.json()["error"]
    assert error["code"] == "generation_deadline_infeasible"
    assert error["message"].endswith("n: 9 requested, finished in time 4")


@pytest.mark.asyncio
async def test_ordered_loop_stops_before_an_item_that_cannot_fit_and_counts_images() -> None:
    loop = asyncio.get_running_loop()
    started: list[int] = []

    async def run(item: int) -> int:
        started.append(item)
        await asyncio.sleep(0.05)
        return item

    deadline = loop.time() + 0.08
    with pytest.raises(editor_service._ItemsDeadlineInfeasibleError) as caught:
        await editor_service._run_items_in_order(
            iter([3, 3, 3]), run, deadline, requested=9, images=lambda item: item
        )
    assert started == [3]
    assert caught.value.detail == "n: 9 requested, finished in time 3"
    done = await editor_service._run_items_in_order([1, 2], run, loop.time() + 5.0, requested=2)
    assert done == [(1, 1), (2, 2)]


@pytest.mark.asyncio
async def test_ordered_loop_is_all_or_nothing_and_starts_nothing_after_a_failure() -> None:
    started: list[int] = []

    async def run(item: int) -> int:
        started.append(item)
        if item == 2:
            raise GenerationError("runtime_failed", 500)
        return item

    with pytest.raises(GenerationError):
        await editor_service._run_items_in_order(
            iter(range(5)), run, asyncio.get_running_loop().time() + 5.0, requested=5
        )
    assert started == [0, 1, 2]
