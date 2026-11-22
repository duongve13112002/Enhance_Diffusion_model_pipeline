"""The SAM 3 count dump: records, plan, raw-output capture and lifecycle (R-256; decision 330).

Fail-closed invariants under test:
- a dump line is exactly the validated record; a torn last line is recovered as incomplete,
  every other defect refuses (no guessing);
- the plan asks only phrases ``concept_phrase`` accepts, on the images the claims read;
- the dump stores precisely the candidates the HF postprocessor keeps at the floor (a
  different count is a malformed output, never a silent difference);
- every adapter is unloaded after success, failure, cancellation and a passed deadline, and a
  refusal before the first line leaves no file.

CPU only: the processor and model are labelled doubles (real torch tensors); nothing here is
live evidence.
"""

from __future__ import annotations

import itertools
import json
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest
import torch
import yaml
from count_qualification_doubles import png
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_automatic_config import ROOT
from test_sam3_adapter import FakeVision
from test_sam_count_route import (  # noqa: F401  (english_only_reports is a fixture)
    TASSES,
    ScriptedConcepts,
    ScriptedSam,
    english_only_reports,
    foreign_case,
    registered,
    run_sam,
    runtime,
    sam_document,
    sam_truth,
    words_case,
)

import image_correction.resources as resources
import image_correction.sam_count_dump as dump_module
from image_correction.count_qualification import (
    CountQualificationError,
    CountQualificationReport,
    CountVerifierSet,
    sam_count_identity,
    set_digest,
)
from image_correction.editor_contracts import ImageRole
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, JsonDepthError
from image_correction.paths import ProjectPaths
from image_correction.sam3_adapter import Sam3Adapter, Sam3AdapterConfig, Sam3AdapterError
from image_correction.sam_count_dump import (
    DumpRunError,
    ImageWork,
    InferenceSettings,
    build_plan,
    dump_image,
    load_source_report,
    run_dump,
)
from image_correction.sam_count_dump_records import (
    MAX_ERROR_DETAIL,
    DumpError,
    ImageRecord,
    encode_line,
    read_dump,
)
from image_correction.sam_count_sweep_profile import (
    LoadedProfile,
    VariantSettings,
    load_sweep_profile,
    refusal_text,
)
from image_correction.sam_mask_rle import decode_runs, encode_array
from tests.support.precision import configured_cudnn
from tests.unit.gpu_preflight_support import DOUBLE_PROFILE, preflight_gate_passes

EXAMPLE = "configs/evaluation/r3-sam-count-sweep.example.yaml"
SIDE = 4
BIG = 1 << 20

# Test-only scripted model answers: (objectness logits per query, presence logit, mask rects).
RECTS = [(0, 0, 2, 2), (2, 2, 4, 4), (0, 2, 2, 4), (2, 0, 4, 2)]
SCRIPT: dict[str, tuple[list[float], float, list[tuple[int, int, int, int]]]] = {
    "cups": ([3.0, 1.0, 0.0, -4.0], 2.0, RECTS),
    "cup": ([3.0, -3.0, -3.0, -3.0], 2.0, RECTS),
    "ghosts": ([-5.0, -5.0, -5.0, -5.0], -3.0, RECTS),
}
PHRASES = sorted(SCRIPT)


def sigmoid(value: float) -> float:
    return float(torch.tensor(value, dtype=torch.float32).sigmoid())


class DumpProcessor:
    """Labelled HF ``Sam3Processor`` double with the real postprocessor's score arithmetic."""

    def __init__(self, *, drop_last: bool = False) -> None:
        self.drop_last = drop_last

    def __call__(self, **kwargs: Any) -> dict[str, torch.Tensor]:
        if "images" in kwargs:
            images = kwargs["images"]
            gray = float(images[0].getpixel((0, 0))[0]) / 255.0
            return {
                "pixel_values": torch.full((len(images), 3, 2, 2), gray, dtype=torch.float32),
                "original_sizes": torch.tensor(
                    [[image.height, image.width] for image in images], dtype=torch.int64
                ),
            }
        texts = kwargs["text"]
        return {
            "input_ids": torch.tensor([[PHRASES.index(text)] for text in texts], dtype=torch.int64),
            "attention_mask": torch.ones((len(texts), 1), dtype=torch.int64),
            "original_sizes": torch.tensor(kwargs["original_sizes"], dtype=torch.int64),
        }

    def post_process_instance_segmentation(
        self, outputs: Any, *, threshold: float, mask_threshold: float, target_sizes: Any
    ) -> list[dict[str, torch.Tensor]]:
        assert mask_threshold == 0.5 and all(item == (SIDE, SIDE) for item in target_sizes)
        scores = outputs.pred_logits.sigmoid() * outputs.presence_logits.sigmoid()
        results = []
        for row in range(scores.shape[0]):
            keep = scores[row] > threshold
            if self.drop_last and bool(keep.any()):
                keep[keep.nonzero()[-1]] = False
            results.append(
                {
                    "scores": scores[row][keep],
                    "boxes": outputs.pred_boxes[row][keep],
                    "masks": outputs.pred_masks[row][keep].to(torch.long),
                }
            )
        return results


class DumpModel:
    """Labelled ``Sam3Model`` double answering from ``SCRIPT``; hooks inject failures."""

    def __init__(self, hook: Callable[[int, str], None] | None = None) -> None:
        self.hook = hook
        self.calls = 0
        self.vision_calls = 0  # forwards that reused the cached vision features
        self.pixel_calls = 0  # forwards that re-ran the vision encoder from pixels
        self.lock = threading.Lock()

    def get_vision_features(self, *, pixel_values: torch.Tensor) -> FakeVision:
        return FakeVision(fpn_hidden_states=(pixel_values,), fpn_position_encoding=(pixel_values,))

    def __call__(self, **kwargs: Any) -> Any:
        ids = kwargs["input_ids"][:, 0].tolist()
        if "vision_embeds" in kwargs:
            gray = round(float(kwargs["vision_embeds"].fpn_hidden_states[0][0, 0, 0, 0]) * 255)
        else:
            gray = round(float(kwargs["pixel_values"][0, 0, 0, 0]) * 255)
        with self.lock:
            self.calls += 1
            if "vision_embeds" in kwargs:
                self.vision_calls += 1
            else:
                self.pixel_calls += 1
            number = self.calls
        if self.hook is not None:
            self.hook(number, f"{gray}")
        logits = torch.tensor([SCRIPT[PHRASES[item]][0] for item in ids], dtype=torch.float32)
        presence = torch.tensor([[SCRIPT[PHRASES[item]][1]] for item in ids], dtype=torch.float32)
        boxes = torch.tensor(
            [[[float(a), float(b), float(c), float(d)] for a, b, c, d in RECTS] for _ in ids]
        )
        masks = torch.zeros((len(ids), 4, SIDE, SIDE), dtype=torch.float32)
        for row, item in enumerate(ids):
            for query, (a, b, c, d) in enumerate(SCRIPT[PHRASES[item]][2]):
                masks[row, query, b:d, a:c] = 1.0
        return SimpleNamespace(
            pred_logits=logits, presence_logits=presence, pred_boxes=boxes, pred_masks=masks
        )


def adapter_config(
    snapshot: Path, device: str = "cpu", dtype: str = "float32"
) -> Sam3AdapterConfig:
    cuda = device != "cpu"
    return Sam3AdapterConfig(
        allow_tf32=False,
        instance_threshold=0.5,
        mask_threshold=0.5,
        max_response_bytes=128 * 1024 * 1024,
        snapshot_path=snapshot,
        device=device,
        dtype=dtype,
        attention_backend="eager",
        vram_budget_bytes=3 << 30 if cuda else None,
        vram_reserve_bytes=1 << 30 if cuda else None,
        ram_budget_bytes=4 << 30,
    )


def inference(**changes: Any) -> InferenceSettings:
    values: dict[str, Any] = {
        "floor_threshold": 0.3,
        "mask_threshold": 0.5,
        "max_candidates": 8,
        "max_queries_per_forward": 4,
        "device": "cpu",
        "dtype": "float32",
        "allow_tf32": False,
        "reuse_vision_features": True,
    }
    return InferenceSettings(**{**values, **changes})


def image_work(phrases: tuple[str, ...], gray: int = 7) -> tuple[ImageWork, bytes]:
    import hashlib

    data = png(gray, (SIDE, SIDE))
    work = ImageWork(
        path="data/x.png",
        sha256=hashlib.sha256(data).hexdigest(),
        role=ImageRole.CANDIDATE,
        phrases=phrases,
    )
    return work, data


@pytest.fixture(autouse=True)
def explicit_cudnn_test_baseline() -> Any:
    """Test-only legacy baseline, as in test_sam3_adapter."""

    with configured_cudnn(torch, False):
        yield


@pytest.fixture
def snapshot(project_tmp: Path) -> Path:
    path = project_tmp / "models" / "sam3"
    path.mkdir(parents=True)
    return path


def loaded_adapter(
    snapshot: Path, processor: DumpProcessor | None = None, model: DumpModel | None = None
) -> Sam3Adapter:
    proc, mod = processor or DumpProcessor(), model or DumpModel()
    return Sam3Adapter(adapter_config(snapshot), runtime_loader=lambda _: (proc, mod, torch))


# --- one image: the raw candidates -------------------------------------------------------------


def test_every_candidate_above_the_floor_is_stored_with_its_raw_scores(snapshot: Path) -> None:
    work, data = image_work(("cups", "cup", "ghosts"))
    record = dump_image(
        loaded_adapter(snapshot), work, data, SIDE, SIDE, inference(max_queries_per_forward=2)
    )
    assert [item.phrase for item in record.queries] == ["cups", "cup", "ghosts"]
    cups, cup, ghosts = record.queries
    expected = [sigmoid(3.0) * sigmoid(2.0), sigmoid(1.0) * sigmoid(2.0), 0.5 * sigmoid(2.0)]
    assert [item.score for item in cups.candidates] == pytest.approx(expected, abs=1e-6)
    assert cups.raw_count == 3 and not cups.truncated
    assert cups.presence == pytest.approx(sigmoid(2.0), abs=1e-6)
    assert cups.candidates[0].object_score == pytest.approx(sigmoid(3.0), abs=1e-6)
    assert cups.candidates[0].box == (0.0, 0.0, 2.0, 2.0)
    first = cups.candidates[0].rle.mask()
    assert first.area == cups.candidates[0].area == 4
    flat = decode_runs(first)
    assert [flat[row * SIDE + column] for row in range(2) for column in range(2)] == [1] * 4
    assert sum(flat) == 4
    assert cup.raw_count == 1 and cup.candidates[0].rle.mask().area == 4
    assert ghosts.raw_count == 0 and ghosts.candidates == ()
    assert ghosts.presence == pytest.approx(sigmoid(-3.0), abs=1e-6)
    assert (record.width, record.height) == (SIDE, SIDE)


def test_the_floor_is_strict_like_the_postprocessor(snapshot: Path) -> None:
    work, data = image_work(("cups",))
    exact = float(torch.tensor(1.0).sigmoid() * torch.tensor(2.0).sigmoid())
    below = dump_image(
        loaded_adapter(snapshot), work, data, SIDE, SIDE, inference(floor_threshold=exact)
    )
    assert below.queries[0].raw_count == 1  # the candidate scoring exactly the floor is dropped
    above = dump_image(
        loaded_adapter(snapshot), work, data, SIDE, SIDE, inference(floor_threshold=exact - 1e-6)
    )
    assert above.queries[0].raw_count == 2


def test_candidates_beyond_max_candidates_are_counted_and_flagged(snapshot: Path) -> None:
    work, data = image_work(("cups",))
    record = dump_image(
        loaded_adapter(snapshot), work, data, SIDE, SIDE, inference(max_candidates=2)
    )
    query = record.queries[0]
    assert (query.raw_count, query.truncated, len(query.candidates)) == (3, True, 2)
    assert query.candidates[0].score > query.candidates[1].score


def test_a_postprocessor_that_keeps_other_candidates_than_the_raw_scores_is_malformed(
    snapshot: Path,
) -> None:
    work, data = image_work(("cups",))
    adapter = loaded_adapter(snapshot, DumpProcessor(drop_last=True))
    with pytest.raises(Sam3AdapterError) as error:
        dump_image(adapter, work, data, SIDE, SIDE, inference())
    assert error.value.code == "malformed_postprocess_output"


def test_an_image_that_is_not_the_registered_one_is_refused(snapshot: Path) -> None:
    work, data = image_work(("cups",))
    adapter = loaded_adapter(snapshot)
    with pytest.raises(Sam3AdapterError, match="digest"):
        dump_image(adapter, work, data + b"x", SIDE, SIDE, inference())
    with pytest.raises(Sam3AdapterError, match="dimensions"):
        dump_image(adapter, work, data, SIDE + 1, SIDE, inference())


# --- the file: records and partial-JSONL recovery -----------------------------------------------


def header_document(**changes: Any) -> dict[str, Any]:
    document: dict[str, Any] = {
        "type": "header",
        "schema": "sam-count-dump/1",
        "set_id": "s",
        "set_sha256": "1" * 64,
        "source_report": {"path": "runs/r.json", "sha256": "2" * 64},
        "profile_sha256": "3" * 64,
        "model": {
            "repository": "facebook/sam3",
            "revision": "r",
            "transformers_version": "5.17.0",
            "dtype": "bfloat16",
            "attention_backend": "sdpa",
            "allow_tf32": False,
            "mask_threshold": 0.5,
            "floor_threshold": 0.3,
            "devices": ["cuda:0"],
        },
        "max_count": 127,
        "max_candidates": 128,
        "trials": [
            {
                "case_id": "cups-01",
                "index": 0,
                "concept_refusal": None,
                "phrases": {"route": "cups", "singular": "cup", "plural": "cups", "oracle": None},
            }
        ],
        "variants_not_run": [{"variant": "translation", "reason": "needs the VLM"}],
        "images_planned": 2,
    }
    return {**document, **changes}


def query_document(phrase: str = "cups", scores: tuple[float, ...] = (0.9, 0.6)) -> dict[str, Any]:
    mask = encode_array(np.pad(np.ones((1, 1), dtype=bool), ((0, 1), (0, 1))))
    candidates = [
        {
            "score": score,
            "object_score": min(1.0, score + 0.05),
            "box": [0.0, 0.0, 1.0, 1.0],
            "area": mask.area,
            "rle": {"size": [2, 2], "counts": list(mask.counts)},
        }
        for score in scores
    ]
    return {
        "phrase": phrase,
        "presence": 0.8,
        "raw_count": len(candidates),
        "truncated": False,
        "candidates": candidates,
    }


def image_document(digit: str, **changes: Any) -> dict[str, Any]:
    document = {
        "type": "image",
        "image_sha256": digit * 64,
        "width": 2,
        "height": 2,
        "seconds": 0.5,
        "queries": [query_document()],
    }
    return {**document, **changes}


def write_dump(path: Path, documents: list[dict[str, Any]]) -> bytes:
    data = b"".join(
        (json.dumps(item, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
        for item in documents
    )
    path.write_bytes(data)
    return data


FOOTER = {
    "type": "footer",
    "status": "complete",
    "images_written": 2,
    "images_failed": 0,
    "reason": None,
}


def test_a_closed_dump_reads_back_complete_and_bound_to_its_header(project_tmp: Path) -> None:
    path = project_tmp / "d.jsonl"
    write_dump(path, [header_document(), image_document("a"), image_document("b"), FOOTER])
    dump = read_dump(path, max_bytes=BIG)
    assert dump.complete and not dump.torn_tail and len(dump.images) == 2
    assert dump.header.set_sha256 == "1" * 64 and dump.header.model.dtype == "bfloat16"
    assert dump.images["a" * 64].queries[0].candidates[0].rle.mask().area == 1


def test_a_dump_cut_anywhere_after_its_header_recovers_what_was_written(project_tmp: Path) -> None:
    path = project_tmp / "d.jsonl"
    full = write_dump(path, [header_document(), image_document("a"), image_document("b"), FOOTER])
    header_end = full.index(b"\n") + 1
    first_end = full.index(b"\n", header_end) + 1
    second_end = full.index(b"\n", first_end) + 1
    cuts = {header_end, first_end, header_end + 7, first_end + 3, second_end, len(full) - 5}
    for cut in sorted(cuts):
        path.write_bytes(full[:cut])
        dump = read_dump(path, max_bytes=BIG)
        assert not dump.complete
        assert dump.torn_tail == (cut not in {header_end, first_end, second_end})
        assert len(dump.images) == sum(cut >= end for end in (first_end, second_end))
        assert dump.footer is None
    path.write_bytes(full)
    assert read_dump(path, max_bytes=BIG).complete


@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(st.data())
def test_no_prefix_past_the_header_ever_reads_as_complete(
    project_tmp: Path, data: st.DataObject
) -> None:
    path = project_tmp / "p.jsonl"
    full = write_dump(path, [header_document(), image_document("a"), image_document("b"), FOOTER])
    cut = data.draw(st.integers(full.index(b"\n") + 1, len(full) - 1))
    path.write_bytes(full[:cut])
    dump = read_dump(path, max_bytes=BIG)
    assert not dump.complete and len(dump.images) <= 1 + 1


def test_a_footer_with_a_failed_image_or_missing_images_is_not_complete(project_tmp: Path) -> None:
    path = project_tmp / "d.jsonl"
    error = {"type": "image_error", "image_sha256": "b" * 64, "code": "dump_failed", "attempts": 2}
    footer = {**FOOTER, "status": "incomplete", "images_written": 1, "images_failed": 1}
    write_dump(path, [header_document(), image_document("a"), error, footer])
    dump = read_dump(path, max_bytes=BIG)
    assert not dump.complete and set(dump.errors) == {"b" * 64}
    write_dump(path, [header_document(), image_document("a"), {**FOOTER, "images_written": 1}])
    assert not read_dump(path, max_bytes=BIG).complete  # one planned image never written


@pytest.mark.parametrize(
    ("documents", "message"),
    [
        ([image_document("a")], "start with a header"),
        ([header_document(), header_document()], "second header"),
        ([header_document(), image_document("a"), image_document("a"), FOOTER], "twice"),
        ([header_document(), FOOTER, image_document("a")], "after its footer"),
        (
            [header_document(), {"type": "image", "image_sha256": "a" * 64}, image_document("b")],
            "line 2 is invalid",
        ),
        ([header_document(schema="other/1"), FOOTER], "line 1 is invalid"),
        ([header_document(surprise=1), FOOTER], "line 1 is invalid"),
        ([header_document(), {"type": "mystery"}, FOOTER], "line 2 is invalid"),
    ],
)
def test_a_defective_dump_refuses_by_line(
    project_tmp: Path, documents: list[dict[str, Any]], message: str
) -> None:
    path = project_tmp / "d.jsonl"
    write_dump(path, documents)
    with pytest.raises(DumpError, match=message):
        read_dump(path, max_bytes=BIG)


def test_non_finite_numbers_oversized_and_missing_dumps_refuse(project_tmp: Path) -> None:
    path = project_tmp / "d.jsonl"
    write_dump(path, [header_document(), image_document("a"), FOOTER])
    text = path.read_text(encoding="utf-8").replace('"seconds":0.5', '"seconds":NaN')
    path.write_text(text, encoding="utf-8")
    with pytest.raises(DumpError, match="line 2 is invalid"):
        read_dump(path, max_bytes=BIG)
    write_dump(path, [header_document(), FOOTER])
    with pytest.raises(DumpError, match="size bound"):
        read_dump(path, max_bytes=10)
    with pytest.raises(DumpError, match="could not be read"):
        read_dump(project_tmp / "absent.jsonl", max_bytes=BIG)


def test_a_dump_line_or_source_report_nested_past_the_stored_bound_is_refused_before_parsing(
    project_tmp: Path,
) -> None:
    deep = "[" * (MAX_STORED_JSON_DEPTH + 1) + "]" * (MAX_STORED_JSON_DEPTH + 1)
    path = project_tmp / "d.jsonl"
    write_dump(path, [header_document(), {"type": "mystery"}, FOOTER])
    lines = path.read_bytes().split(b"\n")
    lines[1] = deep.encode("ascii")
    path.write_bytes(b"\n".join(lines))
    with pytest.raises(DumpError, match="line 2 is invalid") as refused:
        read_dump(path, max_bytes=BIG)
    assert isinstance(refused.value.__cause__, JsonDepthError)
    report = project_tmp / "runs" / "report.json"
    report.parent.mkdir(parents=True)
    report.write_bytes(deep.encode("ascii"))
    with pytest.raises(CountQualificationError, match="too deep") as refused_report:
        load_source_report(ProjectPaths(project_tmp), "runs/report.json")
    assert isinstance(refused_report.value.__cause__, JsonDepthError)


@pytest.mark.parametrize(
    "change",
    [
        lambda q: q["candidates"][0].update(area=3),  # area differs from the mask
        lambda q: q["candidates"].reverse(),  # not descending
        lambda q: q.update(raw_count=1),  # fewer than stored
        lambda q: q.update(truncated=True),  # truncated without a cut
        lambda q: q["candidates"][0].update(score=1.5),
        lambda q: q["candidates"][0]["rle"].update(counts=[1, 1]),  # does not cover the mask
        lambda q: q["candidates"][0]["rle"].update(size=[3, 3]),  # not the image size
    ],
)
def test_a_query_that_contradicts_itself_or_its_image_is_refused(
    project_tmp: Path, change: Callable[[dict[str, Any]], object]
) -> None:
    query = query_document()
    change(query)
    path = project_tmp / "d.jsonl"
    write_dump(path, [header_document(), image_document("a", queries=[query]), FOOTER])
    with pytest.raises(DumpError, match="line 2 is invalid"):
        read_dump(path, max_bytes=BIG)


def test_an_image_records_each_phrase_once(project_tmp: Path) -> None:
    path = project_tmp / "d.jsonl"
    document = image_document("a", queries=[query_document(), query_document()])
    write_dump(path, [header_document(), document, FOOTER])
    with pytest.raises(DumpError, match="line 2 is invalid"):
        read_dump(path, max_bytes=BIG)


def test_the_encoded_line_round_trips_a_record() -> None:
    record = ImageRecord.model_validate(image_document("a"))
    line = encode_line(record)
    assert line.endswith(b"\n") and b"\n" not in line[:-1]
    assert ImageRecord.model_validate(json.loads(line)) == record


# --- the plan: which phrases on which images ------------------------------------------------------


def sam_report(
    root: Path, cases: list[dict[str, Any]]
) -> tuple[CountVerifierSet, CountQualificationReport]:
    count_set = registered(root, cases)
    identity = sam_count_identity(runtime(sam_document(count_set)))
    report = run_sam(
        root,
        count_set,
        ScriptedSam(identity, sam_truth(count_set)),
        ScriptedConcepts({TASSES: "cups"}),
    )
    return count_set, report


def variants(**changes: Any) -> VariantSettings:
    values: dict[str, Any] = {
        "singular": True,
        "plural": True,
        "irregular_plurals": {"cup": "cups"},
        "oracle_nouns": {},
    }
    return VariantSettings(**{**values, **changes})


def test_the_plan_asks_each_variant_on_the_images_the_claims_read(project_tmp: Path) -> None:
    count_set, report = sam_report(project_tmp, [words_case(0), foreign_case(1)])
    plan = build_plan(count_set, report, variants(oracle_nouns={"cups": "cups", TASSES: "cups"}))
    assert len(plan.trials) == len(count_set.trials()) == 8
    english, french = plan.trials[0], plan.trials[-1]
    assert english.phrases == {
        "route": "cups",
        "singular": "cup",
        "plural": "cups",
        "oracle": "cups",
    }
    assert french.case_id == "case-001" and french.phrases["route"] == "cups"  # converted concept
    # case-000 reads its candidate and (relative claims) its source; case-001 only totals.
    roles = sorted((item.role.value, item.phrases) for item in plan.images)
    assert len(plan.images) == 3
    assert {phrases for _, phrases in roles} == {("cups", "cup")}
    assert [item.variant for item in plan.not_run] == ["translation"]
    assert "VLM" in plan.not_run[0].reason


@pytest.mark.usefixtures("english_only_reports")
def test_a_variant_that_is_off_or_unlabelled_is_recorded_not_run(project_tmp: Path) -> None:
    count_set, report = sam_report(project_tmp, [words_case(0)])
    plan = build_plan(count_set, report, variants(singular=False, plural=False))
    names = {item.variant for item in plan.not_run}
    assert names == {"translation", "oracle", "singular", "plural"}
    assert all(item.phrases["singular"] is None for item in plan.trials)
    assert {phrase for item in plan.images for phrase in item.phrases} == {"cups"}
    assert plan.trials[0].phrases["oracle"] is None


def test_the_plan_refuses_another_set_unknown_oracle_entities_and_bad_nouns(
    project_tmp: Path,
) -> None:
    count_set, report = sam_report(project_tmp, [words_case(0), foreign_case(1)])
    other = registered(project_tmp, [words_case(0)])
    with pytest.raises(DumpRunError, match="not on this count set"):
        build_plan(other, report, variants())
    with pytest.raises(DumpRunError, match="entity texts the set does not use"):
        build_plan(count_set, report, variants(oracle_nouns={"ghosts": "ghosts"}))
    with pytest.raises(DumpRunError, match="not an accepted phrase"):
        build_plan(count_set, report, variants(oracle_nouns={"cups": "cups\x00"}))
    numeric = build_plan(count_set, report, variants(oracle_nouns={"cups": "3 cups"}))
    assert numeric.trials[0].phrases["oracle"] == "3 cups"
    foreign = report.model_copy(update={"route": {**report.route, "kind": "vlm"}})
    with pytest.raises(DumpRunError, match="not a sam route report"):
        build_plan(count_set, foreign, variants())


# --- the run: lifecycle, retries, cancellation, topology ------------------------------------------


def loaded_profile(root: Path, **sections: dict[str, Any]) -> LoadedProfile:
    document = yaml.safe_load((ROOT / EXAMPLE).read_text(encoding="utf-8"))
    document["dump"].update(
        device="cpu",
        dtype="float32",
        gpu_ids=[],
        floor_threshold=0.3,
        max_candidates=100,
        max_attempts=2,
        output="runs/sweep/dump.jsonl",
    )
    document["dump"]["variants"]["oracle_nouns"] = {}
    # Test-only noun table: no suffix rule decides a form (decisions 576, 577).
    document["dump"]["variants"]["irregular_plurals"]["cup"] = "cups"
    document["sweep"]["dump"] = "runs/sweep/dump.jsonl"
    document["sweep"]["phrase_policies"] = [
        item for item in document["sweep"]["phrase_policies"] if item["name"] != "oracle"
    ]
    for name, values in sections.items():
        document[name].update(values)
    target = root / "configs" / "p.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(document, allow_unicode=True), encoding="utf-8")
    return load_sweep_profile(ProjectPaths(root), "configs/p.yaml")


class Run:
    """One labelled dump run: the set, report, runtime, tracked adapters and the model."""

    def __init__(
        self,
        root: Path,
        snapshot: Path,
        *,
        reuse_vision_features: bool = True,
        segmentation_gpu_ids: tuple[int, ...] = (),
        **sections: dict[str, Any],
    ) -> None:
        self.root = root
        self.snapshot = snapshot
        self.count_set, self.report = sam_report(root, [words_case(0), foreign_case(1)])
        self.loaded = loaded_profile(root, **sections)
        document = sam_document(self.count_set)
        document["segmentation"]["reuse_vision_features"] = reuse_vision_features
        if segmentation_gpu_ids:
            # B3: a CUDA dump takes each device's budget from ``segmentation.resources``; the
            # host list and the managed VLM follow the same GPUs (R-132).
            ids = list(segmentation_gpu_ids)
            document["execution"].update(gpu_ids=ids, max_gpu_workers=len(ids))
            for section in ("segmentation", "vision"):
                resources = document[section]["resources"]
                budget = next(iter(resources["gpu_vram_budget_bytes"].values()))
                resources.update(gpu_ids=ids, gpu_vram_budget_bytes=dict.fromkeys(ids, budget))
        self.runtime = SimpleNamespace(
            settings=runtime(document),
            component_paths={"segmentation_snapshot": snapshot},
        )
        self.created: list[Sam3Adapter] = []
        self.unloaded: list[str] = []
        self.model = DumpModel()
        self.processor = DumpProcessor()

    def factory(self, config: Sam3AdapterConfig) -> Sam3Adapter:
        outer = self

        class Tracked(Sam3Adapter):
            def unload(self) -> None:
                outer.unloaded.append(config.device)
                super().unload()

        adapter = Tracked(config, runtime_loader=lambda _: (self.processor, self.model, torch))
        self.created.append(adapter)
        return adapter

    def go(self, **kwargs: Any) -> Any:
        return run_dump(
            paths=ProjectPaths(self.root),
            loaded=self.loaded,
            count_set=self.count_set,
            report=self.report,
            report_sha256="9" * 64,
            runtime=cast(Any, self.runtime),
            adapter_factory=self.factory,
            **kwargs,
        )

    @property
    def output(self) -> Path:
        return self.root / "runs" / "sweep" / "dump.jsonl"


def test_a_run_writes_a_complete_bound_dump_and_unloads_every_adapter(
    project_tmp: Path, snapshot: Path
) -> None:
    run = Run(project_tmp, snapshot)
    outcome = run.go()
    assert (outcome.status, outcome.images_written, outcome.images_failed) == ("complete", 3, 0)
    dump = read_dump(run.output, max_bytes=BIG)
    assert dump.complete and len(dump.images) == dump.header.images_planned == 3
    header = dump.header
    assert header.set_sha256 == set_digest(run.count_set)
    assert header.source_report.sha256 == "9" * 64 and header.profile_sha256 == run.loaded.sha256
    assert (header.model.dtype, header.model.devices) == ("float32", ("cpu",))
    assert header.model.floor_threshold == 0.3 and header.max_count == 32
    assert header.max_candidates == 100 and len(header.trials) == 8
    assert run.unloaded == ["cpu"] and all(not item.loaded for item in run.created)
    for image in dump.images.values():
        assert {item.phrase for item in image.queries} == {"cups", "cup"}


def test_a_failed_image_is_retried_then_recorded_and_the_rest_is_kept(
    project_tmp: Path, snapshot: Path
) -> None:
    run = Run(project_tmp, snapshot)

    def hook(_number: int, gray: str) -> None:
        if gray == "3":  # case-001's candidate image
            raise RuntimeError("labelled injected failure")

    run.model.hook = hook
    outcome = run.go()
    assert (outcome.status, outcome.images_written, outcome.images_failed) == ("incomplete", 2, 1)
    dump = read_dump(run.output, max_bytes=BIG)
    (error,) = dump.errors.values()
    assert (error.code, error.attempts) == ("dump_failed", 2)  # max_attempts from the profile
    assert error.detail == "RuntimeError: labelled injected failure"
    assert not dump.complete and dump.footer is not None and dump.footer.status == "incomplete"
    assert run.unloaded == ["cpu"]


def test_a_setup_failure_stops_the_run_unloaded_instead_of_failing_every_image(
    project_tmp: Path, snapshot: Path
) -> None:
    run = Run(project_tmp, snapshot)
    snapshot.rmdir()  # the adapter refuses with setup_required
    outcome = run.go()
    assert outcome.status == "failed" and outcome.reason == "setup_required"
    dump = read_dump(run.output, max_bytes=BIG)
    assert dump.footer is not None and dump.footer.status == "failed" and not dump.complete
    (error,) = dump.errors.values()  # the failing image keeps its evidence line
    assert error.code == "setup_required" and (error.detail or "").startswith("Sam3AdapterError: ")
    assert run.unloaded == ["cpu"]


def test_cancellation_drains_the_queue_unloads_and_marks_the_dump(
    project_tmp: Path, snapshot: Path
) -> None:
    run = Run(project_tmp, snapshot)
    stop = threading.Event()
    run.model.hook = lambda _number, _gray: stop.set()
    outcome = run.go(stop=stop)
    assert outcome.status == "cancelled" and outcome.images_written == 1
    dump = read_dump(run.output, max_bytes=BIG)
    assert dump.footer is not None and dump.footer.status == "cancelled" and not dump.complete
    assert run.unloaded == ["cpu"]


def test_a_passed_run_deadline_stops_dispatch_and_marks_the_dump_incomplete(
    project_tmp: Path, snapshot: Path
) -> None:
    run = Run(project_tmp, snapshot, dump={"run_deadline_seconds": 50.0})
    ticks = itertools.count()
    outcome = run.go(clock=lambda: next(ticks) * 100.0)
    assert outcome.status == "incomplete" and outcome.reason == "run_deadline_seconds passed"
    assert outcome.images_written == 0 and run.unloaded == ["cpu"]


def test_many_devices_run_images_in_parallel_and_all_are_unloaded(
    project_tmp: Path, snapshot: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # CPU stands in for the devices (no CUDA here): this proves the dynamic dispatch of the
    # queue to one worker per configured GPU, not multi-GPU execution.
    def cpu_move(value: Any, _device: str, dtype: Any) -> Any:
        return value.to(dtype=dtype) if value.is_floating_point() else value

    monkeypatch.setattr(dump_module, "move_tensor", cpu_move)
    run = Run(
        project_tmp,
        snapshot,
        segmentation_gpu_ids=(0, 1),
        dump={"device": "cuda", "gpu_ids": [0, 1]},
    )
    barrier = threading.Barrier(2, timeout=10)
    seen: list[str] = []

    def hook(number: int, _gray: str) -> None:
        if number <= 2:
            barrier.wait()  # both workers must be inside the model at once
        seen.append(threading.current_thread().name)

    run.model.hook = hook
    outcome = run.go()
    assert (outcome.status, outcome.images_written) == ("complete", 3)
    assert set(seen[:2]) == {"sam-dump-0", "sam-dump-1"}
    dump = read_dump(run.output, max_bytes=BIG)
    assert dump.header.model.devices == ("cuda:0", "cuda:1") and dump.complete
    assert sorted(run.unloaded) == ["cuda:0", "cuda:1"]


def test_a_refusal_before_the_first_line_loads_nothing_and_leaves_no_file(
    project_tmp: Path, snapshot: Path
) -> None:
    run = Run(project_tmp, snapshot)
    run.output.parent.mkdir(parents=True)
    run.output.write_bytes(b"keep")
    with pytest.raises(DumpRunError, match="already exists"):
        run.go()
    assert run.output.read_bytes() == b"keep" and run.created == []
    run.output.unlink()
    low = Run(project_tmp, snapshot, dump={"max_candidates": 32})  # max_count 32 needs 33
    with pytest.raises(DumpRunError, match="max_count"):
        low.go()
    assert not low.output.exists() and low.created == []


def test_a_tampered_image_is_refused_before_any_model_or_file(
    project_tmp: Path, snapshot: Path
) -> None:
    run = Run(project_tmp, snapshot)
    case = run.count_set.cases[1]
    (project_tmp / case.candidate_image).write_bytes(png(200, (SIDE, SIDE)))
    with pytest.raises(CountQualificationError, match="SHA-256"):
        run.go()
    assert run.created == [] and not run.output.exists()


def test_a_runtime_profile_without_the_sam_route_is_refused(
    project_tmp: Path, snapshot: Path
) -> None:
    run = Run(project_tmp, snapshot)
    block = run.runtime.settings.count_verification
    assert block is not None
    plain = SimpleNamespace(
        settings=SimpleNamespace(
            segmentation=run.runtime.settings.segmentation,
            count_verification=SimpleNamespace(sam=None),
        ),
        component_paths=run.runtime.component_paths,
    )
    run.runtime = plain
    with pytest.raises(DumpRunError, match="does not configure the sam count route"):
        run.go()
    assert replace(adapter_config(snapshot), dtype="float32").dtype == "float32"


# --- precision ownership: the first live dump refused every image without it ----------------


@pytest.fixture
def unowned_process(explicit_cudnn_test_baseline: None) -> None:
    """A fresh process as the CLI starts it: nobody owns the torch precision baseline yet.

    The autouse baseline fixture would hide a missing initialization; it restores its own
    state afterwards.
    """

    resources._TF32_OWNER = None
    resources._TF32_STARTED = False
    resources._TF32_POISONED = False
    resources._TF32_BASELINE = None
    resources._TF32_ACTIVE = None
    resources._TF32_LEASES = set()
    resources._TF32_USERS = 0


def test_the_adapter_alone_refuses_in_a_process_that_owns_no_precision_baseline(
    unowned_process: None, snapshot: Path
) -> None:
    work, data = image_work(("cups",))
    with pytest.raises(Sam3AdapterError) as error:
        dump_image(loaded_adapter(snapshot), work, data, SIDE, SIDE, inference())
    assert error.value.code == "unsupported_precision_baseline"


def test_the_run_takes_precision_ownership_itself_before_any_adapter(
    unowned_process: None, project_tmp: Path, snapshot: Path
) -> None:
    run = Run(project_tmp, snapshot)
    assert resources.current_precision_ownership() is None
    outcome = run.go()
    assert (outcome.status, outcome.images_written, outcome.images_failed) == ("complete", 3, 0)
    marker = resources.current_precision_ownership()
    assert marker is not None and marker["entrypoint"] == dump_module.PRECISION_ENTRYPOINT
    assert marker["policy"] is False  # allow_tf32 comes from the runtime profile


def test_a_process_owned_under_another_policy_refuses_before_any_file_or_adapter(
    unowned_process: None, project_tmp: Path, snapshot: Path
) -> None:
    resources.initialize_owned_torch_precision((True,), "cli", torch=torch)  # a TF32 process
    run = Run(project_tmp, snapshot)
    with pytest.raises(DumpRunError, match="precision ownership was refused"):
        run.go()
    assert not run.output.exists() and run.created == []


def test_an_unowned_precision_stops_the_run_at_the_first_image_with_its_evidence(
    unowned_process: None, project_tmp: Path, snapshot: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Without ownership every image would fail the same way: the run halts instead of
    # retrying all of them, and the first image's error line says why.
    monkeypatch.setattr(dump_module, "initialize_owned_torch_precision", lambda *a, **k: None)
    run = Run(project_tmp, snapshot)
    outcome = run.go()
    assert outcome.status == "failed" and outcome.reason == "unsupported_precision_baseline"
    assert outcome.images_failed == 1 and outcome.images_written == 0
    dump = read_dump(run.output, max_bytes=BIG)
    (error,) = dump.errors.values()
    assert error.attempts == 1 and "process does not own this policy" in (error.detail or "")
    assert run.unloaded == ["cpu"]


# --- error text -----------------------------------------------------------------------------------


def test_an_image_error_line_keeps_detail_within_the_record_bound(project_tmp: Path) -> None:
    path = project_tmp / "d.jsonl"
    error = {"type": "image_error", "image_sha256": "b" * 64, "code": "x", "attempts": 2}
    footer = {**FOOTER, "status": "incomplete", "images_written": 0, "images_failed": 1}
    write_dump(path, [header_document(), {**error, "detail": "ValueError: bad"}, footer])
    assert read_dump(path, max_bytes=BIG).errors["b" * 64].detail == "ValueError: bad"
    write_dump(path, [header_document(), {**error, "detail": "x" * (MAX_ERROR_DETAIL + 1)}, footer])
    with pytest.raises(DumpError, match="line 2 is invalid"):
        read_dump(path, max_bytes=BIG)


def test_the_detail_names_the_exception_class_and_is_cut_to_the_record_bound() -> None:
    assert dump_module.error_detail(ValueError("bad value")) == "ValueError: bad value"
    assert len(dump_module.error_detail(RuntimeError("y" * 5000))) == MAX_ERROR_DETAIL


def test_a_refusal_names_the_subject_every_cause_and_the_failing_fields_not_their_values() -> None:
    from pydantic import BaseModel, ConfigDict, StrictInt, ValidationError

    from image_correction.config import ConfigurationError

    class Strict(BaseModel):
        model_config = ConfigDict(extra="forbid")
        count: StrictInt

    text = ""
    try:
        Strict.model_validate({"count": "SECRET-INPUT", "stray": "SECRET-EXTRA"})
    except ValidationError as cause:
        try:
            raise ConfigurationError("configuration did not pass validation") from cause
        except ConfigurationError as error:
            text = refusal_text(error, "refused at runtime profile configs/evaluation/x.yaml")
    assert text.startswith("refused at runtime profile configs/evaluation/x.yaml: ")
    assert "configuration did not pass validation" in text
    assert "field count:" in text and "field stray:" in text
    assert "SECRET" not in text
    assert refusal_text(ValueError("outer"), "the dump") == "the dump: outer"


def test_the_dump_script_names_the_runtime_profile_and_field_that_failed(
    project_tmp: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib.util
    import sys

    preflight_gate_passes(monkeypatch)  # the gate has its own tests; this one reads the loader

    bad = project_tmp / "configs" / "evaluation" / "bad-runtime.yaml"
    bad.parent.mkdir(parents=True)
    bad.write_text("schema_version: 1\nbogus_field: SECRET-INPUT\n", encoding="utf-8")
    loaded_profile(project_tmp, inputs={"runtime_profile": "configs/evaluation/bad-runtime.yaml"})
    spec = importlib.util.spec_from_file_location(
        "script_sam_count_dump_bad", ROOT / "scripts" / "sam_count_dump.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    code = module.main(
        [
            "--project-root",
            str(project_tmp),
            "--config",
            "configs/p.yaml",
            "--confirm-live",
            "--preflight-profile",
            DOUBLE_PROFILE,
        ]
    )
    message = json.loads(capsys.readouterr().err)["error"]
    assert code == 2
    assert "runtime profile configs/evaluation/bad-runtime.yaml" in message
    assert "SECRET" not in message and message != "refused at runtime profile"
    assert ": " in message.split("bad-runtime.yaml", 1)[1]  # the reason follows the file


# --- a dead worker is never a finished run (review F1), the poll interval and the vision cache ----


def run_guarded(run: Run, **kwargs: Any) -> Any:
    """Run the dump on a daemon thread so a hang fails the test instead of the whole suite."""

    box: dict[str, Any] = {}

    def target() -> None:
        try:
            box["outcome"] = run.go(**kwargs)
        except BaseException as error:  # the test inspects what the run raised
            box["error"] = error

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(timeout=20)
    assert not thread.is_alive(), "the dump hung"
    if "error" in box:
        raise box["error"]
    return box["outcome"]


QUEUES = [{}, {"queue_depth": 1, "queue_poll_seconds": 0.01}]


def failing_writer(monkeypatch: pytest.MonkeyPatch, kinds: tuple[str, ...]) -> None:
    original = dump_module._Writer.write

    def write(self: Any, record: Any) -> None:
        if record.type in kinds:
            raise OSError("labelled disk full")
        original(self, record)

    monkeypatch.setattr(dump_module._Writer, "write", write)


@pytest.mark.parametrize("queue_cfg", QUEUES, ids=["default-queue", "depth-1"])
def test_a_write_error_in_the_worker_fails_the_run_instead_of_ending_it_empty(
    project_tmp: Path,
    snapshot: Path,
    monkeypatch: pytest.MonkeyPatch,
    queue_cfg: dict[str, Any],
) -> None:
    failing_writer(monkeypatch, ("image",))
    run = Run(project_tmp, snapshot, dump=queue_cfg)
    outcome = run_guarded(run)
    assert outcome.status == "failed" and outcome.images_written == 0
    assert (outcome.reason or "").startswith("worker_crashed: OSError: labelled disk full")
    dump = read_dump(run.output, max_bytes=BIG)
    assert dump.footer is not None and dump.footer.status == "failed" and not dump.complete
    assert run.unloaded == ["cpu"] and all(not item.loaded for item in run.created)


@pytest.mark.parametrize("queue_cfg", QUEUES, ids=["default-queue", "depth-1"])
def test_a_writer_that_cannot_close_the_dump_raises_after_unloading(
    project_tmp: Path,
    snapshot: Path,
    monkeypatch: pytest.MonkeyPatch,
    queue_cfg: dict[str, Any],
) -> None:
    failing_writer(monkeypatch, ("image", "image_error", "footer"))
    run = Run(project_tmp, snapshot, dump=queue_cfg)
    with pytest.raises(OSError, match="labelled disk full"):
        run_guarded(run)
    assert run.unloaded == ["cpu"] and all(not item.loaded for item in run.created)


@pytest.mark.parametrize("queue_cfg", QUEUES, ids=["default-queue", "depth-1"])
def test_a_worker_that_vanishes_without_a_trace_fails_the_run(
    project_tmp: Path,
    snapshot: Path,
    monkeypatch: pytest.MonkeyPatch,
    queue_cfg: dict[str, Any],
) -> None:
    class Vanishing(threading.Thread):
        def run(self) -> None:  # exits at once, never takes an image or a sentinel
            return

    fake = SimpleNamespace(Thread=Vanishing, Event=threading.Event, Lock=threading.Lock)
    monkeypatch.setattr(dump_module, "threading", fake)
    run = Run(project_tmp, snapshot, dump=queue_cfg)
    outcome = run_guarded(run)
    assert (outcome.status, outcome.reason) == ("failed", dump_module.WORKER_EXITED)
    assert outcome.images_written == 0 and run.unloaded == ["cpu"]
    dump = read_dump(run.output, max_bytes=BIG)
    assert dump.footer is not None and dump.footer.status == "failed" and not dump.complete


@pytest.mark.parametrize("queue_cfg", QUEUES, ids=["default-queue", "depth-1"])
def test_a_worker_that_vanishes_while_the_producer_waits_fails_the_run(
    project_tmp: Path, snapshot: Path, monkeypatch: pytest.MonkeyPatch, queue_cfg: dict[str, Any]
) -> None:
    class Idle(threading.Thread):
        def run(self) -> None:  # takes nothing, then exits without a sentinel or an exception
            time.sleep(0.5)

    fake = SimpleNamespace(Thread=Idle, Event=threading.Event, Lock=threading.Lock)
    monkeypatch.setattr(dump_module, "threading", fake)
    # The default queue takes every image and the sentinel, so only the run's end can notice;
    # depth 1 leaves the producer blocked in put until the worker is gone.
    run = Run(project_tmp, snapshot, dump=queue_cfg)
    outcome = run_guarded(run)
    assert (outcome.status, outcome.reason) == ("failed", dump_module.WORKER_EXITED)
    assert outcome.images_written == 0 and run.unloaded == ["cpu"]


def test_the_queue_poll_interval_is_the_profile_value(
    project_tmp: Path, snapshot: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    timeouts: list[float | None] = []

    class Spy(queue.Queue):  # type: ignore[type-arg]
        def put(self, item: Any, block: bool = True, timeout: float | None = None) -> None:
            timeouts.append(timeout)
            super().put(item, block, timeout)

    monkeypatch.setattr(
        dump_module, "queue", SimpleNamespace(Queue=Spy, Full=queue.Full, Empty=queue.Empty)
    )
    run = Run(project_tmp, snapshot, dump={"queue_poll_seconds": 0.5})
    outcome = run_guarded(run)
    assert outcome.status == "complete"
    assert timeouts and set(timeouts) == {0.5}  # images and the sentinel


def test_the_vision_features_are_reused_only_when_the_runtime_profile_says_so(
    project_tmp: Path, snapshot: Path
) -> None:
    cached = Run(project_tmp, snapshot)
    assert cached.go().status == "complete"
    assert cached.model.calls > 0 and cached.model.pixel_calls == 0
    assert cached.model.vision_calls == cached.model.calls
    (project_tmp / "runs" / "sweep" / "dump.jsonl").unlink()
    fresh = Run(project_tmp, snapshot, reuse_vision_features=False)
    outcome = fresh.go()
    assert (outcome.status, outcome.images_written) == ("complete", 3)
    assert fresh.model.calls > 0 and fresh.model.vision_calls == 0
    assert fresh.model.pixel_calls == fresh.model.calls
