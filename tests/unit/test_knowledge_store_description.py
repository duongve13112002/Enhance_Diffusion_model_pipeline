"""CPU contracts with synthetic images and labelled VLM doubles."""

from __future__ import annotations

import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import knowledge_store_description_run as journal
from image_correction.knowledge_curator_import import AssetSource, CuratorImportError, PlannedImport
from image_correction.knowledge_declared_names_settings import (
    DeclaredNamesSettings,
    StoreDescriptionSettings,
)
from image_correction.knowledge_import import ValidatedRaster
from image_correction.knowledge_store_description import (
    DescriptionCall,
    DescriptionSchedule,
    plan_description_calls,
    validate_description_reply,
)
from image_correction.knowledge_store_description_lanes import (
    ClaudeDescriptionSender,
    LocalDescriptionSender,
    OpenAIDescriptionSender,
)
from image_correction.knowledge_store_description_run import DescriptionCompletion, run_descriptions
from image_correction.reference_representatives import ReferenceSelectionSettings
from tests.knowledge_curator_support import png_bytes

BINDING = "a" * 64
MODEL = "fixture-vision-model"
SELECTION = ReferenceSelectionSettings(
    representatives_per_concept=2,
    near_duplicate_cosine=0.99,
    max_pictures_per_concept=2,
    order_policy=("representative_rank",),
)


def settings(path: Path, **overrides: Any) -> StoreDescriptionSettings:
    return StoreDescriptionSettings.model_validate(
        {
            "vlm_profile": "configs/fixture.yaml",
            "journal_directory": str(path),
            "vector_binding_sha256": BINDING,
            "max_calls": 4,
            "max_items_per_call": 2,
            "max_images_per_call": 4,
            "max_image_bytes_per_call": 10000,
            "max_prompt_bytes": 10000,
            "max_reply_bytes": 10000,
            "timeout_seconds": 2.5,
            **overrides,
        }
    )


def _source() -> tuple[PlannedImport, dict[str, tuple[float, ...]]]:
    drafts = []
    pictures = []
    assets = {}
    vectors = {}
    for folder, colors in (("a", (10, 11)), ("b", (12, 13))):
        ids = [f"concept-{folder}-{index}" for index in range(2)]
        drafts.extend(
            {
                "folder": folder,
                "concept_id": item,
                "keyword": item,
                "description": "Curated context",
            }
            for item in ids
        )
        for index, color in enumerate(colors):
            data = png_bytes((color, 20, 30))
            picture_hash = sha256(data).hexdigest()
            path = f"{folder}/{index}.png"
            pictures.append(
                {
                    "path": path,
                    "sha256": picture_hash,
                    "links": [{"concept_id": item} for item in ids],
                }
            )
            assets[path] = AssetSource(
                path,
                picture_hash,
                "image/png",
                len(data),
                lambda data=data: data,
                ValidatedRaster("image/png", 2, 2),
            )
            vectors[picture_hash] = (1.0, 0.0) if index == 0 else (0.0, 1.0)
    return PlannedImport((), assets, (), (), {"drafts": drafts, "pictures": pictures}), vectors


@pytest.fixture
def source() -> tuple[PlannedImport, dict[str, tuple[float, ...]]]:
    return _source()


def plan(
    source: tuple[PlannedImport, dict[str, tuple[float, ...]]],
    policy: StoreDescriptionSettings,
    *,
    input_sha256: str = BINDING,
    provider: str = "claude",
) -> DescriptionSchedule:
    import_plan, vectors = source
    return plan_description_calls(
        import_plan,
        policy,
        SELECTION,
        vectors.get,
        source_sha256=input_sha256,
        config_sha256=BINDING,
        provider=provider,
        model=MODEL,
        paid=provider != "local",
        max_description_characters=128,
    )


def reply(call: DescriptionCall) -> dict[str, Any]:
    return {
        "items": [
            {
                "concept_id": item.concept_id,
                "picture_sha256": list(item.pictures),
                "description": f"A visual description of {item.keyword}.",
            }
            for item in call.items
        ]
    }


class SenderDouble:
    def __init__(self, body: str | None = None) -> None:
        self.body = body
        self.sent: list[DescriptionCall] = []

    @contextmanager
    def open(self) -> Iterator[SenderDouble]:
        yield self

    def preflight(self, calls: Any, sources: Any) -> None:
        pass

    def send(self, call: DescriptionCall, call_id: str, sources: Any) -> DescriptionCompletion:
        self.sent.append(call)
        content = json.dumps(reply(call)) if self.body is None else self.body
        return DescriptionCompletion(
            provider="claude",
            model=MODEL,
            request_sha256=call.sha256,
            reply_sha256=sha256(content.encode()).hexdigest(),
            content=content,
        )


def test_schedule_matches_dispatch_and_completed_run_replays_without_sender(
    project_tmp: Path, source: tuple[PlannedImport, dict[str, tuple[float, ...]]]
) -> None:
    policy = settings(project_tmp, max_items_per_call=1)
    schedule = plan(source, policy)
    assert schedule.report()["calls_by_folder"] == {"a": 2, "b": 2}
    assert schedule.report()["calls_by_provider"] == {"claude": 4}
    assert schedule.report()["budget"]["paid_calls"] == 4
    sender = SenderDouble()
    assert not sender.sent
    arguments = (project_tmp.parent, policy, schedule, schedule.sha256, source[0].sources)
    first = run_descriptions(*arguments, verify_input=lambda: None, open_sender=sender.open)
    assert tuple(sender.sent) == schedule.calls
    assert len(first[0]) == 4
    second = run_descriptions(*arguments, verify_input=lambda: None)
    assert first == second
    assert len(sender.sent) == 4


def test_changed_source_and_unapproved_schedule_refuse_before_sender(
    project_tmp: Path, source: tuple[PlannedImport, dict[str, tuple[float, ...]]]
) -> None:
    policy = settings(project_tmp)
    schedule = plan(source, policy)
    changed = plan(source, policy, input_sha256="b" * 64)
    assert changed.calls == schedule.calls
    sender = SenderDouble()
    extra = replace(schedule, calls=(*schedule.calls, schedule.calls[0]))
    for proposed, approval in (
        (changed, schedule.sha256),
        (schedule, None),
        (extra, schedule.sha256),
    ):
        with pytest.raises(CuratorImportError, match="approved description schedule"):
            run_descriptions(
                project_tmp.parent,
                policy,
                proposed,
                approval,
                source[0].sources,
                verify_input=lambda: None,
                open_sender=sender.open,
            )
    assert not sender.sent and not list(project_tmp.glob("description-*"))


@pytest.mark.parametrize(
    "fault", ["cut", "refusal", "wrong-picture", "duplicate", "off-roster", "nfd"]
)
def test_invalid_reply_publishes_no_reply_file(
    project_tmp: Path,
    source: tuple[PlannedImport, dict[str, tuple[float, ...]]],
    fault: str,
) -> None:
    policy = settings(project_tmp)
    schedule = plan(source, policy)
    document = reply(schedule.calls[0])
    items = document["items"]
    if fault == "refusal":
        items[0]["description"] = None
    elif fault == "wrong-picture":
        items[0]["picture_sha256"] = [BINDING]
    elif fault == "duplicate":
        items[1] = items[0]
    elif fault == "off-roster":
        items[0]["concept_id"] = "concept-extra"
    elif fault == "nfd":
        items[0]["description"] = "e\u0301"
    body = json.dumps(document)
    sender = SenderDouble(body[:-1] if fault == "cut" else body)
    with pytest.raises(CuratorImportError, match="description reply"):
        run_descriptions(
            project_tmp.parent,
            policy,
            schedule,
            schedule.sha256,
            source[0].sources,
            verify_input=lambda: None,
            open_sender=sender.open,
        )
    assert not list(project_tmp.glob("*.json"))
    assert len(sender.sent) == 1
    with pytest.raises(CuratorImportError, match="unresolved dispatch"):
        run_descriptions(
            project_tmp.parent,
            policy,
            schedule,
            schedule.sha256,
            source[0].sources,
            verify_input=lambda: None,
            open_sender=sender.open,
        )
    assert len(sender.sent) == 1


def test_resume_after_first_reply_only_sends_remaining_call(
    project_tmp: Path,
    source: tuple[PlannedImport, dict[str, tuple[float, ...]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    policy = settings(project_tmp)
    schedule = plan(source, policy)
    real_publish = journal._publish

    def stop_before_second_claim(root: Path, target: Path, data: bytes) -> bool:
        if target.name.endswith("-1.claim"):
            raise KeyboardInterrupt
        return real_publish(root, target, data)

    sender = SenderDouble()
    arguments = (project_tmp.parent, policy, schedule, schedule.sha256, source[0].sources)
    with monkeypatch.context() as patch:
        patch.setattr(journal, "_publish", stop_before_second_claim)
        with pytest.raises(KeyboardInterrupt):
            run_descriptions(*arguments, verify_input=lambda: None, open_sender=sender.open)
    assert len(list(project_tmp.glob("*.json"))) == 1
    run_descriptions(*arguments, verify_input=lambda: None, open_sender=sender.open)
    assert tuple(sender.sent) == schedule.calls


def test_valid_but_changed_stored_reply_refuses_replay(
    project_tmp: Path, source: tuple[PlannedImport, dict[str, tuple[float, ...]]]
) -> None:
    from image_correction.knowledge_contracts import canonical_json_bytes

    policy = settings(project_tmp)
    schedule = plan(source, policy)
    arguments = (project_tmp.parent, policy, schedule, schedule.sha256, source[0].sources)
    sender = SenderDouble()
    run_descriptions(*arguments, verify_input=lambda: None, open_sender=sender.open)
    record = sorted(project_tmp.glob("description-*.json"))[0]
    payload = json.loads(record.read_bytes())
    document = json.loads(payload["completion"]["content"])
    document["items"][0]["description"] = "Another structurally valid description."
    payload["completion"]["content"] = json.dumps(document)
    record.write_bytes(canonical_json_bytes(payload))
    with pytest.raises(CuratorImportError, match="reply digest mismatch"):
        run_descriptions(*arguments, verify_input=lambda: None, open_sender=sender.open)
    assert len(sender.sent) == 2


def test_missing_or_exhausted_budget_refuses_all_dispatch(
    project_tmp: Path, source: tuple[PlannedImport, dict[str, tuple[float, ...]]]
) -> None:
    class ExhaustedBudgetDouble(SenderDouble):
        def preflight(self, calls: Any, sources: Any) -> None:
            assert len(calls) == 2
            raise CuratorImportError("description budget unavailable")

    policy = settings(project_tmp)
    schedule = plan(source, policy)
    sender = ExhaustedBudgetDouble()
    with pytest.raises(CuratorImportError, match="budget unavailable"):
        run_descriptions(
            project_tmp.parent,
            policy,
            schedule,
            schedule.sha256,
            source[0].sources,
            verify_input=lambda: None,
            open_sender=sender.open,
        )
    assert not sender.sent and not list(project_tmp.glob("description-*"))


def test_concurrent_approved_runs_claim_each_call_once(
    project_tmp: Path, source: tuple[PlannedImport, dict[str, tuple[float, ...]]]
) -> None:
    ready = Barrier(2)

    class ConcurrentSenderDouble(SenderDouble):
        def preflight(self, calls: Any, sources: Any) -> None:
            ready.wait(timeout=30)

    policy = settings(project_tmp)
    schedule = plan(source, policy)
    sender = ConcurrentSenderDouble()

    def run() -> str:
        try:
            run_descriptions(
                project_tmp.parent,
                policy,
                schedule,
                schedule.sha256,
                source[0].sources,
                verify_input=lambda: None,
                open_sender=sender.open,
            )
        except CuratorImportError as error:
            return str(error)
        return "completed"

    with ThreadPoolExecutor(max_workers=2) as workers:
        operations = (workers.submit(run), workers.submit(run))
        assert {operation.result(timeout=30) for operation in operations} == {
            "completed",
            "description call is already claimed",
        }
    assert tuple(sender.sent) == schedule.calls


@pytest.mark.parametrize(
    ("field", "invalid"),
    [
        ("vlm_profile", ""),
        ("journal_directory", ""),
        ("vector_binding_sha256", "unbound"),
        ("max_calls", 0),
        ("max_items_per_call", 0),
        ("max_images_per_call", 0),
        ("max_image_bytes_per_call", 0),
        ("max_prompt_bytes", 0),
        ("max_reply_bytes", 0),
        ("timeout_seconds", 0),
    ],
)
def test_each_enabled_profile_field_refuses_missing_or_invalid(
    project_tmp: Path, field: str, invalid: object
) -> None:
    payload = settings(project_tmp).model_dump()
    with pytest.raises(ValidationError):
        StoreDescriptionSettings.model_validate({**payload, field: invalid})
    del payload[field]
    with pytest.raises(ValidationError):
        StoreDescriptionSettings.model_validate(payload)


@pytest.mark.parametrize(
    "key", ["max_calls", "max_images_per_call", "max_image_bytes_per_call", "max_prompt_bytes"]
)
def test_request_packing_limits_refuse_before_dispatch(
    project_tmp: Path,
    source: tuple[PlannedImport, dict[str, tuple[float, ...]]],
    key: str,
) -> None:
    with pytest.raises(CuratorImportError, match=r"budget|envelope"):
        plan(source, settings(project_tmp, **{key: 1}))


def test_model_describe_requires_explicit_block(project_tmp: Path) -> None:
    base = {
        "separator": "|",
        "visibility_mode": "trust_declaration",
        "description_order": "folder_order",
        "description_mode": "model_describe",
    }
    with pytest.raises(ValidationError, match="description is required"):
        DeclaredNamesSettings.model_validate(base)
    assert (
        DeclaredNamesSettings.model_validate(
            {**base, "description": settings(project_tmp).model_dump()}
        ).description
        is not None
    )


def test_missing_vectors_are_never_replaced(
    project_tmp: Path,
    source: tuple[PlannedImport, dict[str, tuple[float, ...]]],
) -> None:
    with pytest.raises(CuratorImportError, match="missing 4 picture vectors"):
        plan((source[0], {}), settings(project_tmp))
    vectors = dict(source[1])
    del vectors[next(iter(vectors))]
    with pytest.raises(CuratorImportError, match="missing 1 picture vectors"):
        plan((source[0], vectors), settings(project_tmp))


@given(st.text(min_size=1).filter(lambda value: value != "concept-a-0"))
def test_reply_rejects_any_unrequested_concept(other: str) -> None:
    call = plan(_source(), settings(Path("."))).calls[0]
    body = reply(call)
    body["items"][0]["concept_id"] = other
    with pytest.raises(CuratorImportError, match="roster mismatch"):
        validate_description_reply(json.dumps(body), call, 10000)


@pytest.mark.parametrize("provider", ["local", "claude", "openai"])
def test_lanes_send_the_same_ordered_picture_roster(
    project_tmp: Path,
    source: tuple[PlannedImport, dict[str, tuple[float, ...]]],
    provider: str,
) -> None:
    policy = settings(project_tmp, timeout_seconds=7.25)
    call = plan(source, policy, provider=provider).calls[0]
    by_sha = {record.sha256: record for record in source[0].sources.values()}
    content = json.dumps(reply(call))
    reply_hash = sha256(content.encode()).hexdigest()
    labels = tuple(f"REFERENCE:{picture.sha256}" for picture in call.pictures)

    class LaneDouble:
        model_id = MODEL
        settings = SimpleNamespace(model_id=MODEL)
        identity: Any = None

        def request_inline_completion(self, **kwargs: Any) -> Any:
            assert tuple(image.label for image in kwargs["images"]) == labels
            assert kwargs["timeout_seconds"] == policy.timeout_seconds
            return SimpleNamespace(
                model_identity=MODEL,
                finish_reason="stop",
                content=content,
                request_sha256=None,
                sha256=reply_hash,
            )

        def admission_refusal(self, **kwargs: Any) -> None:
            assert kwargs == {"allow_cloud": True, "original_prompt_sha256": call.sha256}

        def bind_transfers(self, **kwargs: Any) -> Any:
            assert kwargs == {"job_id": "fixture-call", "produced": {}}
            return self.identity

        async def complete(self, request: Any, validator: Any, **kwargs: Any) -> Any:
            assert tuple(image.label for image in request.images) == labels
            assert kwargs["deadline"] > 0
            if provider == "openai":
                assert kwargs["send_once"]
            validator(json.loads(content))
            return SimpleNamespace(
                content=content,
                sha256=reply_hash,
                request_sha256=call.sha256,
                identity_verified=True,
            )

    client: Any = LaneDouble()
    if provider == "local":
        sender: Any = LocalDescriptionSender(client, MODEL, policy.timeout_seconds)
    elif provider == "claude":
        sender = ClaudeDescriptionSender(client, client, policy.timeout_seconds)
    else:
        sender = OpenAIDescriptionSender(client, policy.timeout_seconds)
        client.identity = sender._request(call, "fixture-call", by_sha).identity
    result = sender.send(call, "fixture-call", by_sha)
    assert (result.provider, result.model, result.reply_sha256) == (provider, MODEL, reply_hash)


def test_reply_byte_limit_changes_acceptance(
    project_tmp: Path, source: tuple[PlannedImport, dict[str, tuple[float, ...]]]
) -> None:
    policy = settings(project_tmp)
    call = plan(source, policy).calls[0]
    text = json.dumps(reply(call))
    assert validate_description_reply(text, call, policy.max_reply_bytes)
    with pytest.raises(CuratorImportError, match="reply_too_large"):
        validate_description_reply(
            text, call, policy.model_copy(update={"max_reply_bytes": 1}).max_reply_bytes
        )


def test_openai_static_grant_and_registered_codec_match_the_planned_call(
    project_tmp: Path, source: tuple[PlannedImport, dict[str, tuple[float, ...]]]
) -> None:
    from image_correction.openai_vlm_settings import CallAdmission, JobGrant, load_codec
    from image_correction.vlm_provider_ids import DESCRIBE_ROLE

    schedule = plan(source, settings(project_tmp), provider="openai")
    by_sha = {record.sha256: record for record in source[0].sources.values()}
    grant = JobGrant.model_validate(OpenAIDescriptionSender.grant_rows(schedule.calls, by_sha)[0])
    call = schedule.calls[0]
    request = OpenAIDescriptionSender._request(call, "fixture-call", by_sha)
    assert request.identity is not None
    admission = CallAdmission(
        role=DESCRIBE_ROLE,
        mode=grant.mode,
        original_sha256=grant.original_sha256,
        source_receipts=request.identity.source_receipts,
    )
    assert grant.permits(admission)
    codec = load_codec(DESCRIBE_ROLE, None)
    contract = codec(request, admission)
    assert contract.images == tuple(image.label for image in request.images)
    assert contract.validate is not None
    contract.validate(reply(call))
    with pytest.raises(ValueError, match="differs from its codec"):
        codec(replace(request, user_text="Outside the reviewed schedule."), admission)
