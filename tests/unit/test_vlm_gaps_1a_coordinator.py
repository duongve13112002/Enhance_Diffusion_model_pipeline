"""T-VLM-GAPS-1A fix round 1 (B-F1, B-F4): the coordinator drives a registered Gemini count read.

Bug class: a digest handed across a stage boundary is the wrong one (the verifier's call-text
hash instead of the job's ORIGINAL-prompt hash), so every route-``gemini`` read is refused by the
pinned job manifest and the route can never attest. Fail-closed allowlist invariant: the coordinator
gives the Gemini route exactly ``sha256(stored original prompt)``, the manifest-keyed admission
refuses any other digest before a call, and only the qualified Gemini reader (never the other
cloud provider) can attest.

CPU only: the reader is a labelled double of ``GeminiCountReader`` that applies the manifest's
admission rule (a registered digest set) and answers through ``ScriptedVerifier``; no SDK, no key,
no network, no paid call. Nothing here is live evidence.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest
from count_qualification_doubles import (
    ENGLISH_SIGNATURES,
    ScriptedVerifier,
)
from test_automatic_coordinator import automatic_settings
from test_candidate_coordinator import _with_job, job_store, queue_candidate, route
from test_claude_count_attestation import (
    CANDIDATE_SHA256,
    CLAUDE,
    JOB_PROMPT,
    assert_passed,
    decodable,
    reasons,
    stored_source,
)
from test_count_attestation import SERVICE, assert_g17, count_plan, counted_result

from image_correction.candidate_coordinator import CandidateCoordinator, CandidateExecutionContext
from image_correction.claude_settings import CLAUDE_RUNTIME_REVISION
from image_correction.count_qualification import (
    KIND_REVISIONS,
    QualifiedCountRoute,
    QualifiedKind,
)
from image_correction.count_reading_carrier import CountReadingApproval, readings_digest
from image_correction.count_route_reading import (
    COUNT_ROUTE_GEMINI_BUDGET_REFUSED,
    GeminiCountRouteReader,
)
from image_correction.gemini_count_route import GeminiCountBudgetRefusedError
from image_correction.language_fields import CountReading
from image_correction.visual_verifier import VisualVerificationRequest

# Imported pytest fixtures, named here so the import is used.
_FIXTURES = (stored_source,)

GEMINI = ("gemini", "gemini-test-model")
JOB_DIGEST = hashlib.sha256(JOB_PROMPT.encode("utf-8")).hexdigest()


def gemini_route() -> QualifiedCountRoute:
    """A test-only verified ``gemini`` qualification (both kinds, English claims)."""

    return QualifiedCountRoute(
        report_sha256="a" * 64,
        route_sha256="b" * 64,
        route_kind="gemini",
        provider_id=GEMINI[0],
        model_id=GEMINI[1],
        kinds=tuple(QualifiedKind(kind, KIND_REVISIONS[kind], 999) for kind in KIND_REVISIONS),
        language_sets=ENGLISH_SIGNATURES,
    )


@dataclass
class ManifestReader:
    """Labelled double of ``GeminiCountReader``: the pinned manifest is a set of digests.

    A digest outside ``registered`` is refused before any call, as the provider's admission
    does (``admission_refusal``); a registered one is answered by the scripted verifier.
    """

    verifier: ScriptedVerifier
    registered: frozenset[str]
    max_calls_per_job: int | None = 4
    attempts_per_call: int = 1
    spent: dict[str, int] = field(default_factory=dict)
    digests: list[str] = field(default_factory=list)
    requests: list[VisualVerificationRequest] = field(default_factory=list)

    async def calls_spent(self, job_id: str) -> int | None:
        return self.spent.get(job_id, 0)

    async def verify_for_job(
        self,
        request: VisualVerificationRequest,
        *,
        job_id: str,
        original_prompt_sha256: str,
        deadline_monotonic: float | None = None,
    ) -> Any:
        self.digests.append(original_prompt_sha256)
        if original_prompt_sha256 not in self.registered:
            raise GeminiCountBudgetRefusedError("job_unregistered")
        self.requests.append(request)
        self.spent[job_id] = self.spent.get(job_id, 0) + 1
        return await self.verifier.verify_live(request, deadline_monotonic=deadline_monotonic)


def manifest_reader(
    registered: frozenset[str], *, identity: tuple[str, str] = GEMINI
) -> ManifestReader:
    # Claude provenance must bind the pinned SDK revision to validate at all.
    extra = {"verifier_runtime_revision": CLAUDE_RUNTIME_REVISION} if identity == CLAUDE else {}
    verifier = ScriptedVerifier({CANDIDATE_SHA256: (2, 2)}, *identity, provenance=extra)
    return ManifestReader(verifier, registered)


async def run_gemini(project_tmp: Path, job_id: str, reader: ManifestReader) -> tuple[Any, Any]:
    result = decodable(
        counted_result("j", model_reading=CountReading("total", 2, None, "single", False, "apples"))
    )
    store = job_store(project_tmp)
    # A newly authored model declaration, keyed by requirement ID; never read from plan text.
    approval = CountReadingApproval(
        requirement_id="q1",
        basis="total",
        value=2,
        unit="single",
        digit_bound=False,
        noun_quote="apples",
    )
    support_request = {
        "reviewed_plan": {"plan": count_plan()},
        "evidence": {
            "count_readings": [approval.model_dump(mode="json")],
            "count_languages": ["en"],
            "count_readings_sha256": readings_digest((approval,), ("en",)),
        },
    }
    job = queue_candidate(
        store,
        job_id,
        SERVICE,
        authorization_payload=lambda service: json.dumps(
            {
                "service": service,
                "support_request": support_request,
            }
        ).encode(),
        candidate_review_mode="automatic",
    )

    def execute(ctx: CandidateExecutionContext) -> Any:
        return _with_job(result, ctx.job_id)

    chosen = replace(
        automatic_settings(SERVICE),
        automatic_count_pass="count_verified",
        count_qualification=gemini_route(),
        count_route="gemini",
        relative_count_method="unverified",
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route(SERVICE, execute, lambda: None),),
        settings=chosen,
        count_reader=GeminiCountRouteReader(reader),  # type: ignore[arg-type]
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    return store, final


@pytest.mark.asyncio
async def test_a_registered_gemini_read_is_handed_the_jobs_original_prompt_digest(
    project_tmp: Path,
    stored_source: dict[str, Any],
) -> None:
    reader = manifest_reader(frozenset({JOB_DIGEST}))

    store, final = await run_gemini(project_tmp, "gemini-registered", reader)

    # The digest is the stored original prompt's, never the verifier's call-text hash.
    assert reader.digests == [JOB_DIGEST]
    visual = decodable(
        counted_result("j", model_reading=CountReading("total", 2, None, "single", False, "apples"))
    ).visual_report
    assert visual is not None and visual.provenance.prompt_sha256 != JOB_DIGEST
    assert_passed(store, final)


@pytest.mark.asyncio
async def test_the_verifier_call_text_hash_is_a_foreign_digest_and_is_refused_before_a_call(
    project_tmp: Path,
    stored_source: dict[str, Any],
) -> None:
    # The attempt-1 defect: the coordinator handed over ``visual.provenance.prompt_sha256``. A
    # manifest that holds only that hash (or any digest but the job's) must not admit the read.
    visual = decodable(
        counted_result("j", model_reading=CountReading("total", 2, None, "single", False, "apples"))
    ).visual_report
    assert visual is not None
    foreign = frozenset({visual.provenance.prompt_sha256, "0" * 64})
    reader = manifest_reader(foreign)

    store, final = await run_gemini(project_tmp, "gemini-foreign", reader)

    assert reader.digests == [JOB_DIGEST] and reader.requests == []
    assert reader.verifier.calls == []
    assert_g17(store, final)
    assert COUNT_ROUTE_GEMINI_BUDGET_REFUSED in reasons(store, final)


@pytest.mark.asyncio
async def test_a_claude_reading_is_never_attested_by_the_gemini_route(
    project_tmp: Path,
    stored_source: dict[str, Any],
) -> None:
    # B-F4 / M3: the reader provider is held equal to the qualified provider. A reading from the
    # other cloud provider (even a registered, otherwise valid one) keeps G17.
    reader = manifest_reader(frozenset({JOB_DIGEST}), identity=CLAUDE)

    store, final = await run_gemini(project_tmp, "gemini-claude-read", reader)

    assert len(reader.requests) == 1
    assert_g17(store, final)
