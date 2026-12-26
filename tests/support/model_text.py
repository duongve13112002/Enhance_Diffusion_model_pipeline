"""Explicit CPU reading fixtures for pre-existing orchestration tests, not semantic evidence."""

import hashlib
import json
from collections.abc import Awaitable, Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from functools import wraps
from inspect import signature
from typing import Any

from image_correction.audit_plan import AuditPlan, PlacementPlanData
from image_correction.auto_reference_negation_judge import NegationJudgeReply
from image_correction.config import ImageReaderSettings, ResolvedRuntimeSettings
from image_correction.model_text_contract import (
    ModelTextField,
    PlanTextReading,
    ReadingReceipt,
    verify_receipt,
)
from image_correction.model_text_reader import (
    MODEL_TEXT_TEMPLATE_SHA256,
    ModelTextReader,
    bound_model_text_job,
)
from image_correction.reader_judges import ReaderIdentity

FIXTURE_WRITER = ReaderIdentity("local", "qwen35-2b")
FIXTURE_READER = ReaderIdentity("local", "fixture-reader")


def clear_reader(
    *,
    unsafe_field_ids: Collection[str] = (),
    settings: ImageReaderSettings | None = None,
    identity: ReaderIdentity = FIXTURE_READER,
    max_envelope_bytes: int = 65536,
) -> ModelTextReader:
    """The test explicitly labels its fixture text as having no image reference."""

    if isinstance(unsafe_field_ids, str | bytes) or any(
        not isinstance(value, str) for value in unsafe_field_ids
    ):
        raise ValueError("explicit unsafe field-ID collection required")
    unsafe = frozenset(unsafe_field_ids)

    def judge(**kwargs: Any) -> NegationJudgeReply:
        request = json.loads(kwargs["user_text"])
        if not unsafe <= {item["field_id"] for item in request["fields"]}:
            raise ValueError("unsafe fixture field ID is outside the request")
        response = json.dumps(
            {
                "request_sha256": request["request_sha256"],
                "binding_sha256": request["binding_sha256"],
                "fields": [
                    {
                        "field_id": item["field_id"],
                        "presence": "present" if item["field_id"] in unsafe else "absent",
                        "outside_roster": item["field_id"] in unsafe,
                        "indexes": [
                            {"index": index, "verdict": "absent"} for index in item["image_indexes"]
                        ],
                    }
                    for item in request["fields"]
                ],
            }
        )
        return NegationJudgeReply(
            response,
            hashlib.sha256(response.encode()).hexdigest(),
            identity.model_id,
            identity.model_id,
        )

    settings = settings or ImageReaderSettings.model_validate(
        {
            "mode": "judge",
            "provider_id": "local",
            "role": "audit",
            "require_different_model": True,
            "timeout_seconds": 5.0,
            "max_calls": 10,
            "max_unbound_rereads": 1,
        }
    )
    return ModelTextReader(settings, identity, judge, max_envelope_bytes)


@contextmanager
def reading_job(text: str, *, allow_cloud: bool = False) -> Iterator[None]:
    with bound_model_text_job(
        request_id="fixture-job",
        request_sha256=hashlib.sha256(text.encode()).hexdigest(),
        allow_cloud=allow_cloud,
        cancelled=lambda: False,
        remaining_seconds=lambda: 60.0,
        replay=False,
    ):
        yield


def enable_fixture_reader(data: dict[str, Any]) -> dict[str, Any]:
    """Explicit test policy: same-model reading is labelled and permitted by this fixture."""
    fields = data["requirement_planner"]["language_fields"]
    fields["mode"] = "required"
    # Test-only C11 e3 keys (required under mode required): no split call.
    fields.setdefault("mixed_span_repair_max_calls", 0)
    fields.setdefault("mixed_span_repair_timeout_seconds", 30.0)
    fields.setdefault("mixed_span_repair_max_split_items", 64)
    fields["model_text_reader"].update(mode="judge", require_different_model=False)
    if data.get("knowledge") is not None:
        # A store batch is never re-read, so its policy block has no ``max_unbound_rereads``.
        data["knowledge"]["index"]["transfer_reader"] = {
            **{k: v for k, v in fields["model_text_reader"].items() if k != "max_unbound_rereads"},
            "max_envelope_bytes": data["requirement_planner"]["max_response_bytes"],
        }
    if "vlm_role_backends" in data:
        # Decision 1011: the reader roles this fixture turns on are bound to a backend.
        from tests.support.vlm_backend_profiles import bind_used_roles

        bind_used_roles(data)
    return data


def configured_clear_reader(resolved: ResolvedRuntimeSettings) -> ModelTextReader:
    from image_correction.reader_judges import configured_reader_identity

    planner = resolved.settings.requirement_planner
    assert planner is not None
    settings = planner.language_fields.model_text_reader
    return clear_reader(
        settings=settings,
        identity=configured_reader_identity(resolved, settings),
        max_envelope_bytes=planner.max_response_bytes,
    )


def fixture_plan_reading(
    plan: AuditPlan | PlacementPlanData,
    owners: Mapping[str, Sequence[str | tuple[str, str | None]]],
    *,
    original: str,
    roster: tuple[str, ...],
    resolved: ResolvedRuntimeSettings,
    allow_cloud: bool,
) -> PlanTextReading:
    """Real binding over explicitly labelled fixture answers; never live model evidence."""
    from image_correction.auto_reference_synthesis import _plan_text_fields
    from image_correction.model_text_contract import FieldWriter, digest

    configured = configured_clear_reader(resolved)
    # Owners are ``(ledger id, sub-span subject)`` pairs (C11 round 2); callers that list plain
    # requirement ids own their edit with the plan's ENTITY text.
    normalized = {
        edit_id: [item if isinstance(item, tuple) else (item, None) for item in owned]
        for edit_id, owned in owners.items()
    }
    fields = _plan_text_fields(plan, normalized, FIXTURE_WRITER)
    with reading_job(original, allow_cloud=allow_cloud):
        receipt = configured.read(fields, roster)
    return PlanTextReading(
        receipt=receipt,
        plan_sha256=digest(plan.model_dump(mode="json")),
        settings=configured.settings,
        max_envelope_bytes=configured.max_envelope_bytes,
        roster=roster,
        allow_cloud=allow_cloud,
        writers=tuple(
            FieldWriter(
                path=item.path, provider_id=item.writer.provider_id, model_id=item.writer.model_id
            )
            for item in fields
        ),
    )


def fixture_reading_job[**P, T](
    function: Callable[P, Awaitable[T]],
) -> Callable[P, Awaitable[T]]:
    """Give an existing async orchestration harness an explicit bounded fixture job."""

    @wraps(function)
    async def wrapped(*args: P.args, **kwargs: P.kwargs) -> T:
        bound = signature(function).bind(*args, **kwargs)
        bound.apply_defaults()
        with reading_job(bound.arguments["original"]):
            return await function(*args, **kwargs)

    return wrapped


def labelled_image_answers(
    payload: Mapping[str, Any],
    *,
    affirmed: Collection[int] = (),
    unknown: Collection[int] = (),
    model_id: str = "judge",
) -> NegationJudgeReply:
    """Translate explicit old test labels into the shared protocol, not natural-language rules."""
    indexes = payload["fields"][0]["image_indexes"]
    content = json.dumps(
        {
            "request_sha256": payload["request_sha256"],
            "binding_sha256": payload["binding_sha256"],
            "fields": [
                {
                    "field_id": "F1",
                    "presence": "unknown" if unknown else "present" if affirmed else "absent",
                    "outside_roster": any(index not in indexes for index in (*affirmed, *unknown)),
                    "indexes": [
                        {
                            "index": index,
                            "verdict": "unknown"
                            if index in unknown
                            else "affirmed"
                            if index in affirmed
                            else "absent",
                        }
                        for index in indexes
                    ],
                }
            ],
        }
    )
    return NegationJudgeReply(
        content, hashlib.sha256(content.encode()).hexdigest(), model_id, model_id
    )


def fixture_enhancement_lineage(
    text: str, roster: tuple[str, ...], lineage: Mapping[str, Any]
) -> dict[str, Any]:
    """A labelled injected stage emits a real bound receipt over its explicit fixture answer."""
    configured = clear_reader()
    receipt = configured.read(
        (ModelTextField("enhancer.candidate", text, FIXTURE_WRITER, ()),), roster
    )
    return {
        **lineage,
        "model_text_reading": receipt.model_dump(mode="json"),
        "model_text_writer": {
            "provider_id": FIXTURE_WRITER.provider_id,
            "model_id": FIXTURE_WRITER.model_id,
        },
        "model_text_roster": list(roster),
    }


def verify_fixture_enhancement(
    text: str,
    roster: tuple[str, ...],
    lineage: Mapping[str, Any],
    *,
    request_sha256: str,
    allow_cloud: bool,
) -> bool:
    configured = clear_reader()
    try:
        return tuple(lineage["model_text_roster"]) == roster and verify_receipt(
            ReadingReceipt.model_validate(lineage["model_text_reading"]),
            fields=(ModelTextField("enhancer.candidate", text, FIXTURE_WRITER, ()),),
            roster=roster,
            settings=configured.settings,
            reader=configured.reader,
            request_sha256=request_sha256,
            template_sha256=MODEL_TEXT_TEMPLATE_SHA256,
            allow_cloud=allow_cloud,
            max_envelope_bytes=configured.max_envelope_bytes,
        )
    except (ValueError, KeyError, TypeError):
        return False
