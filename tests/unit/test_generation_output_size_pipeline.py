"""R3-GEN-SIZE-REF at service level: the first reference the generator receives sets the size.

Labelled doubles only (``ScriptedStages`` stands in for every model, no GPU, no network); the
reference reads, the send plan, the fit and the record are the real code on real PNG bytes.
The size follows the first SENT reference (after verification, the R-225 trim and the send
plan), an explicit request geometry wins, and a job without a sent reference keeps the
configured default (decisions 467, 470, 472).
"""

from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from image_correction import generation_pipeline
from image_correction.config import GenerationOutputSizeSettings
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_output_size import (
    OUTPUT_SIZE_UNFITTABLE,
    REASON_EXPLICIT,
    REASON_FIRST_REFERENCE,
    REASON_FIXED,
    REASON_NO_REFERENCE,
    OutputGeometry,
    OutputSizeError,
    output_size_problem,
)
from image_correction.generation_pipeline import PromptOutcome
from image_correction.generation_registry import GenerationCall
from scripts.r3_e2e import preflight_check as pf
from tests.unit.auto_reference_doubles import Ref
from tests.unit.generation_pipeline_doubles import make_service, pipeline_settings
from tests.unit.test_generation_pipeline_failures import (
    PAIR,
    dated,
    finished,
    retrieval_setup,
)
from tests.unit.test_generation_pipeline_runtime import context as runtime_context
from tests.unit.test_generation_pipeline_runtime import stages as runtime_stages
from tests.unit.test_generation_reference_send import (
    SEND,
    _family_clone,
    _resume_setup,
    encode,
    sized_setup,
)
from tests.unit.test_generation_reference_verification import verdicts
from tests.unit.test_generation_reference_verification_pipeline import (
    scripted,
    verifying_setup,
)
from tests.unit.test_generation_resume_pipeline import DATED, crash, job_of, restart
from tests.unit.test_generation_retrieval import _keyword_set

State = GenerationJobState
SRC = Path(__file__).resolve().parents[2] / "src" / "image_correction"
DONE = {State.COMPLETED, State.COMPLETED_UNVERIFIED}
BUNDLE = {"cat-1": (4096, 2430), "hat-1": (1000, 1000), "cat-2": (1000, 1000)}


def geometry_of(stages: Any) -> list[OutputGeometry | None]:
    return [context.output_geometry for context in stages.calls["generate_call"]]


def with_output_size(settings_: Any, **updates: Any) -> Any:
    block = settings_.output_size.model_copy(update=updates)
    return settings_.model_copy(update={"output_size": block})


@pytest.mark.asyncio
async def test_example_1_the_first_auto_reference_sets_the_size_the_generator_is_called_with(
    tmp_path: Path,
) -> None:
    settings_, stages, _ = sized_setup(BUNDLE)
    service, _, _ = dated(tmp_path, settings_, stages)
    job = await finished(service, n=1)
    assert job.state in DONE, job.record
    document = job.record["output_size"]
    assert output_size_problem(document) is None
    assert document["reason"] == REASON_FIRST_REFERENCE and document["size"] == "1328x784"
    assert document["source"]["kind"] == "auto_reference"
    sent = job.record["reference_send"]["sent"][0]
    assert document["source"]["reference_asset_id"] == sent["reference_asset_id"]
    assert document["source"]["original_sha256"] == sent["original_sha256"]
    # The ORIGINAL oriented frame, not the 1 MP downscaled send copy.
    assert (document["source"]["width"], document["source"]["height"]) == (4096, 2430)
    assert (sent["sent_width"], sent["sent_height"]) != (4096, 2430)
    contexts = stages.calls["generate_call"]
    assert geometry_of(stages) == [OutputGeometry(None, "1328x784")] * len(contexts)
    assert contexts[0].submission.size == "1024x1024"  # the admitted default is untouched
    assert job.record["generation"]["produced"] >= 1
    # The preflight binds the size record to the first sent reference of the send record.
    send = job.record["reference_send"]
    assert pf._output_size_source_problem(document, send) is None
    # Every identity field of the first sent reference is bound, one at a time.
    first = send["sent"][0]
    for changed in (
        {"reference_asset_id": "asset-other"},
        {"original_sha256": "0" * 64},
        {"original_width": first["original_width"] + 1},
        {"original_height": first["original_height"] + 1},
        {"source_roster_index": first["source_roster_index"] + 1},
    ):
        other = {**send, "sent": [{**first, **changed}, *send["sent"][1:]]}
        assert pf._output_size_source_problem(document, other) == (
            "source_is_not_the_first_sent_reference"
        ), changed
    # A self-hosted job always has the send record; without it the source cannot be proven.
    assert pf._output_size_source_problem(document, None) == "source_without_send_record"
    self_hosted = {"generator_route": "self_hosted"}
    assert pf._output_size_source_problem(document, None, self_hosted) == (
        "source_without_send_record"
    )
    await service.aclose()


@pytest.mark.asyncio
async def test_a_hosted_job_binds_its_size_to_the_head_of_the_verified_trim(
    tmp_path: Path,
) -> None:
    """A hosted route has no send record, so the head of the verified trim binds it."""

    settings_, stages, _ = sized_setup(BUNDLE, family=None)
    service, _, _ = dated(tmp_path, settings_, stages)
    job = await finished(service, n=1)
    assert job.state in DONE and "reference_send" not in job.record
    record = {**job.record, "generator_route": "cloud"}
    document = record["output_size"]
    trim_sent = record["retrieval"]["reference_trim"]["sent"]
    assert len(trim_sent) >= 2 and document["source"]["reference_asset_id"] == trim_sent[0]
    assert pf._output_size_source_problem(document, None, record) is None
    wrong = "source_is_not_the_first_sent_reference"
    for changed in (
        {"reference_asset_id": trim_sent[1]},
        {"verified_roster_index": 2},
        {"ordinal": 2},
    ):
        moved = {**document, "source": {**document["source"], **changed}}
        assert pf._output_size_source_problem(moved, None, record) == wrong, changed
    await service.aclose()


SIZED_REFS = {
    "cat": [
        Ref("cat-1", 0.9, width=4096, height=2430),
        Ref("cat-2", 0.8, width=1000, height=1000),
    ],
    "hat": [Ref("hat-1", 0.85, width=1000, height=1000)],
}


async def verified_hosted_job(
    tmp_path: Path, answer: Any = None, refs: Any = None, **verification: Any
) -> dict[str, Any]:
    """A REAL pipeline job with the reference verification stage, taken as a hosted record.

    The retrieved refs are cat-1, hat-1, cat-2 (roster 1..3) unless ``refs`` re-orders them; the
    scripted VLM answers ``answer`` (default: keep all). The generator has no reference family,
    so the job has no send record, and the route label is the only difference to a hosted job."""

    keyword_set = _keyword_set(PAIR)
    cat, hat = (item.requirement_id for item in keyword_set.keywords)
    chosen = refs or SIZED_REFS
    settings_, stages = verifying_setup({cat: chosen["cat"], hat: chosen["hat"]}, **verification)
    stages.reference_max_pixels = SEND.max_decode_pixels  # the 4096x2430 original is readable
    if answer is not None:
        scripted(stages).answer = answer
    service, _, _ = dated(tmp_path, settings_, stages)
    job = await finished(service, n=1)
    await service.aclose()
    assert job.state in DONE and "reference_send" not in job.record, job.record
    return {**job.record, "generator_route": "cloud"}


def source_problem(record: dict[str, Any], asset: str | None = None) -> str | None:
    document = record["output_size"]
    if asset is not None:
        document = {**document, "source": {**document["source"], "reference_asset_id": asset}}
    return pf._output_size_source_problem(document, None, record)


WRONG = "source_is_not_the_first_sent_reference"


@pytest.mark.asyncio
async def test_a_hosted_job_whose_first_retrieved_asset_was_dropped_follows_the_trim_head(
    tmp_path: Path,
) -> None:
    """D1: `reference_trim.sent` is written after verification, so it is already the kept list;
    the verdicts are keyed by the retrieved roster and are never walked against it."""

    record = await verified_hosted_job(tmp_path, verdicts(R1="drop_conflict"))
    assert record["reference_verification"]["verdicts"]["R1"] == "drop_conflict"
    sent = record["retrieval"]["reference_trim"]["sent"]
    assert sent == ["asset-hat-1", "asset-cat-2"]
    source = record["output_size"]["source"]
    assert source["reference_asset_id"] == "asset-hat-1" and source["verified_roster_index"] == 1
    assert record["output_size"]["reason"] == REASON_FIRST_REFERENCE
    assert source_problem(record) is None
    assert source_problem(record, "asset-cat-2") == WRONG
    assert source_problem(record, "asset-cat-1") == WRONG  # the dropped asset cannot lead


@pytest.mark.asyncio
async def test_a_hosted_job_with_the_verification_off_follows_the_trim_head(
    tmp_path: Path,
) -> None:
    record = await verified_hosted_job(tmp_path, mode="off")
    assert record["retrieval"]["reference_trim"]["sent"][0] == "asset-cat-1"
    assert record["output_size"]["source"]["reference_asset_id"] == "asset-cat-1"
    assert source_problem(record) is None
    assert source_problem(record, "asset-hat-1") == WRONG


@pytest.mark.asyncio
async def test_a_hosted_job_whose_references_were_all_dropped_has_no_source_to_forge(
    tmp_path: Path,
) -> None:
    record = await verified_hosted_job(
        tmp_path, verdicts(R1="drop_conflict", R2="drop_conflict", R3="drop_conflict")
    )
    assert record["retrieval"]["reference_trim"]["sent"] == []
    document = record["output_size"]
    assert document["source"] is None and document["reason"] == REASON_NO_REFERENCE
    assert pf._output_size_source_problem(document, None, record) is None
    forged = {
        **document,
        "source": {"reference_asset_id": "asset-cat-1", "verified_roster_index": 1, "ordinal": 1},
    }
    assert pf._output_size_source_problem(forged, None, record) == WRONG


@pytest.mark.parametrize(
    ("drops", "head"),
    [
        ((), "asset-cat-1"),
        (("R2",), "asset-cat-1"),
        (("R1",), "asset-hat-1"),
        (("R1", "R2"), "asset-cat-2"),
    ],
)
@pytest.mark.asyncio
async def test_a_hosted_job_with_a_renumbered_roster_follows_the_trim_head(
    tmp_path: Path, drops: tuple[str, ...], head: str
) -> None:
    """Drops renumber the roster (cat-1, hat-1, cat-2 as R1..R3), so the head of the verified
    trim is at verified roster 1 whatever retrieved roster index it came from."""

    answer = verdicts(**dict.fromkeys(drops, "drop_conflict"))
    record = await verified_hosted_job(tmp_path, answer)
    sent = record["retrieval"]["reference_trim"]["sent"]
    assert len(sent) == 3 - len(drops) and sent[0] == head
    source = record["output_size"]["source"]
    assert source["reference_asset_id"] == head and source["verified_roster_index"] == 1
    assert source_problem(record) is None
    for other in {"asset-cat-1", "asset-hat-1", "asset-cat-2"} - {head}:
        assert source_problem(record, other) == WRONG, other


@pytest.mark.asyncio
async def test_the_production_generate_call_sends_the_decided_size_not_the_admitted_one() -> None:
    """The real ``generate_call`` (labelled fake clients) reads ``output_geometry`` first."""

    built, text, reference = runtime_stages()
    decided = replace(runtime_context(), output_geometry=OutputGeometry(None, "1328x784"))
    await built.generate_call(decided, GenerationCall(seed=3, n=1), "prompt", ())
    await built.generate_call(decided, GenerationCall(seed=4, n=1), "prompt", (b"one",))
    assert text.calls[0][1]["size"] == reference.calls[0][1]["size"] == "1328x784"
    await built.generate_call(runtime_context(), GenerationCall(seed=5, n=1), "prompt", ())
    assert text.calls[1][1]["size"] == "1024x1024"  # no decision: the admitted size


@pytest.mark.asyncio
async def test_the_next_sent_reference_decides_when_the_first_verified_one_is_not_sent(
    tmp_path: Path,
) -> None:
    palette = encode(Image.new("P", (1600, 1200), 3))  # cannot be resized: left out of the send
    cat, hat = (item.requirement_id for item in _keyword_set(PAIR).keywords)
    refs = {
        cat: [
            Ref("cat-1", 0.9, width=1600, height=1200, data=palette),
            Ref("cat-2", 0.8, width=800, height=800),
        ],
        hat: [Ref("hat-1", 0.85, width=1200, height=1600)],
    }
    settings_, stages, _ = retrieval_setup(refs)
    stages.reference_family = "flux2"
    stages.reference_max_pixels = SEND.max_decode_pixels
    service, _, _ = dated(tmp_path, settings_, stages)
    job = await finished(service, n=1)
    assert job.state in DONE, job.record
    dropped = job.record["reference_send"]["dropped"]
    assert [item["source_roster_index"] for item in dropped] == [1]
    document = job.record["output_size"]
    sent = job.record["reference_send"]["sent"][0]
    assert document["source"]["reference_asset_id"] == sent["reference_asset_id"]
    assert document["source"]["reference_asset_id"] != dropped[0]["reference_asset_id"]
    assert document["source"]["verified_roster_index"] == sent["source_roster_index"] == 2
    assert document["source"]["ordinal"] == 1  # its place in the send roster
    assert (document["source"]["width"], document["source"]["height"]) == (1200, 1600)
    assert document["size"] == "880x1168"  # 3:4 at the ceiling, not the dropped image's 4:3
    await service.aclose()


@pytest.mark.asyncio
async def test_a_generator_without_a_reference_family_still_follows_its_first_reference(
    tmp_path: Path,
) -> None:
    settings_, stages, _ = sized_setup(BUNDLE, family=None)
    service, _, _ = dated(tmp_path, settings_, stages)
    job = await finished(service, n=1)
    assert job.state in DONE and "reference_send" not in job.record
    document = job.record["output_size"]
    assert document["size"] == "1328x784" and document["source"]["verified_roster_index"] == 1
    await service.aclose()


@pytest.mark.asyncio
async def test_a_job_whose_references_are_not_sent_keeps_the_configured_default_size(
    tmp_path: Path,
) -> None:
    settings_, stages, _ = sized_setup(BUNDLE)
    stages.prompt_override = PromptOutcome(
        generator_prompt=PAIR,
        enhanced_prompt=None,
        send_references=False,
        cap_reasons=(),
        enhancer_saw=(),
        lineage={"double": True},
    )
    service, _, _ = dated(tmp_path, settings_, stages)
    job = await finished(service, n=1)
    assert job.state in DONE, job.record
    document = job.record["output_size"]
    assert document["reason"] == REASON_NO_REFERENCE and document["source"] is None
    assert geometry_of(stages) == [None]
    assert stages.calls["generate_call"][0].submission.size == "1024x1024"
    await service.aclose()


@pytest.mark.asyncio
async def test_a_job_with_no_reference_at_all_keeps_the_configured_default_size(
    tmp_path: Path,
) -> None:
    service, stages, _ = make_service(tmp_path)
    job = await finished(service, n=1)
    assert job.state in DONE, job.record
    document = job.record["output_size"]
    assert document["reason"] == REASON_NO_REFERENCE and document["applied"] is False
    assert geometry_of(stages) == [None]
    await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "request_fields",
    [
        {"size": "1024x1024"},
        {"size": "768x1152"},
        {"aspect_ratio": "16:9"},
        {"aspect_ratio": "1:1"},
    ],
)
async def test_example_4_an_explicit_size_or_aspect_ratio_wins_over_the_references(
    tmp_path: Path, request_fields: dict[str, str]
) -> None:
    settings_, stages, _ = sized_setup(BUNDLE)
    service, _, _ = dated(tmp_path, settings_, stages)
    job = await finished(service, n=1, **request_fields)
    assert job.state in DONE, job.record
    document = job.record["output_size"]
    assert document["reason"] == REASON_EXPLICIT and document["explicit"] is True
    assert document["applied"] is False and geometry_of(stages) == [None]
    submission = stages.calls["generate_call"][0].submission
    if "size" in request_fields:
        assert submission.size == request_fields["size"] and submission.aspect_ratio is None
    else:  # the generator's own table serves the named ratio
        served = {"16:9": "1280x720", "1:1": "1024x1024"}[request_fields["aspect_ratio"]]
        assert submission.aspect_ratio == request_fields["aspect_ratio"]
        assert submission.size == served
    await service.aclose()


@pytest.mark.asyncio
async def test_the_fixed_policy_keeps_the_default_size_with_references(tmp_path: Path) -> None:
    settings_, stages, _ = sized_setup(BUNDLE)
    fixed = with_output_size(settings_, policy="fixed")
    stages.settings = fixed
    service, _, _ = dated(tmp_path, fixed, stages)
    job = await finished(service, n=1)
    assert job.state in DONE, job.record
    assert job.record["output_size"]["reason"] == REASON_FIXED
    assert geometry_of(stages) == [None]
    await service.aclose()


@pytest.mark.asyncio
async def test_a_non_default_budget_and_an_enabled_clamp_change_the_size_the_job_gets(
    tmp_path: Path,
) -> None:
    panorama = {"cat-1": (3000, 1000), "hat-1": (1000, 1000), "cat-2": (1000, 1000)}
    settings_, stages, _ = sized_setup(panorama)
    clamp = {"enabled": True, "min": "1:2", "max": "2:1"}
    clamped = with_output_size(
        settings_,
        aspect_clamp=settings_.output_size.aspect_clamp.model_copy(update=clamp),
    )
    stages.settings = clamped
    service, _, _ = dated(tmp_path, clamped, stages)
    job = await finished(service, n=1)
    document = job.record["output_size"]
    assert document["size"] == "1440x720"
    assert document["clamp"] == {
        "applied": True,
        "original_aspect": "3:1",
        "clamped_aspect": "2:1",
    }
    await service.aclose()
    # Clamp off (the committed default): the panorama keeps its aspect, bound by the backend.
    settings_, stages, _ = sized_setup(panorama)
    service, _, _ = dated(tmp_path / "off", settings_, stages)
    job = await finished(service, n=1)
    document = job.record["output_size"]
    assert document["clamp"] is None and document["fit"]["side_limited"] is True
    assert document["size"] == "1536x512" and document["fit"]["unconstrained_size"] != "1536x512"
    await service.aclose()
    smaller = with_output_size(settings_, pixel_budget=262_144)
    stages.settings = smaller
    service, _, _ = dated(tmp_path / "small", smaller, stages)
    job = await finished(service, n=1, key="key-2")
    width, height = (int(side) for side in job.record["output_size"]["size"].split("x"))
    assert width * height <= 262_144
    await service.aclose()


@pytest.mark.asyncio
async def test_a_size_that_cannot_be_fitted_fails_the_job_before_the_generator_is_called(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(**_kwargs: Any) -> None:
        raise OutputSizeError(OUTPUT_SIZE_UNFITTABLE)

    monkeypatch.setattr(generation_pipeline, "plan_output_size", refuse)
    settings_, stages, _ = sized_setup(BUNDLE)
    service, _, _ = dated(tmp_path, settings_, stages)
    job = await finished(service, n=1)
    assert job.state is State.FAILED and job.reason_code == OUTPUT_SIZE_UNFITTABLE
    assert "generate_call" not in stages.names()
    await service.aclose()


@pytest.mark.asyncio
async def test_a_geometry_that_differs_from_the_record_fails_the_job_before_the_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(generation_pipeline, "geometry_matches", lambda *_args: False)
    settings_, stages, _ = sized_setup(BUNDLE)
    service, _, _ = dated(tmp_path, settings_, stages)
    job = await finished(service, n=1)
    assert job.state is State.FAILED and job.reason_code == "output_size_binding_mismatch"
    assert "generate_call" not in stages.names()
    await service.aclose()


@pytest.mark.asyncio
async def test_a_resumed_job_keeps_its_size_and_a_changed_profile_refuses_the_resume(
    tmp_path: Path,
) -> None:
    settings_, stages, _ = _resume_setup("flux2", BUNDLE)
    crashed = await crash(
        tmp_path / "same", at="generate2", stages=stages, settings=settings_, service_kwargs=DATED
    )
    before = dict(job_of(crashed).record["output_size"])
    service, second, recovered = await restart(
        crashed, tmp_path / "same", stages=_family_clone(stages, settings_, "flux2"), **DATED
    )
    assert recovered == () and job_of(crashed).state is State.COMPLETED
    assert job_of(crashed).record["output_size"]["sha256"] == before["sha256"]
    assert geometry_of(second) == [OutputGeometry(None, "1328x784")] * len(geometry_of(second))
    await service.aclose()

    settings_, stages, _ = _resume_setup("flux2", BUNDLE)
    crashed = await crash(
        tmp_path / "changed",
        at="generate2",
        stages=stages,
        settings=settings_,
        service_kwargs=DATED,
    )
    changed = with_output_size(settings_, pixel_budget=524_288)
    crashed.settings = changed
    again = _family_clone(stages, changed, "flux2")
    service, _second, _recovered = await restart(
        crashed, tmp_path / "changed", stages=again, **DATED
    )
    job = job_of(crashed)
    assert job.state is State.FAILED and job.reason_code == "output_size_changed"
    assert "generate_call" not in again.names()
    await service.aclose()


def test_example_5_no_edit_or_correction_module_reads_the_output_size() -> None:
    """An edit keeps its source size: only the generation pipeline imports the size rule."""

    importers = set()
    for path in SRC.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == (
                "image_correction.generation_output_size"
            ):
                importers.add(path.name)
    assert importers == {"generation_pipeline.py"}


def test_the_committed_block_is_the_validated_model() -> None:
    assert isinstance(pipeline_settings().output_size, GenerationOutputSizeSettings)
