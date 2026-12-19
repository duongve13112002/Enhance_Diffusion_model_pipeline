"""T-VLM-GAPS-1B fix round 2: the cloud branches of the sam route's three composition sites.

Fail-closed invariant: a cloud concept provider reaches the route only through the client built for
that provider, and the translator the route identity names is the cloud one (provider and model) at
every site that digests it. Sites under test: the production reader (``_member_reader``), the
library qualification runner (``run_sam_qualification``, which binds a cloud client to the set's
qualification job) and the qualification CLI (a cloud client only with ``--max-concept-calls``).
Every client and SAM executor here is a labelled double; no key is read and no socket opened.
"""

from __future__ import annotations

import asyncio
import copy
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_sam_count_route import ScriptedSam, foreign_case, registered, sam_truth
from test_vlm_gaps_1b_concept_clients import DoubleVerifier, client

import image_correction.concept_provider_clients as clients_module
import image_correction.correction_production as production_module
import image_correction.count_source_counter as source_module
from image_correction.config import RuntimeSettings
from image_correction.count_qualification import (
    CountQualificationError,
    concept_job_sha256,
    run_sam_qualification,
    sam_count_identity,
    sam_translator_identity,
    set_digest,
)
from image_correction.count_route_reading import SamCountRouteReader
from image_correction.paths import ProjectPaths
from image_correction.vlm_selection import identity_digest
from scripts import count_verifier_qualification as script
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_vlm_gaps_1b_config import load, sam_gemini_raw, sam_raw

pytestmark = pytest.mark.usefixtures("no_network")

SENTINEL_CLIENT = object()
SENTINEL_EXECUTOR = object()


def resolved_of(settings: RuntimeSettings) -> Any:
    return SimpleNamespace(settings=settings, project_paths=None)


def refuse_local_client(_resolved: Any) -> Any:
    raise AssertionError("the local verification client must not be composed for a cloud provider")


def recording_factory(seen: list[Any]) -> Any:
    def factory(resolved: Any) -> Any:
        seen.append(resolved)
        return SENTINEL_CLIENT

    return factory


@pytest.mark.parametrize("raw", [sam_raw(), sam_gemini_raw()], ids=["claude", "gemini"])
def test_the_production_sam_reader_of_a_cloud_provider_uses_the_cloud_client_and_translator(
    raw: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Any] = []
    monkeypatch.setattr(clients_module, "cloud_concept_client_factory", recording_factory(seen))
    monkeypatch.setattr(source_module, "counter_client_context", refuse_local_client)
    monkeypatch.setattr(
        production_module, "_support_preview_executor", lambda _resolved: SENTINEL_EXECUTOR
    )
    settings = load(raw)
    resolved = resolved_of(settings)

    reader = production_module._member_reader(resolved, "sam")

    assert isinstance(reader, SamCountRouteReader)
    assert seen == [resolved]
    assert reader._concept_client is SENTINEL_CLIENT
    assert reader._executor is SENTINEL_EXECUTOR
    # The digest the report is matched on is the cloud translator's, not the local VLM's.
    assert reader._translator == identity_digest(sam_translator_identity(settings))
    assert "provider_id" in sam_translator_identity(settings)


def test_the_production_sam_reader_of_the_local_provider_uses_the_bound_translator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    composed: list[Any] = []

    def local_context(resolved: Any, *, role: str) -> Any:
        composed.append((resolved, role))
        return SENTINEL_CLIENT

    def refuse_cloud(_resolved: Any) -> Any:
        raise AssertionError("a local provider must not compose a cloud client")

    monkeypatch.setattr(clients_module, "cloud_concept_client_factory", refuse_cloud)
    monkeypatch.setattr(source_module, "counter_client_context", local_context)
    monkeypatch.setattr(
        production_module, "_support_preview_executor", lambda _resolved: SENTINEL_EXECUTOR
    )
    resolved = resolved_of(load(sam_raw(provider="local")))

    reader = production_module._member_reader(resolved, "sam")

    assert composed == [(resolved, "sam_concept")] and reader._concept_client is SENTINEL_CLIENT


def test_the_production_sam_reader_refuses_a_missing_concept_provider() -> None:
    settings = load(sam_raw())
    block = settings.count_verification
    assert block is not None and block.sam is not None
    stripped = block.model_copy(
        update={"sam": block.sam.model_copy(update={"concept_provider_id": None})}
    )
    resolved = resolved_of(settings.model_copy(update={"count_verification": stripped}))

    with pytest.raises(ValueError, match="concept_provider_id is required"):
        production_module._member_reader(resolved, "sam")


@pytest.mark.parametrize("raw", [sam_raw(), sam_gemini_raw()], ids=["claude", "gemini"])
def test_the_qualification_cli_composes_the_cloud_client_only_with_a_call_ceiling(
    raw: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Any] = []

    def factory(resolved: Any, *, call_ceiling: int | None = None) -> Any:
        seen.append((resolved, call_ceiling))
        return SENTINEL_CLIENT

    monkeypatch.setattr(clients_module, "cloud_concept_client_factory", factory)
    monkeypatch.setattr(source_module, "counter_client_context", refuse_local_client)
    resolved = resolved_of(load(raw))

    with pytest.raises(ValueError, match="needs --max-concept-calls"):
        script._concept_client(resolved)
    assert seen == []
    assert script._concept_client(resolved, 7) is SENTINEL_CLIENT
    assert seen == [(resolved, 7)]


def test_the_qualification_cli_composes_the_bound_local_sam_translator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    composed: list[Any] = []

    def local_context(resolved: Any, *, role: str) -> Any:
        composed.append((resolved, role))
        return SENTINEL_CLIENT

    monkeypatch.setattr(source_module, "counter_client_context", local_context)
    resolved = resolved_of(load(sam_raw(provider="local")))

    assert script._concept_client(resolved) is SENTINEL_CLIENT
    assert composed == [(resolved, "sam_concept")]
    with pytest.raises(ValueError, match="cloud concept provider only"):
        script._concept_client(resolved, 3)


def qualifying(raw: dict[str, Any], digest: str) -> RuntimeSettings:
    document = copy.deepcopy(raw)
    document["count_verification"]["qualification"]["set_sha256"] = digest
    return load(document)


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_a_qualification_run_over_a_bound_cloud_client_reports_the_cloud_translator(
    provider: str, project_tmp: Path
) -> None:
    count_set = registered(project_tmp, [foreign_case(0)])
    raw = sam_raw() if provider == "claude" else sam_gemini_raw()
    settings = qualifying(raw, set_digest(count_set))
    # The run binds the client to the set's own qualification job (decision 564).
    verifier = DoubleVerifier(
        {"tasses": "cups"}, registered=(concept_job_sha256(set_digest(count_set)),)
    )
    bound = client(verifier, provider=provider, original=None)

    @contextmanager
    def context() -> Iterator[Any]:
        yield bound

    sam = ScriptedSam(sam_count_identity(settings), sam_truth(count_set))
    report = asyncio.run(
        run_sam_qualification(
            settings,
            ProjectPaths(project_tmp),
            count_set,
            concept_client=context,
            sam_executor=sam,
            concurrency=2,
            owner_run_id="run-1",
        )
    )

    # One cloud call per distinct (entity, language set); the verbatim English claims make none.
    assert len(verifier.calls) == 1 and verifier.calls[0]["images"] == ()
    translator = report.route["sam"]["concept"]["translator"]
    assert translator == sam_translator_identity(settings)
    assert translator["provider_id"] == provider and "verification" not in translator
    french = next(row for row in report.rows if row.claim.startswith("3 "))
    assert french.sam is not None and french.sam.phrase == "cups"
    assert french.sam.concept_source == "vlm_english_v1" and french.sam.concept_refusal is None


def test_a_qualification_run_refuses_a_set_the_profile_does_not_name(project_tmp: Path) -> None:
    count_set = registered(project_tmp, [foreign_case(0)])
    settings = qualifying(sam_raw(), "2" * 64)

    with pytest.raises(CountQualificationError, match="count set digest differs"):
        asyncio.run(
            run_sam_qualification(
                settings,
                ProjectPaths(project_tmp),
                count_set,
                concept_client=None,
                sam_executor=None,
                concurrency=1,
                owner_run_id="run-1",
            )
        )
