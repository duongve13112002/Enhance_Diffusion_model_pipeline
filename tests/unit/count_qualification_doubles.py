"""Labelled doubles of a verified count-verifier qualification (R3-COUNT-VERIFIER-QUAL).

``qualified_route`` stands for the ``QualifiedCountRoute`` that ``verified_route`` returns for
a bound, passing report; nothing here ran a verifier, and it is never live evidence.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image

from image_correction.audit_plan import RequirementStatus
from image_correction.config import RuntimeSettings
from image_correction.count_observation import (
    CountBound,
    CountDirection,
    attested_total,
    change_of,
    observe_count,
)
from image_correction.count_qualification import (
    KIND_REVISIONS,
    CountKind,
    CountVerifierSet,
    QualifiedCountRoute,
    QualifiedKind,
    report_digest,
    run_qualification,
    set_digest,
    write_report,
)
from image_correction.language_fields import CountReading
from image_correction.paths import ProjectPaths
from image_correction.verification_contracts import (
    RequirementCheck,
    VerificationEvidenceSource,
    VerificationPayload,
    VerificationProvenance,
    VerificationRecommendation,
    VerificationReport,
)
from image_correction.visual_verifier import (
    VisualVerificationRequest,
    VisualVerifierError,
    observation_prompt,
)

# Test-only digests of the stood-in report and route.
REPORT_SHA256 = "a" * 64
ROUTE_SHA256 = "b" * 64
# Test-only: the language sets an English-only qualification measured (the primary subtag of the
# labelled case tag), and the planner tags of a reading that lies inside it.
ENGLISH_SIGNATURES: frozenset[frozenset[str]] = frozenset({frozenset({"en"})})
ENGLISH_TAGS: tuple[str, ...] = ("en",)


def fixture_carrier_fields(
    plan: Any,
    tags: tuple[str, ...],
    *,
    readings: Mapping[str, CountReading],
) -> dict[str, Any]:
    """Bind explicitly declared model readings to stable requirement IDs, without prose lookup."""
    from image_correction.count_reading_carrier import (
        CountReadingApproval,
        CountReadingCarrier,
        check_carrier,
    )
    from tests.support.field_readings import plan_readings

    if not isinstance(readings, Mapping):
        raise ValueError("explicit requirement-ID readings required")
    declared = plan_readings(plan, readings)
    approvals = tuple(
        CountReadingApproval(
            requirement_id=key,
            basis=reading.basis,  # type: ignore[arg-type]
            value=reading.value,
            value_high=reading.value_high,
            unit=reading.unit,  # type: ignore[arg-type]
            digit_bound=reading.digit_bound,
            noun_quote=reading.noun,
        )
        for key, reading in declared.items()
    )
    carrier = CountReadingCarrier(approvals, tags)
    check_carrier(approvals, tags, carrier.digest(), set(declared))
    return {
        "count_readings": [item.model_dump(mode="json") for item in approvals],
        "count_languages": list(tags),
        "count_readings_sha256": carrier.digest(),
    }


def with_english_carrier(
    evidence: Any, plan: Any, tags: tuple[str, ...], *, readings: Mapping[str, CountReading]
) -> dict[str, Any]:
    """``evidence`` (a dict or nothing) plus the carrier fields of ``plan`` (tagged ``tags``).

    Carrier fields the caller already put in ``evidence`` win, so a test can store its own.
    """

    base: dict[str, Any] = dict(evidence) if isinstance(evidence, dict) else {}
    return {**fixture_carrier_fields(plan, tags, readings=readings), **base}


def with_english_request(
    request: dict[str, Any], tags: tuple[str, ...], *, readings: Mapping[str, CountReading]
) -> dict[str, Any]:
    """``request`` with a carrier in its evidence, derived from its reviewed plan."""

    plan = request.get("reviewed_plan", {}).get("plan")
    return {
        **request,
        "evidence": with_english_carrier(request.get("evidence"), plan, tags, readings=readings),
    }


def png(gray: int, size: tuple[int, int] = (4, 4)) -> bytes:
    stream = io.BytesIO()
    Image.new("L", size, gray).save(stream, format="PNG")
    return stream.getvalue()


@dataclass
class ScriptedVerifier:
    """A labelled double of ``VisualVerifier.verify_live``: it answers the registered truth.

    ``truth`` maps a candidate digest to the true ``(source, candidate)`` counts. ``lies``
    maps a request id (``case_id.index``) to the candidate count reported instead
    (a false reading); ``fail`` maps request IDs to a verifier error code. ``provenance``
    overrides provenance fields.
    """

    truth: dict[str, tuple[int, int]]
    provider_id: str = "qwen"
    model_id: str = "qwen35-2b"
    lies: dict[str, int] = field(default_factory=dict)
    fail: dict[str, str] = field(default_factory=dict)
    provenance: dict[str, Any] = field(default_factory=dict)
    status: Mapping[str, RequirementStatus] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not isinstance(self.status, Mapping):
            raise ValueError("explicit request-ID status mapping required")

    async def verify_live(
        self, request: VisualVerificationRequest, *, deadline_monotonic: float | None = None
    ) -> VerificationReport:
        (row,) = request.requirements
        claim = row.count_text
        assert claim is not None and row.count_entities
        self.calls.append(claim)
        await asyncio.sleep(0)
        key = request.request_id
        code = self.fail.get(key)
        if code is not None:
            raise VisualVerifierError(code, "test-only verifier failure")
        source, observed = self.truth[request.candidate.descriptor.sha256]
        observed = self.lies.get(key, observed)
        entities = tuple(row.count_entities)
        # The request row carries the registered checked reading (no word of the claim is read).
        checked = None if row.count_reading is None else row.count_reading.as_reading()
        if row.count_source:
            change = change_of(claim, entities, fields=True, reading=checked)
            assert change is not None
            reading = observe_count(
                claim,
                CountBound.RELATIVE,
                abs(change),
                observed,
                entities,
                source=source,
                fields=True,
                reading=checked,
            )
        else:
            (reference,) = request.count_source_references or (None,)
            assert reference is None
            requested = _total(claim, entities, checked)
            reading = observe_count(
                claim, CountBound.EXACT, requested, observed, entities, fields=True, reading=checked
            )
        matched = reading.typed and reading.direction is CountDirection.MATCH
        status = self.status.get(key) or (
            RequirementStatus.SATISFIED if matched else RequirementStatus.VIOLATED
        )
        check = RequirementCheck(
            requirement_id=row.requirement_id, status=status, evidence="test-only", count=reading
        )
        prompt = observation_prompt(request)
        provenance = VerificationProvenance.model_validate(
            {
                "independence_scope": "trust_all",
                "verifier_provider_id": self.provider_id,
                "verifier_model_id": self.model_id,
                "planner_provider_id": request.planner_provider_id,
                "planner_model_id": request.planner_model_id,
                "evidence_source": VerificationEvidenceSource.LIVE_SERVICE,
                "prompt_revision": prompt.prompt_revision,
                "prompt_sha256": prompt.prompt_sha256,
                "source_sha256": request.source.descriptor.sha256,
                "candidate_sha256": request.candidate.descriptor.sha256,
                **self.provenance,
            }
        )
        # Test-only: the payload's registry coverage is not under test here.
        payload = VerificationPayload.model_construct(
            schema_version="0.5",
            stage="verify",
            checks=(check,),
            preservation_checks=(),
            new_issues=(),
            uncertainties=(),
            recommendation=VerificationRecommendation.ACCEPT,
        )
        return VerificationReport(payload=payload, provenance=provenance)


def _total(claim: str, entities: tuple[str, ...], checked: Any) -> int:
    total = attested_total(claim, entities, fields=True, reading=checked)
    assert total is not None
    return total


def write_case_images(root: Path, cases: list[dict[str, Any]]) -> dict[str, tuple[int, int]]:
    """Write a distinct PNG pair per case under ``root``; fill digests; return the truth."""

    truth: dict[str, tuple[int, int]] = {}
    for index, case in enumerate(cases):
        for role, gray in (("source", 2 * index), ("candidate", 2 * index + 1)):
            data = png(gray % 256, (4 + index // 128, 4))
            path = root / case[f"{role}_image"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            case[f"{role}_sha256"] = hashlib.sha256(data).hexdigest()
        truth[case["candidate_sha256"]] = (case["source_count"], case["candidate_count"])
    return truth


def label(text: str, kind: str, expected: int, noun: str) -> dict[str, Any]:
    """One registered claim label of a ``/3`` set (test-only, labelled example data).

    ``noun`` is the declared ``noun_quote`` (decision 637); every caller states it.
    """

    return {"text": text, "kind": kind, "expected_total": expected, "noun_quote": noun}


def cups_case(index: int, *, source: int = 2, candidate: int = 3) -> dict[str, Any]:
    """A test-only case: totals N-1, N, N+1 and the relative claims N and N+1.

    The claims are registered ``/3`` labels (kind and expected total are user data, no grammar).
    """

    totals = (candidate - 1, candidate, candidate + 1)
    claims = [label(f"{total} cups", "total", total, "cups") for total in totals]
    for total in (candidate, candidate + 1):
        if total - source > 0:
            claims.append(label(f"add {total - source} more cups", "relative", total, "cups"))
    return {
        "case_id": f"case-{index:03d}",
        "language": "en",
        "entity": "cups",
        "source_image": f"data/count-set/{index:03d}/source.png",
        "source_count": source,
        "candidate_image": f"data/count-set/{index:03d}/candidate.png",
        "candidate_count": candidate,
        "claims": claims,
    }


# Test-only ``with_block`` changes that turn the count route off (R-256 route none).
ROUTE_NONE: dict[str, Any] = {
    "route": "none",
    "use": None,
    "qualification": None,
    "relative_count": {"method": "unverified"},
    "sam": None,
    # Decision 659: no sam concept call and no vlm source counter, so no local VLM block.
    "local_vlm": None,
}


LOCAL_COUNT_VLM: dict[str, Any] = {
    "provider_id": "local",
    "model_id": "qwen35-2b",
    "timeout_seconds": 120.0,
}


def block_needs_local_vlm(document: dict[str, Any]) -> bool:
    """Decision 659 presence rule on a raw block: a local concept call or a vlm source counter."""

    sam = document.get("sam")
    relative = document.get("relative_count") or {}
    translates = isinstance(sam, dict) and sam.get("concept_provider_id") == "local"
    return bool(translates or relative.get("source_counter") == "vlm")


def reconcile_local_vlm(document: dict[str, Any], *, spelled: bool) -> dict[str, Any]:
    """Set ``local_vlm`` when the block needs it, drop it otherwise (test helper).

    A test that spells ``local_vlm`` itself (``spelled``) keeps its value, so the refusal tests
    still reach the validator with a wrong presence; every other builder follows the rule.
    """

    if spelled:
        return document
    if block_needs_local_vlm(document):
        document.setdefault("local_vlm", dict(LOCAL_COUNT_VLM))
    else:
        document.pop("local_vlm", None)
    return document


def with_block(settings: RuntimeSettings, **block: Any) -> RuntimeSettings:
    """``settings`` with ``count_verification`` changes revalidated (test-only override).

    Each key replaces the block's key; ``None`` removes it. ``local_vlm`` follows the presence
    rule unless the caller spells it.
    """

    current = settings.count_verification
    assert current is not None
    dumped = current.model_dump(mode="python") | block
    document = {key: value for key, value in dumped.items() if value is not None}
    reconcile_local_vlm(document, spelled="local_vlm" in block)
    document["generation"] = current.generation
    updated = type(current).model_validate(document)
    # ``model_copy`` skips the validator that lists a cloud counter's provider as an attester
    # (decision 537); resolve re-checks it, so the override lists what the block now needs.
    verification = settings.verification
    listed = tuple(verification.attesting_providers)
    needed = tuple(
        provider
        for provider in ("claude", "gemini")
        if getattr(updated, provider, None) is not None and provider not in listed
    )
    if needed:
        verification = verification.model_copy(update={"attesting_providers": (*listed, *needed)})
    return settings.model_copy(update={"count_verification": updated, "verification": verification})


def bound_settings(
    settings: RuntimeSettings, root: Path, *, cases: int = 1, report: str = "runs/count/q.json"
) -> RuntimeSettings:
    """Run a real qualification with the scripted double on a tiny registered set under
    ``root``, write its report and return ``settings`` bound to it with ``use: attest``.

    The run is a labelled double (no live verifier); thresholds are test-only (min 1, max 0).
    """

    documents = [cups_case(index) for index in range(cases)]
    truth = write_case_images(root, documents)
    count_set = CountVerifierSet.model_validate(
        {"schema_version": "count-verifier-set/3", "set_id": "test-set", "cases": documents}
    )
    thresholds = {
        "min_cases": 1,
        "max_false_attestations": 0,
        "min_attested_positive_rate": 0.1,
        "confidence": 0.95,
    }
    pinned = with_block(
        settings,
        use="qualify_only",
        qualification={"set_sha256": set_digest(count_set), "report_path": None, **thresholds},
    )
    verifier = ScriptedVerifier(
        truth, settings.verification.provider_id, settings.verification.model_id
    )
    paths = ProjectPaths(root)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(
            asyncio.run, run_qualification(pinned, paths, count_set, verifier, concurrency=2)
        ).result()
    assert result.passed
    write_report(result, paths.resolve(report, approved_directories={"runs"}))
    return with_block(
        pinned,
        use="attest",
        qualification={
            "set_sha256": set_digest(count_set),
            **thresholds,
            "report_path": report,
            "report_sha256": report_digest(result),
        },
    )


def qualified_route(
    provider_id: str,
    model_id: str,
    *,
    max_count: int = 999,
    kinds: tuple[CountKind, ...] = ("total", "relative"),
    language_sets: frozenset[frozenset[str]] = ENGLISH_SIGNATURES,
) -> QualifiedCountRoute:
    return QualifiedCountRoute(
        report_sha256=REPORT_SHA256,
        route_sha256=ROUTE_SHA256,
        route_kind="vlm",
        provider_id=provider_id,
        model_id=model_id,
        kinds=tuple(
            QualifiedKind(kind=kind, prompt_revision=KIND_REVISIONS[kind], max_count=max_count)
            for kind in kinds
        ),
        language_sets=language_sets,
    )


def bound_block() -> dict[str, Any]:
    """A test-only report binding, valid in shape; only load resolves the file."""

    return {
        "set_sha256": "c" * 64,
        "min_cases": 60,
        "max_false_attestations": 1,
        "min_attested_positive_rate": 0.8,
        "confidence": 0.95,
        "report_path": "runs/count-verifier/report.json",
        "report_sha256": REPORT_SHA256,
    }


def suite_route(
    *, max_count: int = 999, kinds: tuple[CountKind, ...] = ("total", "relative")
) -> QualifiedCountRoute:
    """A qualification of the coordinator suite's verifier (``passed_result`` provenance)."""

    from test_candidate_coordinator import passed_result

    visual = passed_result().visual_report
    assert visual is not None
    provenance = visual.provenance
    return qualified_route(
        provenance.verifier_provider_id,
        provenance.verifier_model_id,
        max_count=max_count,
        kinds=kinds,
    )
