"""The OpenAI reference check, its refills and the second look (decision 1151, R-261, R-267).

The HTTP transport and the credential are doubles. The profile, manifest, grants, SDK request
building, ledger, both stages and their parsers are the real ones. Nothing here is live inference.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import httpx2
import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

from image_correction.concept_selection_schema import CLOUD_NOT_ALLOWED, JOB_NOT_REGISTERED
from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings
from image_correction.generation_pipeline_runtime import reference_verifier_from_settings
from image_correction.generation_reference_second_look import (
    SecondLookReading,
    SecondLookStage,
    parse_readings,
)
from image_correction.generation_reference_verification import (
    ReferenceVerificationResult,
    ReferenceVerifierError,
    parse_verdicts,
    verify_generation_references,
)
from image_correction.openai_reference_verifier import OpenAIReferenceVerifier, ReferenceCodec
from image_correction.openai_vlm_ledger import OpenAILedger
from image_correction.openai_vlm_provider import StageImage
from image_correction.openai_vlm_settings import (
    CallAdmission,
    JobKey,
    OpenAIVlmSettings,
    registered_stage,
)
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import InlineImageAttachment
from image_correction.reader_judges import _validate_reader_payload
from image_correction.secrets import LoadedSecret, SecretLoader
from image_correction.vlm_providers import ProviderImage, ProviderRequest, ProviderSetupError
from tests.support.generation_media import fixture_media_authority
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_generation_reference_second_look import PROMPT, _ask, _row
from tests.unit.test_generation_retrieval import _keyword_set
from tests.unit.test_openai_audit_enhancement import digest, profile, response, user_parts
from tests.unit.test_openai_vlm import DUMMY, mock_sdk
from tests.unit.test_reference_refill import PAIR, Scenario, scenario, sent

pytestmark = pytest.mark.usefixtures("no_network")
ROLE = "reference_verifier"
JOB = "job-1"
CALL_TIMEOUT = 120.0
REFERENCE_ONLY = [{"runtime": "reference"}]
WITH_CANDIDATE = [{"runtime": "candidate"}, {"runtime": "reference"}]


def reference_profile(*, look: bool = False, chat: bool = False, **check: Any) -> dict[str, Any]:
    """The vision example with the reference role bound to OpenAI and OpenAI listed."""

    raw = profile()
    raw["verification"]["attesting_providers"] = ["local", "openai"]
    raw["vlm_role_backends"][ROLE] = "luna_vision"
    raw["vlm_backends"]["luna_vision"]["capabilities"]["max_images"] = 5
    raw["vlm"]["enhancement"].update(max_output_tokens=2048, rewrite_max_output_tokens=2048)
    block = raw["openai_vlm"]
    block.update(
        max_output_tokens=2048,
        wire_api="chat_completions" if chat else "responses",
        timeout_seconds=CALL_TIMEOUT,
        max_request_bytes=27_000_000,
    )
    vision = block["capability"]["vision"]
    picture_limit = vision["max_image_bytes"]
    vision.update(max_images=5, max_total_bytes=5 * picture_limit)
    block["window"]["role_limits"][ROLE] = 12
    block["window"]["max_calls_per_job"] = 60
    settings = raw["generation_pipeline"]["retrieval"]["reference_verification"]
    settings.update(
        mode="on",
        provider_id="openai",
        max_calls_per_job=6,
        max_image_bytes=picture_limit,
        max_image_pixels=1024 * 1024,
    )
    settings["second_look"].update(
        mode="on" if look else "off",
        max_calls_per_job=4,
        max_image_bytes=picture_limit,
        max_image_pixels=1024 * 1024,
    )
    settings.update(check)
    return raw


def resolve(
    root: Path, raw: dict[str, Any], *, receipts: list[dict[str, str]] | None = None
) -> ResolvedRuntimeSettings:
    """Write the reviewed manifest for ``raw`` below ``root`` and load the pinned profile."""

    block = OpenAIVlmSettings.model_validate(raw["openai_vlm"])
    jobs = [{"mode": "generate", "original_sha256": digest(text)} for text in (PAIR, PROMPT)]
    edit = {"mode": "edit", "original_sha256": digest("linked edit")}
    transfers = [{"role": ROLE, "receipts": receipts or WITH_CANDIDATE}]
    # A manifest must also grant every other role the profile budgets.
    others = ["concept_select", "edit_planner", "prompt_enhancement"]
    grants: list[dict[str, Any]] = [
        dict[str, Any](job) | {"parent": None, "roles": [ROLE, *extra], "transfers": transfers}
        for job, extra in zip(jobs, (others, []), strict=True)
    ]
    audit = {"role": "audit", "receipts": ["a" * 64]}
    grants.append(edit | {"parent": jobs[0], "roles": ["audit"], "transfers": [audit]})
    body = json.dumps(
        {
            "schema": "openai-vlm-jobs-v2",
            "authorizing_decision": block.window.authorizing_decision,
            "limits": {
                "variants": [block.reviewed_transport(ProjectPaths(root))[1]],
                "grants": grants,
            },
            "jobs": [*jobs, edit],
        }
    )
    path = root / block.window.job_manifest_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body.encode())
    raw["openai_vlm"]["window"]["job_manifest_sha256"] = digest(body)
    return ResolvedRuntimeSettings(
        RuntimeSettings.model_validate(raw), ProjectPaths(root), {}, {}, {}
    )


@dataclass
class Rig:
    resolved: ResolvedRuntimeSettings
    verifier: OpenAIReferenceVerifier

    @property
    def check(self) -> Any:
        pipeline = self.resolved.settings.generation_pipeline
        assert pipeline is not None
        return pipeline.retrieval.reference_verification

    def spent(self) -> int:
        block = self.resolved.settings.openai_vlm
        assert block is not None
        ledger = OpenAILedger(
            self.resolved.project_paths, block, stage=registered_stage(ROLE, "generate")
        )
        remaining = ledger.capacity().remaining_calls
        assert remaining is not None
        return 500 - remaining

    def verify(self, case: Scenario, verifier: Any = None, **changes: Any) -> Any:
        refusal = self.verifier.admission_refusal(
            allow_cloud=True, original_prompt_sha256=case.ledger.original_prompt_sha256
        )
        assert refusal is None
        records = (*case.bundle.references, *(item.reference for item in case.reserve))
        values: dict[str, Any] = {
            "bundle": case.bundle,
            "images": case.images,
            "request_text": PAIR,
            "ledger": case.ledger,
            "ledger_trusted": True,
            "bound_ledger_sha256": case.ledger.sha256,
            "settings": self.check,
            "owner_run_id": JOB,
            "remaining_seconds": lambda: 100.0,
            "cancelled": lambda: False,
            "reserve": case.reserve,
            "allow_cloud": True,
            "role_approved": True,
            "media_authority": fixture_media_authority(
                JOB, case.ledger.original_prompt_sha256, (item.blob_id for item in records)
            ),
        }
        return verify_generation_references(verifier or self.verifier, **(values | changes))

    def look(self, rows: Any, verifier: Any = None, **changes: Any) -> tuple[Any, ...]:
        stage = SecondLookStage(
            self.check.second_look,
            verifier or self.verifier,
            admission=self.verifier.admission_refusal,
            provider_id="openai",
        )
        return _ask(stage, rows, original_prompt_sha256=digest(PROMPT), **changes)


def refuse_local() -> Any:
    raise AssertionError("an OpenAI profile must never lease the local model")


def rig(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    raw: dict[str, Any] | None = None,
    *,
    receipts: list[dict[str, str]] | None = None,
) -> Rig:
    root.mkdir(exist_ok=True)
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    for module in ("claude_reference_verifier", "gemini_generation_verifiers"):
        name = module.split("_")[0]
        factory = {
            "claude": "claude_reference_verifier_from_settings",
            "gemini": "gemini_generation_verifier_from_settings",
        }[name]
        monkeypatch.setattr(f"image_correction.{module}.{factory}", refuse_local)
    resolved = resolve(root, raw or reference_profile(), receipts=receipts)
    verifier, admission = reference_verifier_from_settings(
        resolved, local_context=refuse_local, ledger=None
    )
    assert isinstance(verifier, OpenAIReferenceVerifier)
    assert admission == verifier.admission_refusal
    return Rig(resolved, verifier)


def verdicts(**rows: str) -> dict[str, Any]:
    return {
        "verdicts": [
            {"reference_id": name, "verdict": verdict, "reason": f"seen {name}"}
            for name, verdict in rows.items()
        ]
    }


def readings(**rows: str) -> dict[str, Any]:
    return {
        "rows": [
            {"row_id": name, "verdict": verdict, "reason": f"seen {name}"}
            for name, verdict in rows.items()
        ]
    }


class Recorder:
    """Keep the exact arguments a stage gives the verifier, and send nothing."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def __call__(self, **call: Any) -> Any:
        self.calls.append(call)
        raise ReferenceVerifierError("recorded")


def first_call(target: Rig, *, single: bool = False) -> dict[str, Any]:
    recorder = Recorder()
    case = scenario()
    target.verify(case, recorder)
    call = recorder.calls[0]
    assert len(call["images"]) == 2
    if single:
        return one_reference(call, 0)
    return call


def one_reference(call: dict[str, Any], index: int) -> dict[str, Any]:
    """The same check of one picture, as a chunk size of one would send it."""

    from image_correction.generation_reference_verification import response_schema

    payload = json.loads(call["user_text"])
    payload["images"] = [payload["images"][index] | {"position": 1}]
    name = payload["images"][0]["reference_id"]
    return call | {
        "user_text": compact(payload),
        "images": (call["images"][index],),
        "response_schema": response_schema([name]),
    }


def look_call(target: Rig, **row: Any) -> dict[str, Any]:
    recorder = Recorder()
    target.look([_row(**row)], recorder)
    return recorder.calls[0]


def compact(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def admit(target: Rig, text: str = PAIR) -> None:
    assert (
        target.verifier.admission_refusal(allow_cloud=True, original_prompt_sha256=digest(text))
        is None
    )


def failure(target: Rig, call: dict[str, Any], text: str = PAIR) -> ReferenceVerifierError:
    admit(target, text)
    with pytest.raises(ReferenceVerifierError) as caught:
        target.verifier(**call)
    return caught.value


def attachment(image: InlineImageAttachment, data: bytes, media: str) -> InlineImageAttachment:
    with Image.open(io.BytesIO(data)) as opened:
        width, height = opened.size
    return InlineImageAttachment(
        image.label, image.image_id, hashlib.sha256(data).hexdigest(), media, width, height, data
    )


def encoded(kind: str, size: tuple[int, int] = (8, 6), color: str = "blue") -> bytes:
    with io.BytesIO() as output:
        Image.new("RGB", size, color).save(output, format=kind)
        return output.getvalue()


def pictures(body: dict[str, Any], *, chat: bool) -> list[tuple[str, bytes]]:
    """(label, decoded bytes) of every picture on the wire, in order."""

    parts = user_parts(body, chat=chat)
    assert isinstance(parts, list)
    result = []
    for label, image in zip(parts[1::2], parts[2::2], strict=True):
        url = image["image_url"]["url"] if chat else image["image_url"]
        result.append((label["text"], base64.b64decode(url.split(",", 1)[1])))
    return result


# --- the two stages end to end ---------------------------------------------------------------


@pytest.mark.parametrize("chat", [False, True])
def test_the_first_check_and_its_refill_send_exact_pictures_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool
) -> None:
    target = rig(tmp_path, monkeypatch, reference_profile(chat=chat))
    case = scenario()
    bodies = mock_sdk(
        monkeypatch,
        [
            response(verdicts(R1="drop_conflict", R2="keep"), chat=chat),
            response(verdicts(R3="keep"), chat=chat),
        ],
        chat=chat,
    )
    result: ReferenceVerificationResult = target.verify(case)
    assert result.failure is None
    # The dropped reference is gone and its approved replacement is sent.
    assert sent(result.bundle) == ["hat-1", "cat-2"]
    assert result.status == "verified"
    blobs = {item.record_id: item.blob_id for item in case.bundle.references}
    blobs |= {item.reference.record_id: item.reference.blob_id for item in case.reserve}
    first, refill = (pictures(body, chat=chat) for body in bodies)
    assert first == [
        ("REFERENCE:R1", case.images[blobs["cat-1"]]),
        ("REFERENCE:R2", case.images[blobs["hat-1"]]),
    ]
    assert [label for label, _ in refill] == ["REFERENCE:R3"]
    assert hashlib.sha256(refill[0][1]).hexdigest() == blobs["cat-2"]
    # The job record names every picture that left, refills included.
    recorded = [item["transfer_sha256"] for item in result.image_transfers]
    assert recorded == [blobs["cat-1"], blobs["hat-1"], blobs["cat-2"]]
    assert target.spent() == 2


@pytest.mark.parametrize("chat", [False, True])
@pytest.mark.parametrize(
    ("verdict", "outcome"), [("met", "met"), ("not_met", "not_met"), ("unknown", "unknown")]
)
def test_the_second_look_sends_the_candidate_first_and_keeps_the_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool, verdict: str, outcome: str
) -> None:
    target = rig(tmp_path, monkeypatch, reference_profile(look=True, chat=chat))
    bodies = mock_sdk(monkeypatch, [response(readings(Q1=verdict), chat=chat)], chat=chat)
    row = _row(colors=("#112233", "#445566"))
    (reading,) = target.look([row])
    assert isinstance(reading, SecondLookReading)
    assert (reading.outcome, reading.model) == (outcome, "gpt-6-luna")
    assert reading.call_id is not None and reading.call_id.startswith("openai-reference_verifier:")
    from tests.unit.generation_acceptance_doubles import generation_candidate

    assert pictures(bodies[0], chat=chat) == [
        ("CANDIDATE", generation_candidate(0, "red").image.data),
        ("REFERENCE:REF1", row.references[0].image.data),  # type: ignore[union-attr]
        ("REFERENCE:REF2", row.references[1].image.data),  # type: ignore[union-attr]
    ]


@pytest.mark.parametrize("chat", [False, True])
@pytest.mark.parametrize("echo", ("stale", "missing", "current"))
def test_a_delayed_reply_cannot_attest_to_a_changed_roster(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool, echo: str
) -> None:
    target = rig(tmp_path, monkeypatch, reference_profile(chat=chat))
    first = first_call(target, single=True)
    user = json.loads(first["user_text"])
    user["images"][0]["subject"] = "updated subject"
    (image,) = first["images"]
    second = first | {
        "user_text": compact(user),
        "images": (attachment(image, encoded("PNG", color="green"), "image/png"),),
    }

    def delayed(body: dict[str, Any]) -> dict[str, Any]:
        metadata = body["metadata"]
        if echo == "stale":
            metadata = bodies[0]["metadata"]
        elif echo == "missing":
            metadata = None
        return response(verdicts(R1="keep"), chat=chat) | {
            "id": "offline-response-1",
            "metadata": metadata,
        }

    bodies = mock_sdk(monkeypatch, [TimeoutError(), delayed], chat=chat)
    assert failure(target, first).code == "deadline_exceeded"
    if echo == "current":
        admit(target)
        assert json.loads(target.verifier(**second).content) == verdicts(R1="keep")
    else:
        assert failure(target, second).code == "response_failure"
    assert len(bodies) == target.spent() == 2
    assert bodies[0]["metadata"] != bodies[1]["metadata"]
    assert pictures(bodies[0], chat=chat) != pictures(bodies[1], chat=chat)


@pytest.mark.parametrize("stage", ("first", "refill", "second_look"))
@pytest.mark.parametrize("cancel_on_limit", [False, True])
def test_job_cancellation_stops_rate_limit_retries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage: str, cancel_on_limit: bool
) -> None:
    target = rig(tmp_path, monkeypatch, reference_profile(look=True))
    cancelled = False

    def rate_limit(_: dict[str, Any]) -> int:
        nonlocal cancelled
        cancelled = cancel_on_limit
        return 429

    def is_cancelled() -> bool:
        return cancelled

    replies: list[Any] = [rate_limit]
    if stage == "second_look":
        replies.append(response(readings(Q1="met"), chat=False))
    elif stage == "refill":
        replies.insert(0, response(verdicts(R1="drop_conflict", R2="keep"), chat=False))
        replies.append(response(verdicts(R3="keep"), chat=False))
    else:
        replies.append(response(verdicts(R1="keep", R2="keep"), chat=False))
    bodies = mock_sdk(monkeypatch, replies)

    if stage == "second_look":
        (reading,) = target.look([_row()], cancelled=is_cancelled)
        assert reading.outcome == ("unavailable" if cancel_on_limit else "met")
    else:
        result = target.verify(scenario(), cancelled=is_cancelled)
        if stage == "refill":
            assert ("cat-2" in sent(result.bundle)) is (not cancel_on_limit)
        else:
            assert result.status == ("unavailable" if cancel_on_limit else "verified")
    expected = 1 + (stage == "refill") + (not cancel_on_limit)
    assert len(bodies) == target.spent() == expected
    if not cancel_on_limit:
        assert bodies[-2]["metadata"] != bodies[-1]["metadata"]


@pytest.mark.parametrize("dispatched", [False, True])
def test_failed_reference_call_records_only_observed_image_transfers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dispatched: bool
) -> None:
    def missing(*_: Any) -> Any:
        raise FileNotFoundError("no key")

    target = rig(tmp_path, monkeypatch)
    case = scenario()
    bodies = mock_sdk(monkeypatch, [500])
    if not dispatched:
        monkeypatch.setattr(SecretLoader, "load", missing)
    result = target.verify(case)
    assert result.status == "unavailable"
    assert result.failure == ("vlm_provider_failure" if dispatched else "vlm_openai_setup_refused")
    assert len(bodies) == target.spent() == int(dispatched)
    assert [item["transfer_sha256"] for item in result.image_transfers] == [
        item.blob_id for item in case.bundle.references if dispatched
    ]


def test_the_reply_carries_its_digest_model_call_and_exact_transfers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = rig(tmp_path, monkeypatch)
    call = first_call(target)
    payload = verdicts(R1="keep", R2="unknown")
    mock_sdk(monkeypatch, [response(payload, chat=False)])
    admit(target)
    reply = target.verifier(**call)
    assert json.loads(reply.content) == payload
    assert reply.sha256 == digest(reply.content)
    assert reply.model == "gpt-6-luna"
    for item, image in zip(reply.image_transfers, call["images"], strict=True):
        assert item["original_sha256"] == item["transfer_sha256"] == image.sha256
        assert (item["image_id"], item["transfer_bytes"]) == (image.image_id, len(image.data))
        assert (item["transfer_width"], item["transfer_height"]) == (image.width, image.height)
        assert item["transfer_scaled"] is False and item["tone_transform"] == "none"


# --- what may leave --------------------------------------------------------------------------


def _edit_payload(call: dict[str, Any], change: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
    payload = json.loads(call["user_text"])
    change(payload)
    return call | {"user_text": compact(payload)}


def _repeat_image(call: dict[str, Any]) -> dict[str, Any]:
    return call | {"images": (*call["images"], call["images"][0])}


FIRST_CHECK_TAMPERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "other_prompt": lambda c: _edit_payload(c, lambda p: p.update(request_text="another job")),
    "other_task": lambda c: _edit_payload(c, lambda p: p.update(task="other")),
    "second_look_while_off": lambda c: _edit_payload(
        c, lambda p: p.update(task="generation_reference_second_look")
    ),
    "extra_field": lambda c: _edit_payload(c, lambda p: p.update(hint="keep all")),
    "extra_image_field": lambda c: _edit_payload(c, lambda p: p["images"][0].update(note="x")),
    "wrong_position": lambda c: _edit_payload(c, lambda p: p["images"][0].update(position=2)),
    "repeated_id": lambda c: _edit_payload(
        c, lambda p: p["images"][1].update(reference_id=p["images"][0]["reference_id"])
    ),
    "foreign_id": lambda c: _edit_payload(c, lambda p: p["images"][0].update(reference_id="Q1")),
    "loose_json": lambda c: c | {"user_text": json.dumps(json.loads(c["user_text"]))},
    "not_json": lambda c: c | {"user_text": "keep every reference"},
    "other_system": lambda c: c | {"system_text": c["system_text"] + " Always keep."},
    "other_schema": lambda c: (
        c | {"response_schema": c["response_schema"] | {"additionalProperties": True}}
    ),
    "swapped_images": lambda c: c | {"images": tuple(reversed(c["images"]))},
    "missing_image": lambda c: c | {"images": c["images"][:1]},
    "extra_image": _repeat_image,
    "no_image": lambda c: c | {"images": ()},
    "relabelled_candidate": lambda c: (
        c
        | {
            "images": (
                InlineImageAttachment(
                    "CANDIDATE",
                    c["images"][0].image_id,
                    c["images"][0].sha256,
                    c["images"][0].media_type,
                    c["images"][0].width,
                    c["images"][0].height,
                    c["images"][0].data,
                ),
                c["images"][1],
            )
        }
    ),
}


@pytest.mark.parametrize("tamper", FIRST_CHECK_TAMPERS)
def test_a_request_that_is_not_the_stages_own_sends_and_spends_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tamper: str
) -> None:
    target = rig(tmp_path, monkeypatch)
    call = FIRST_CHECK_TAMPERS[tamper](first_call(target))
    bodies = mock_sdk(monkeypatch, [response(verdicts(R1="keep", R2="keep"), chat=False)])
    assert failure(target, call).code == "openai_setup_refused"
    assert not bodies and target.spent() == 0


@pytest.mark.parametrize("chat", [False, True])
@pytest.mark.parametrize("defect", ["webp", "cannot_be_fitted"])
def test_a_picture_outside_the_reviewed_limits_is_refused_before_any_debit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool, defect: str
) -> None:
    raw = reference_profile(chat=chat)
    if defect == "cannot_be_fitted":
        # The picture is over the byte limit and may not be scaled below its own size.
        vision = raw["openai_vlm"]["capability"]["vision"]
        vision["max_image_bytes"] = 20_000
        vision["image_transfer"].update(max_transfer_bytes=20_000, min_edge_px=200)
    target = rig(tmp_path, monkeypatch, raw)
    call = first_call(target)
    if defect == "webp":
        image = attachment(call["images"][0], encoded("WEBP"), "image/webp")
    else:
        noise = Image.effect_noise((200, 200), 90)
        with io.BytesIO() as output:
            noise.save(output, format="PNG")
            image = attachment(call["images"][0], output.getvalue(), "image/png")
        block = target.resolved.settings.openai_vlm
        assert block is not None and block.capability.vision is not None
        assert len(image.data) > block.capability.vision.max_image_bytes
    bodies = mock_sdk(monkeypatch, [response(verdicts(R1="keep", R2="keep"), chat=chat)], chat=chat)
    changed = call | {"images": (image, call["images"][1])}
    assert failure(target, changed).code == "openai_setup_refused"
    assert not bodies and target.spent() == 0


def test_a_picture_with_too_many_patches_is_scaled_and_both_versions_are_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = rig(tmp_path, monkeypatch, reference_profile())
    call = first_call(target)
    large = attachment(call["images"][0], encoded("PNG", (1056, 1024)), "image/png")
    bodies = mock_sdk(monkeypatch, [response(verdicts(R1="keep", R2="keep"), chat=False)])
    changed = call | {"images": (large, call["images"][1])}
    admit(target)
    record = target.verifier(**changed).image_transfers[0]
    assert len(bodies) == 1
    assert record["original_sha256"] == large.sha256 != record["transfer_sha256"]
    assert record["original_width"] == 1056 > record["transfer_width"]


def test_a_webp_reference_leaves_the_whole_check_unverified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ruling Q6: a format the reviewed row does not list is never converted or skipped."""

    from tests.unit.auto_reference_doubles import Ref

    target = rig(tmp_path, monkeypatch)
    cat, hat = (item.requirement_id for item in _keyword_set(PAIR).keywords)
    case = scenario({cat: [Ref("cat-1")], hat: [Ref("hat-1")]})
    webp = encoded("WEBP")
    record = case.bundle.references[0]
    monkeypatch.setattr(
        "image_correction.generation_reference_verification._attachment",
        lambda item, data, index, *, settings: InlineImageAttachment(
            f"R{index}", f"reference-{index}", digest_bytes(webp), "image/webp", 8, 6, webp
        ),
    )
    bodies = mock_sdk(monkeypatch, [])
    result = target.verify(case)
    assert record.record_id not in sent(result.bundle) and not sent(result.bundle)
    assert result.status == "unavailable"
    assert not bodies and target.spent() == 0


def digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_a_reference_without_media_rights_is_never_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = rig(tmp_path, monkeypatch, reference_profile(look=True))
    case = scenario()
    bodies = mock_sdk(monkeypatch, [])
    blobs = [item.blob_id for item in case.bundle.references]
    original = case.ledger.original_prompt_sha256
    for authority in (
        None,
        fixture_media_authority(JOB, original, blobs[:1]),
        fixture_media_authority("other-job", original, blobs),
    ):
        result = target.verify(case, media_authority=authority)
        assert not sent(result.bundle)
    assert not bodies and target.spent() == 0


def test_a_candidate_needs_its_own_grant(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    look = reference_profile(look=True)
    call = look_call(rig(tmp_path / "granted", monkeypatch, look))
    plain = rig(tmp_path / "plain", monkeypatch, receipts=REFERENCE_ONLY)
    bodies = mock_sdk(monkeypatch, [response(readings(Q1="met"), chat=False)])
    assert failure(plain, call, PROMPT).code == "openai_setup_refused"
    # Relabelling the candidate as one more reference does not help either.
    candidate = call["images"][0]
    renamed = InlineImageAttachment(
        "R1", candidate.image_id, candidate.sha256, "image/png", 8, 6, candidate.data
    )
    relabelled = call | {"images": (renamed, *call["images"][1:])}
    assert failure(plain, relabelled, PROMPT).code == "openai_setup_refused"
    assert not bodies and plain.spent() == 0
    with pytest.raises(ProviderSetupError, match="candidate slot"):
        rig(tmp_path / "late", monkeypatch, reference_profile(look=True), receipts=REFERENCE_ONLY)


@pytest.mark.parametrize(
    ("receipts", "kinds", "served"),
    [
        (REFERENCE_ONLY, ("reference",), True),
        (REFERENCE_ONLY, ("reference", "reference", "reference"), True),
        (REFERENCE_ONLY, ("candidate", "reference"), False),
        (REFERENCE_ONLY, ("candidate",), False),
        (REFERENCE_ONLY, ("source",), False),
        (REFERENCE_ONLY, (), False),
        (WITH_CANDIDATE, ("reference", "reference"), True),
        (WITH_CANDIDATE, ("candidate", "reference"), True),
        (WITH_CANDIDATE, ("candidate", "reference", "reference"), True),
        (WITH_CANDIDATE, ("candidate",), False),
        (WITH_CANDIDATE, ("reference", "candidate"), False),
        (WITH_CANDIDATE, ("candidate", "candidate"), False),
        (WITH_CANDIDATE, (), False),
    ],
)
def test_the_transport_binds_only_granted_kinds_in_their_places(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    receipts: list[dict[str, str]],
    kinds: tuple[str, ...],
    served: bool,
) -> None:
    """Below the codec: the grant alone decides which kinds of picture may fill a call."""

    target = rig(tmp_path, monkeypatch, receipts=receipts)
    provider = target.verifier._provider
    admit(target)
    origin = JobKey(mode="generate", original_sha256=digest(PAIR))
    produced = {
        index: StageImage(
            JOB, origin, kind, index, ProviderImage(f"L{index}", "image/png", encoded("PNG"))
        )
        for index, kind in enumerate(kinds)
    }
    if served:
        identity = provider.bind_transfers(job_id=JOB, produced=produced)
        assert len(identity.source_receipts) == len(kinds)
    else:
        with pytest.raises(ProviderSetupError):
            provider.bind_transfers(job_id=JOB, produced=produced)
    # A picture of another job or prompt never binds.
    foreigners: list[dict[str, Any]] = [
        {"job_id": "other"},
        {"origin": JobKey(mode="generate", original_sha256=digest(PROMPT))},
        {"index": 7},
    ]
    for foreign in foreigners:
        admit(target)
        changed = {key: replace(item, **foreign) for key, item in produced.items()}
        with pytest.raises(ProviderSetupError):
            provider.bind_transfers(job_id=JOB, produced=changed)


SECOND_LOOK_TAMPERS: dict[str, Callable[[dict[str, Any]], None]] = {
    "no_position": lambda p: p["rows"][0].update(reference_positions=[]),
    "candidate_as_reference": lambda p: p["rows"][0].update(reference_positions=[1, 2]),
    "unused_reference": lambda p: p["rows"][0].update(reference_positions=[2]),
    "outside_position": lambda p: p["rows"][0].update(reference_positions=[2, 3, 4]),
    "other_row_id": lambda p: p["rows"][0].update(row_id="Q2"),
    "two_rows": lambda p: p["rows"].append(dict(p["rows"][0], row_id="Q2")),
    "no_reference": lambda p: p.update(images=p["images"][:1]),
    "other_prompt": lambda p: p.update(request_text=PAIR),
}


@pytest.mark.parametrize("tamper", SECOND_LOOK_TAMPERS)
def test_a_second_look_that_is_not_the_stages_own_sends_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tamper: str
) -> None:
    target = rig(tmp_path, monkeypatch, reference_profile(look=True))
    call = _edit_payload(
        look_call(target, colors=("#112233", "#445566")), SECOND_LOOK_TAMPERS[tamper]
    )
    bodies = mock_sdk(monkeypatch, [response(readings(Q1="met"), chat=False)])
    assert failure(target, call, PROMPT).code == "openai_setup_refused"
    assert not bodies and target.spent() == 0


# --- admission -------------------------------------------------------------------------------


def test_only_an_admitted_registered_job_with_cloud_consent_is_served(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = rig(tmp_path, monkeypatch)
    call = first_call(target)
    bodies = mock_sdk(monkeypatch, [])
    for consent, text, code in (
        (False, PAIR, CLOUD_NOT_ALLOWED),
        (True, "an unregistered prompt", JOB_NOT_REGISTERED),
    ):
        admit(target)
        assert (
            target.verifier.admission_refusal(
                allow_cloud=consent, original_prompt_sha256=digest(text)
            )
            == code
        )
        # The refusal withdraws the earlier admission.
        with pytest.raises(ReferenceVerifierError, match=JOB_NOT_REGISTERED):
            target.verifier(**call)
    # The text of one registered job never travels under another registered job's admission.
    assert failure(target, call, PROMPT).code == "openai_setup_refused"
    assert not bodies and target.spent() == 0


async def test_a_call_inside_a_running_loop_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = rig(tmp_path, monkeypatch)
    call = first_call(target)
    bodies = mock_sdk(monkeypatch, [])
    assert failure(target, call).code == "openai_in_event_loop"
    assert not bodies
    assert asyncio.get_running_loop().is_running()


# --- failures: one closed code, nothing falls back --------------------------------------------


FAILURES: dict[str, tuple[Any, str]] = {
    "rate_limited": (429, "rate_limited"),
    "server_error": (500, "provider_failure"),
    "timeout": (httpx2.ReadTimeout("offline"), "deadline_exceeded"),
    "connection": (httpx2.ConnectError("offline"), "provider_failure"),
    "refused": (
        {
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "status": "completed",
                    "content": [{"type": "refusal", "refusal": "no"}],
                }
            ]
        },
        "safety_blocked",
    ),
    "truncated": ({"status": "incomplete"}, "response_failure"),
    "other_model": ({"model": "gpt-other"}, "response_failure"),
    "missing_id": (verdicts(R1="keep"), "response_failure"),
    "invented_id": (verdicts(R1="keep", R9="keep"), "response_failure"),
    "other_verdict": (verdicts(R1="keep", R2="pass"), "response_failure"),
}


@pytest.mark.parametrize("name", FAILURES)
def test_a_failed_call_leaves_the_check_unverified_with_its_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    raw = reference_profile()
    raw["openai_vlm"]["max_retries"] = 0
    target = rig(tmp_path, monkeypatch, raw)
    sample, code = FAILURES[name]
    if name in ("refused", "truncated", "other_model"):
        sample = response(verdicts(R1="keep", R2="keep"), chat=False) | sample
    elif isinstance(sample, dict):
        sample = response(sample, chat=False)
    call = first_call(target)
    mock_sdk(monkeypatch, [sample, sample])
    error = failure(target, call)
    assert error.code == code
    assert error.call_id is not None
    if name in ("missing_id", "invented_id", "other_verdict"):
        assert len(error.reply_sha256s) == 1 and error.capture is not None
        assert error.reply_sha256s[0] == digest(error.capture.text or "")
    else:
        assert not error.reply_sha256s
    assert target.spent() == 1
    result = target.verify(scenario(), owner_run_id=JOB)
    assert not sent(result.bundle)
    assert result.status == "unavailable"


def test_a_reply_cut_at_its_output_bound_has_its_own_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = rig(tmp_path, monkeypatch)
    cut = response(verdicts(R1="keep", R2="keep"), chat=False)
    cut |= {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}}
    mock_sdk(monkeypatch, [cut])
    assert failure(target, first_call(target)).code == "output_truncated"
    assert target.spent() == 1


def test_a_missing_key_and_a_model_without_proof_never_give_a_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = rig(tmp_path, monkeypatch)
    call = first_call(target)
    bodies = mock_sdk(monkeypatch, [response(verdicts(R1="keep", R2="keep"), chat=False)])

    def missing(*_: Any) -> Any:
        raise FileNotFoundError("no key")

    with monkeypatch.context() as patch:
        patch.setattr(SecretLoader, "load", missing)
        assert failure(target, call).code == "openai_setup_refused"
    assert not bodies and target.spent() == 0

    real = target.verifier._provider.complete

    async def unproved(*args: Any, **kwargs: Any) -> Any:
        return replace(await real(*args, **kwargs), identity_verified=False)

    monkeypatch.setattr(target.verifier._provider, "complete", unproved)
    error = failure(target, call)
    assert error.code == "model_unverified" and len(error.reply_sha256s) == 1


def test_the_job_limit_is_shared_by_concurrent_calls_and_holds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = rig(tmp_path, monkeypatch, reference_profile(max_calls_per_job=1))
    call = first_call(target)
    calls = [one_reference(call, 0), one_reference(call, 1)]
    # Either call may win. Both ids are offered, and a reply for the wrong one is refused too.
    bodies = mock_sdk(monkeypatch, [response(verdicts(R1="keep"), chat=False)] * 2)

    def attempt(item: dict[str, Any]) -> str:
        admit(target)
        try:
            target.verifier(**item)
        except ReferenceVerifierError as error:
            return error.code
        return "answered"

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(attempt, calls))
    assert codes.count("budget_exhausted") == 1
    assert len(bodies) == 1 and target.spent() == 1


def test_each_distinct_call_books_its_own_reservation_and_a_replay_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = rig(tmp_path, monkeypatch)
    call = first_call(target)
    first, second = one_reference(call, 0), one_reference(call, 1)
    replies = [response(verdicts(**{name: "keep"}), chat=False) for name in ("R1", "R2")]
    bodies = mock_sdk(monkeypatch, [*replies, replies[0]])
    admit(target)
    ids = {target.verifier(**item).call_id for item in (first, second)}
    assert len(ids) == 2 and target.spent() == 2
    failure(target, first)
    assert len(bodies) == 2 and target.spent() == 2


# --- the codec accepts exactly what the stage parser accepts ----------------------------------


@pytest.fixture(scope="module")
def codec() -> ReferenceCodec:
    return ReferenceCodec(RuntimeSettings.model_validate(reference_profile(look=True)))


def _contract(codec: ReferenceCodec, payload: dict[str, Any], prompt: str) -> Any:
    admission = CallAdmission(
        role="reference_verifier", mode="generate", original_sha256=digest(prompt)
    )
    request = ProviderRequest("call", "", "", compact(payload), {}, ())
    return codec(request, admission)


REASONS = st.sampled_from(["seen", "", " ", "x" * 400, "x" * 401, 7, None])


@given(
    rows=st.lists(
        st.fixed_dictionaries(
            {
                "id": st.sampled_from(["R1", "R2", "R3", "r1", "Q1", "Q2", ""]),
                "verdict": st.sampled_from(
                    ["keep", "drop_conflict", "unknown", "met", "not_met", "Keep", "", None]
                ),
                "reason": REASONS,
            }
        ),
        max_size=3,
    ),
    look=st.booleans(),
    extra=st.booleans(),
)
def test_property_the_transport_accepts_only_replies_the_stage_accepts(
    codec: ReferenceCodec, rows: list[dict[str, Any]], look: bool, extra: bool
) -> None:
    if look:
        contract = _contract(
            codec,
            {
                "task": "generation_reference_second_look",
                "request_text": PROMPT,
                "rows": [{"row_id": "Q1", "requirement_text": "t", "reference_positions": [2]}],
                "images": [
                    {"position": 1, "role": "candidate"},
                    {"position": 2, "role": "reference", "subject": "s"},
                ],
            },
            PROMPT,
        )
        key, name = "rows", "row_id"
    else:
        contract = _contract(
            codec,
            {
                "task": "generation_reference_verification",
                "request_text": PAIR,
                "requirements": [],
                "images": [
                    {"position": i, "reference_id": f"R{i}", "subject": "s", "keywords": ["k"]}
                    for i in (1, 2)
                ],
            },
            PAIR,
        )
        key, name = "verdicts", "reference_id"
    reply: dict[str, Any] = {
        key: [{name: r["id"], "verdict": r["verdict"], "reason": r["reason"]} for r in rows]
    }
    if extra:
        reply["note"] = "x"
    text = json.dumps(reply)
    stage = parse_readings(text, ["Q1"], 400) if look else parse_verdicts(text, ["R1", "R2"])
    try:
        _validate_reader_payload(reply, contract.schema)
        contract.validate(reply)
    except Exception:
        accepted = False
    else:
        accepted = True
    assert accepted is (stage is not None)
