"""R3-FIX-282-B D3: Images Edit ``n > 1`` (decision 278: no product maximum).

Fail-closed invariant I-EDIT-1: ``n > 1`` returns exactly ``n`` items in seed order
``S0..S0+n-1`` from one request (one source, mask and plan); any failed item, an infeasible
deadline, identical candidates or a seed range past the bound fails the whole request with
no partial body. The backends are the labelled doubles of ``test_images_edit_endpoint``;
no model runs.
"""

from __future__ import annotations

import base64
import hashlib
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_images_edit_endpoint import (
    _alpha_mask,
    _form,
    _post,
    _record,
    _result,
    _sdxl_app,
    sdxl_capabilities,
)

from image_correction.editor_contracts import EditRequest
from image_correction.images_edit_endpoint import (
    ImagesEditEndpointConfig,
    ImagesEditInputError,
    ImagesEditUpload,
    build_images_edit_request,
    images_edit_count,
    images_edit_items,
    images_edit_items_response,
)

MAX_SEED = 0x7FFF_FFFF_FFFF_FFFF


def _received(record: dict[str, Any]) -> list[EditRequest]:
    return [request for batch in record["batches"] for request in batch]


@pytest.mark.asyncio
async def test_n_items_are_returned_in_seed_order_from_one_request() -> None:
    record = _record()
    record["outcome"] = "seeded"
    app, managed = _sdxl_app(record)
    try:
        data, files = _form(fields={"n": "3", "seed": "40"}, mask=_alpha_mask())
        response = await _post(app, data, files)
        assert response.status_code == 200, response.text
        body = response.json()
        assert set(body) == {"created", "data", "output_format"}
        assert [item["x_seed"] for item in body["data"]] == [40, 41, 42]
        received = _received(record)
        assert [request.seed for request in received] == [40, 41, 42]
        base = received[0].request_id.rsplit("-", 1)[0]
        assert [request.request_id for request in received] == [f"{base}-{i}" for i in range(3)]
        # One request: the same source, mask, prompt and plan for every item.
        first = received[0]
        for request in received[1:]:
            assert request.source == first.source and request.native_mask == first.native_mask
            assert request.transport_prompt == first.transport_prompt
            assert request.plan_sha256 == first.plan_sha256
        returned = [base64.b64decode(item["b64_json"]) for item in body["data"]]
        assert len({hashlib.sha256(item).digest() for item in returned}) == 3
    finally:
        managed.close()


@pytest.mark.asyncio
async def test_n_items_without_a_seed_get_one_fresh_consecutive_range() -> None:
    record = _record()
    record["outcome"] = "seeded"
    app, managed = _sdxl_app(record)
    try:
        data, files = _form(fields={"n": "2"}, mask=_alpha_mask())
        response = await _post(app, data, files)
        assert response.status_code == 200, response.text
        seeds = [item["x_seed"] for item in response.json()["data"]]
        assert seeds[1] == seeds[0] + 1 and seeds[0] >= 0 and seeds[1] <= MAX_SEED
        assert [request.seed for request in _received(record)] == seeds
    finally:
        managed.close()


@pytest.mark.asyncio
async def test_a_failed_item_fails_the_whole_request_with_no_partial_body() -> None:
    record = _record()
    record["outcome"] = "seeded"
    record["outcomes"] = {11: "failed"}
    app, managed = _sdxl_app(record)
    try:
        data, files = _form(fields={"n": "4", "seed": "10"}, mask=_alpha_mask())
        response = await _post(app, data, files)
        assert response.status_code == 500, response.text
        assert response.json()["error"]["code"] == "test_failed"
        assert "data" not in response.json()
        # Nothing after the failed item is sent to the GPU.
        assert [request.seed for request in _received(record)] == [10, 11]
    finally:
        managed.close()


@pytest.mark.asyncio
async def test_identical_candidates_are_invalid_output() -> None:
    record = _record()  # "complete": the same bytes whatever the seed
    app, managed = _sdxl_app(record)
    try:
        data, files = _form(fields={"n": "2", "seed": "5"}, mask=_alpha_mask())
        response = await _post(app, data, files)
        assert response.status_code == 500, response.text
        assert response.json()["error"]["code"] == "invalid_output"
    finally:
        managed.close()


@pytest.mark.asyncio
async def test_a_seed_range_past_the_bound_is_refused_before_any_compute() -> None:
    record = _record()
    app, managed = _sdxl_app(record)
    try:
        data, files = _form(fields={"n": "2", "seed": str(MAX_SEED)}, mask=_alpha_mask())
        response = await _post(app, data, files)
        assert response.status_code == 400, response.text
        assert response.json()["error"]["code"] == "seed_invalid"
        assert not record["batches"]
    finally:
        managed.close()


@pytest.mark.asyncio
async def test_an_item_that_cannot_fit_the_remaining_deadline_frees_the_gpu_early() -> None:
    # End-to-end budget: 5 s worker startup + 0.1 s inference; each item takes 2.7 s, so
    # after the first item less time remains than the longest item took.
    record = _record()
    record["outcome"] = "seeded"
    record["delay"] = 2.7
    app, managed = _sdxl_app(record, request_deadline_seconds=0.1)
    try:
        data, files = _form(fields={"n": "3", "seed": "1"}, mask=_alpha_mask())
        response = await _post(app, data, files)
        assert response.status_code == 504, response.text
        error = response.json()["error"]
        assert error["code"] == "edit_deadline_infeasible"
        assert error["message"] == "Images Edit request failed: n: 3 requested, finished in time 1"
        assert [request.seed for request in _received(record)] == [1]
    finally:
        managed.close()


def _finished(request: EditRequest, seeds: list[int], outcome: str = "seeded") -> list[Any]:
    items = []
    for seed in seeds:
        item = request.model_copy(update={"request_id": f"r-{seed}", "seed": seed})
        items.append((item, _result(item, outcome)))
    return items


def _base_request() -> EditRequest:
    data, files = _form(mask=_alpha_mask())
    upload = ImagesEditUpload(
        fields=data,
        images=((files[0][1][2], files[0][1][1]),),
        mask=(files[1][1][2], files[1][1][1]),
    )
    return build_images_edit_request(
        upload,
        capabilities=sdxl_capabilities(),
        config=ImagesEditEndpointConfig("openai_alpha", frozenset({"seed", "strength"})),
        max_image_pixels=1_000_000,
    )


def test_the_multi_item_body_refuses_gaps_duplicates_and_single_items() -> None:
    request = _base_request()
    body = images_edit_items_response(_finished(request, [7, 8, 9]), max_output_bytes=100_000)
    assert [item["x_seed"] for item in body["data"]] == [7, 8, 9]
    assert "x_torch_execution_precision" not in body
    for seeds, outcome in (([7, 9], "seeded"), ([8, 7], "seeded"), ([7], "seeded")):
        with pytest.raises(ValueError):
            images_edit_items_response(_finished(request, seeds, outcome), max_output_bytes=10**5)
    with pytest.raises(ValueError, match="identical"):
        images_edit_items_response(_finished(request, [7, 8], "complete"), max_output_bytes=10**5)


def test_items_keep_the_request_and_refuse_a_seed_range_past_the_bound() -> None:
    request = _base_request()
    assert list(images_edit_items(request, 1)) == [request]
    seeded = request.model_copy(update={"seed": MAX_SEED - 2})
    assert [item.seed for item in images_edit_items(seeded, 3)] == [
        MAX_SEED - 2,
        MAX_SEED - 1,
        MAX_SEED,
    ]
    with pytest.raises(ImagesEditInputError, match="seed_invalid"):
        images_edit_items(seeded, 4)
    for bad in (0, -1, True, 2.0):
        with pytest.raises(ImagesEditInputError, match="n_invalid"):
            images_edit_items(request, bad)  # type: ignore[arg-type]
    fresh = list(images_edit_items(request, 3))
    assert [item.seed for item in fresh] == list(range(fresh[0].seed, fresh[0].seed + 3))


@given(st.text(max_size=8))
def test_property_n_is_a_canonical_positive_decimal_or_n_invalid(text: str) -> None:
    try:
        n = images_edit_count({"n": text})
    except ImagesEditInputError as error:
        assert error.code == "n_invalid" and error.status == 400
        canonical = text.isascii() and text.isdigit() and str(int(text)) == text
        assert not (canonical and 1 <= int(text) <= 999_999)
        return
    assert 1 <= n <= 999_999 and str(n) == text


def test_n_absent_is_one() -> None:
    assert images_edit_count({}) == 1
