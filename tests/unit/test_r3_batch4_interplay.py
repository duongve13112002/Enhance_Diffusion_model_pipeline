"""R3-BATCH4: the reference send plan, the recorded roster and the preflight agree after a drop.

The send plan renumbers the survivors 1..N, the runtime composes the roster from them, and the
digest-bound ``reference_trim`` still lists every retrieved reference. Invariant under test: the
preflight binds the roster to the trim LESS the plan's left-out references, in send order, and
refuses a roster that names a left-out reference or lacks a sent one. Real planner, real runtime
prompt preparation and real preflight; only the enhancer and the stage clients are doubles.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
import yaml
from PIL import Image

from image_correction.generation_prompt_composition import compose_prompt, roster_basis
from image_correction.generation_reference_send import plan_reference_send
from image_correction.prompt_enhancement import EnhancementResult
from scripts.r3_e2e import preflight_check as pf
from tests.support.tracked_configs import tracked_configs
from tests.unit.generation_retrieval_doubles import reference_record
from tests.unit.test_generation_pipeline_runtime import (
    PROMPT_TAGS,
    FakeEnhancer,
    context,
    stages,
    tags_plan,
)
from tests.unit.test_generation_reference_send import encode, gradient, send_settings
from tests.unit.test_r3_e2e_preflight import run, write_json
from tests.unit.test_r3_e2e_preflight_fallback import REASON, fallback_dir, prompt_of

A = encode(gradient(1600, 1200))
SQUARE = encode(gradient(1000, 1000))
THIRD = encode(Image.new("RGB", (1600, 1200), (5, 6, 7)))
EXIF = Image.Exif()
EXIF[274] = 6
ORIENTED = encode(gradient(1600, 1200), "JPEG", exif=EXIF)  # needs resizing: not decodable


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def bundle_of(datas: list[bytes]) -> tuple[tuple[Any, ...], dict[str, bytes]]:
    records = tuple(
        reference_record(index, f"hat{index}").model_copy(update={"blob_id": sha(data)})
        for index, data in enumerate(datas, start=1)
    )
    return records, {sha(data): data for data in datas}


async def runtime_roster(plan_records: tuple[Any, ...], images: dict[str, bytes]) -> Any:
    """The prompt outcome the runtime writes for a fallback rewrite over the planned references."""

    enhancer = FakeEnhancer(result=EnhancementResult(None, {"reason": REASON}))
    built, _, _ = stages(enhancer=enhancer)
    return await built.prepare_prompt(context(), tags_plan(), plan_records, images)


def with_plan(job_dir: Path, plan: Any, *, transmitted: bool = True) -> None:
    path = job_dir / "job.json"
    job = pf._read_json(path, 1 << 20)
    job["record"]["reference_send"] = {**plan.document, "transmitted": transmitted}
    write_json(path, job)


async def planned_job(
    tmp_path: Path, datas: list[bytes], policy: str, *, basis_of_bundle: bool = False
) -> tuple[Path, Any]:
    records, images = bundle_of(datas)
    plan = plan_reference_send(records, images, send_settings(size_policy=policy), family="flux2")
    outcome = await runtime_roster(plan.records, images)
    assert outcome.send_references
    basis = outcome.lineage["roster"]
    generator_text = outcome.generator_prompt
    if basis_of_bundle:  # the pre-fix reading: a roster over the bundle's original numbering
        basis = roster_basis(records, "image_n")
        generator_text = compose_prompt(PROMPT_TAGS, "\n".join(_lines(records)))
    job_dir = fallback_dir(
        tmp_path,
        trim_ids=tuple(item.reference_asset_id for item in records),
        original=PROMPT_TAGS,
        plan_text=PROMPT_TAGS,
        generator_text=generator_text,
        basis=basis,
        send=True,
    )
    with_plan(job_dir, plan)
    return job_dir, plan


def _lines(records: tuple[Any, ...]) -> list[str]:
    return [f"Image {index} shows the {item.subject}." for index, item in enumerate(records, 1)]


CASES = [
    pytest.param([A, SQUARE, THIRD], "keep_first_size", ["asset-1", "asset-3"], id="keep_first"),
    pytest.param([A, ORIENTED, THIRD], "per_reference", ["asset-1", "asset-3"], id="unresizable"),
    pytest.param([ORIENTED, A, SQUARE], "per_reference", ["asset-2", "asset-3"], id="first_drops"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("datas", "policy", "survivors"), CASES)
async def test_the_roster_of_the_renumbered_survivors_binds_to_the_trim_less_the_drops(
    tmp_path: Path, datas: list[bytes], policy: str, survivors: list[str]
) -> None:
    job_dir, plan = await planned_job(tmp_path, datas, policy)
    assert [item["reference_asset_id"] for item in plan.sent] == survivors
    assert [item["roster_index"] for item in plan.sent] == [1, 2]
    assert plan.dropped  # the precondition: the trim lists more than the roster
    verdict = run(job_dir)
    assert verdict["checks"]["prompt"]["status"] == "pass", verdict["failures"]
    assert verdict["checks"]["prompt"]["detail"]["outcome"] == "prompt_fallback_composed"
    assert verdict["checks"]["references"]["status"] == "pass", verdict["failures"]
    trim = pf._read_json(job_dir / "job.json", 1 << 20)["record"]["retrieval"]["reference_trim"]
    assert len(trim["sent"]) == 3 and trim["sent"] != survivors


@pytest.mark.asyncio
@pytest.mark.parametrize(("datas", "policy", "survivors"), CASES)
async def test_a_roster_over_the_original_numbering_is_refused_once_a_reference_was_left_out(
    tmp_path: Path, datas: list[bytes], policy: str, survivors: list[str]
) -> None:
    job_dir, _ = await planned_job(tmp_path, datas, policy, basis_of_bundle=True)
    result = prompt_of(job_dir)
    assert result["status"] == "fail" and result["code"] == "prompt_roster_unbound", result


@pytest.mark.asyncio
async def test_a_roster_that_lacks_a_sent_reference_or_a_plan_that_does_not_verify_is_refused(
    tmp_path: Path,
) -> None:
    job_dir, _ = await planned_job(tmp_path / "a", [A, SQUARE, THIRD], "keep_first_size")
    # The plan record removed: the trim alone lists three, the roster two.
    path = job_dir / "job.json"
    job = pf._read_json(path, 1 << 20)
    del job["record"]["reference_send"]
    write_json(path, job)
    assert prompt_of(job_dir)["code"] == "prompt_roster_unbound"
    # A plan whose digest was tampered is not trusted to explain the difference.
    job_dir, _ = await planned_job(tmp_path / "b", [A, SQUARE, THIRD], "keep_first_size")
    tampered = pf._read_json(job_dir / "job.json", 1 << 20)
    tampered["record"]["reference_send"]["dropped"] = []
    write_json(job_dir / "job.json", tampered)
    result = prompt_of(job_dir)
    assert (
        result["code"] == "prompt_roster_unbound" and result["detail"]["field"] == "reference_send"
    )
    # A plan that sent a reference the roster does not name.
    job_dir, _ = await planned_job(tmp_path / "c", [A, SQUARE, THIRD], "keep_first_size")
    swapped = pf._read_json(job_dir / "job.json", 1 << 20)
    basis = swapped["record"]["prompt"]["lineage"]["roster"]
    basis["sent"] = list(reversed(basis["sent"]))
    write_json(job_dir / "job.json", swapped)
    assert prompt_of(job_dir)["status"] == "fail"


@pytest.mark.asyncio
async def test_a_resealed_plan_that_reorders_the_survivors_is_not_the_trims_order(
    tmp_path: Path,
) -> None:
    from image_correction.generation_reference_send import _digest

    job_dir, _ = await planned_job(tmp_path, [A, SQUARE, THIRD], "per_reference")
    path = job_dir / "job.json"
    job = pf._read_json(path, 1 << 20)
    send = job["record"]["reference_send"]
    send["sent"] = [
        {**item, "roster_index": index} for index, item in enumerate(reversed(send["sent"]), 1)
    ]
    body = {key: value for key, value in send.items() if key not in {"sha256", "transmitted"}}
    send["sha256"] = _digest(body)
    write_json(path, job)
    result = prompt_of(job_dir)
    assert (
        result["code"] == "prompt_roster_unbound"
        and result["detail"]["field"] == "reference_send.sent"
    )


ROOT = Path(__file__).resolve().parents[2]


def _endpoint(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.hostname}:{parts.port}"


def policy_contradictions(raw: dict[str, Any]) -> list[str]:
    """Endpoints that receive differently sized references from the generation pipeline
    (``reference_send.size_policy: per_reference``) while an Images Edit binding to the same
    endpoint declares ``reference_size_policy: one_size``: one server, two opposite rules."""

    pipeline = raw.get("generation_pipeline") or {}
    if (pipeline.get("reference_send") or {}).get("size_policy") != "per_reference":
        return []
    generators = {
        _endpoint(client["base_url"])
        for generator in (pipeline.get("generators") or {}).values()
        if isinstance(generator, dict)
        for client in [generator.get("client") or {}]
        if client.get("base_url")
    }
    editor = raw.get("editor") or {}
    bindings = [*(editor.get("openai_images_routes") or {}).values(), editor.get("openai_images")]
    one_size = {
        _endpoint(binding["base_url"])
        for binding in bindings
        if isinstance(binding, dict)
        and binding.get("reference_size_policy") == "one_size"
        and binding.get("base_url")
    }
    return sorted(generators & one_size)


def _committed_pipeline_profiles() -> dict[str, dict[str, Any]]:
    found = {}
    for path in sorted(tracked_configs(ROOT, "*.y*ml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and (raw.get("generation_pipeline") or {}).get("generators"):
            found[path.relative_to(ROOT).as_posix()] = raw
    return found


def test_no_committed_profile_sends_mixed_sizes_to_a_one_size_edit_endpoint() -> None:
    profiles = _committed_pipeline_profiles()
    assert len(profiles) >= 6  # a profile that left the glob would shrink this
    assert {name: policy_contradictions(raw) for name, raw in profiles.items()} == {
        name: [] for name in profiles
    }
    # The H200 profile is the case the check exists for: its FLUX generator is the managed
    # listener, its `one_size` binding the remote vLLM-Omni server, so the endpoints differ.
    h200 = profiles["configs/linux-h200.yaml"]
    assert h200["generation_pipeline"]["reference_send"]["size_policy"] == "per_reference"
    assert any(
        binding.get("reference_size_policy") == "one_size"
        for binding in h200["editor"]["openai_images_routes"].values()
    )


def test_the_contradiction_check_refuses_one_endpoint_with_two_rules() -> None:
    raw = yaml.safe_load((ROOT / "configs/linux-h200.yaml").read_text(encoding="utf-8"))
    edit = raw["editor"]["openai_images_routes"]["flux2-klein-4b-images-edit"]
    assert edit["reference_size_policy"] == "one_size"
    generators = raw["generation_pipeline"]["generators"].values()
    flux = next(g for g in generators if g["client"]["base_url"].startswith("http://127.0.0.1"))
    edit["base_url"] = flux["client"]["base_url"]
    assert policy_contradictions(raw) == ["http://127.0.0.1:8101"]
    raw["generation_pipeline"]["reference_send"]["size_policy"] = "keep_first_size"
    assert policy_contradictions(raw) == []


@pytest.mark.asyncio
async def test_a_plan_that_dropped_nothing_binds_the_roster_to_the_whole_trim(
    tmp_path: Path,
) -> None:
    job_dir, plan = await planned_job(tmp_path, [A, SQUARE], "per_reference")
    assert not plan.dropped
    assert prompt_of(job_dir)["status"] == "pass"
    # No plan at all (an older job, a hosted generator): the trim is the roster, as before.
    assert prompt_of(fallback_dir(tmp_path / "plain"))["status"] == "pass"
