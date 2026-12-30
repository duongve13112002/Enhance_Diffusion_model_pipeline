"""Labelled doubles for the R3-ROUTE-A-W2 tests (no network, credential, model or GPU).

``PoolDouble`` stands in for the knowledge service's ``concept-pool-v1`` client: it answers with
real, validated ``ConceptPoolResponse`` values (so the digest rules are the real ones) from a
script, or raises the client's closed error. The Claude Messages client is ``ScriptedClaude`` and
the ledger is the real SQLite ledger under the test's project directory. Nothing here is live
evidence of what a model or the service does.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import yaml

from image_correction.claude_arm_manifest import ArmJobManifest
from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.claude_client import ClaudeStageClient
from image_correction.claude_escalation import ClaudeEscalationController
from image_correction.claude_settings import ClaudeSettings
from image_correction.concept_pool_client import ConceptPoolClientError
from image_correction.concept_pool_contracts import (
    CONCEPT_POOL_CONTRACT_V2,
    CONCEPT_POOL_CONTRACT_VERSION,
    ConceptPoolIdentity,
    ConceptPoolRequest,
    ConceptPoolResponse,
    PoolConceptWire,
    PoolConceptWireV2,
    PoolContractVersion,
    PoolSettingsWire,
    failed_pool_response,
    ok_pool_response,
)
from image_correction.config import GenerationConceptSelectionSettings
from image_correction.generation_concept_selection import ConceptSelectionStage
from image_correction.generation_references import GenerationKeyword
from image_correction.route_a_reply_capture import capturing_client_factory
from tests.unit.claude_fixtures import (
    ROOT,
    DummySecretLoader,
    FakeFactory,
    message,
    paths,
)
from tests.unit.test_claude_arm_config import arm_raw
from tests.unit.test_claude_escalation import ScriptedClaude

OVERLAY = ROOT / "configs/overlays/route-a-generation.example.yaml"
ORIGINAL_SHA = "a" * 64
MODEL = "claude-haiku-5-5"
GUARD = "concept_select_guard_pc_r1"
SHA = "b" * 64


def overlay_file_values() -> dict[str, Any]:
    """The tracked overlay's ``concept_selection`` block as the byte-frozen file writes it."""

    raw = yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))
    return dict(raw["generation_pipeline"]["retrieval"]["concept_selection"])


def overlay_values() -> dict[str, Any]:
    """The overlay's block as the loader resolves it (decision 456: ``claude-api`` is ``claude``).

    The overlay is a frozen run-439 artifact that still spells the retired id; the settings
    classes take only current ids, so tests that build them start from the resolved block.
    """

    values = overlay_file_values()
    if values["provider_id"] == "claude-api":
        values["provider_id"] = "claude"
    return values


def selection_settings(**updates: Any) -> GenerationConceptSelectionSettings:
    return GenerationConceptSelectionSettings.model_validate({**overlay_values(), **updates})


def keyword(index: int, query: str | None = None) -> GenerationKeyword:
    return GenerationKeyword(
        keyword_id=f"k{index}",
        requirement_id=f"R{index}",
        ledger_requirement_id=f"R{index}",
        source="original",
        query=query or f"lantern {index}",
        status="request",
        subject="lantern",
    )


def concept(index: int, assets: Sequence[str] | None = None) -> tuple[str, str, tuple[str, ...]]:
    return f"concept-{index}", f"Concept {index}", tuple(assets or (f"asset-{index}a",))


class PoolDouble:
    """A scripted ``KnowledgeConceptPoolClient``: pools by query text, or one closed error."""

    def __init__(
        self,
        pools: dict[str, Sequence[tuple[str, str, tuple[str, ...]]]] | None = None,
        *,
        default: Sequence[tuple[str, str, tuple[str, ...]]] = (),
        error: str | None = None,
        failed: str | None = None,
        restored: str | None = None,
        top_scores: dict[str, float] | None = None,
        contract_version: PoolContractVersion = CONCEPT_POOL_CONTRACT_VERSION,
    ) -> None:
        # ``top_scores``: the top retrieval score of a query's pool (default 0.89); each lower
        # rank is 0.01 below the one before.
        self.top_scores = top_scores or {}
        self.pools = pools or {}
        self.default = tuple(default)
        self.error = error
        self.failed = failed
        self.restored = restored
        self.requests: list[ConceptPoolRequest] = []
        self.contract_version = contract_version

    def __call__(self) -> PoolDouble:
        return self

    def make_request(self, *, job_id: str, text: str) -> ConceptPoolRequest:
        return ConceptPoolRequest(contract_version=self.contract_version, job_id=job_id, text=text)

    async def pool(self, request: ConceptPoolRequest) -> ConceptPoolResponse:
        self.requests.append(request)
        if self.error is not None:
            raise ConceptPoolClientError(self.error)
        if self.failed is not None:
            return failed_pool_response(request, self.failed, seconds=0.01)
        entries = self.pools.get(request.text, self.default)
        top = self.top_scores.get(request.text, 0.89)
        wires: list[PoolConceptWire | PoolConceptWireV2] = []
        for rank, (concept_id, name, assets) in enumerate(entries, start=1):
            fields = {
                "concept_id": concept_id,
                "name": name,
                "description": f"{name} description.",
                "rank": rank,
                "score": round(top - 0.01 * (rank - 1), 4),
            }
            if request.contract_version == CONCEPT_POOL_CONTRACT_V2:
                wires.append(
                    PoolConceptWireV2.model_validate(
                        {
                            **fields,
                            "representative_asset_ids": tuple(assets),
                            "asset_count": len(assets),
                        }
                    )
                )
            else:
                wires.append(PoolConceptWire.model_validate({**fields, "asset_ids": tuple(assets)}))
        return ok_pool_response(
            request,
            query=request.text,
            identity=ConceptPoolIdentity(
                snapshot_id="snapshot-1",
                catalogue_sha256=SHA,
                embedder_identity_sha256=SHA,
                restorer_identity_sha256=None,
                profile_sha256=SHA,
            ),
            settings=PoolSettingsWire(
                k=max(len(wires), 1),
                t=0.35,
                restoration=self.restored is not None,
                description_max_characters=300,
            ),
            restoration="restored" if self.restored is not None else "off",
            restored_text=self.restored,
            pool=tuple(wires),
            seconds=0.01,
        )


def reply(
    relations: dict[str, str], reading: str = "The query names the concept.", **extra: Any
) -> Any:
    """The Claude Messages reply of an honest ``reading_relations`` selector."""

    return message(json.dumps({"reading": reading, "relations": relations, **extra}))


def same(*wires: str, of: int) -> Any:
    """A reply that says ``same`` for the given wire ids and ``unrelated`` for the other ones."""

    return reply({f"C{i}": "same" if f"C{i}" in wires else "unrelated" for i in range(1, of + 1)})


def controller_for(
    root: Path,
    *steps: Any,
    configured: ClaudeSettings,
    capture: bool = True,
    ledger_clock: Callable[[], float] = time.time,
) -> tuple[ClaudeEscalationController, ClaudeCallLedger, FakeFactory]:
    """The controller of a route-A stage as production composes it: the real client over the
    scripted Messages double, behind the capture wrapper of ``route_a_reply_capture`` (``capture``
    false: no wrapper, to prove what the stage stores when nothing vouched for a reply)."""

    project_paths = paths(root)
    ledger = ClaudeCallLedger(project_paths, configured.ledger, clock=ledger_clock)
    factory = FakeFactory(ScriptedClaude(*steps))
    transport = ClaudeStageClient(
        project_paths,
        configured,
        ledger,
        DummySecretLoader(),  # type: ignore[arg-type]
        allow_cloud=True,
        client_factory=(
            capturing_client_factory(  # type: ignore[arg-type]
                factory, configured.model_id
            )
            if capture
            else factory
        ),
    )
    return ClaudeEscalationController(transport, ledger, allow_cloud=True), ledger, factory


def stage_for(
    root: Path,
    *steps: Any,
    pool: PoolDouble | None = None,
    registered: bool = True,
    selection: dict[str, Any] | None = None,
    arm: dict[str, Any] | None = None,
    job_cap: int = 8,
    day_cap: int = 1000,
    capture: bool = True,
) -> tuple[ConceptSelectionStage, ClaudeCallLedger, ScriptedClaude, PoolDouble]:
    raw = arm_raw(
        **{
            "authorizing_decision": "439",
            "arm_id": "haiku-test-arm-439",
            "max_window_calls": 300,
            "repair_attempts": 1,
            **(arm or {}),
        }
    )
    budget = raw["escalation"]["budget"]
    budget["max_calls_per_job"] = job_cap
    # The day caps (decision 423) are the run's pacing, not under test here.
    budget["max_calls_per_day"] = budget["max_calls_per_key_per_day"] = day_cap
    configured = ClaudeSettings.model_validate(raw)
    controller, store, factory = controller_for(
        root, *steps, configured=configured, capture=capture
    )
    manifest = ArmJobManifest(
        "439",
        "0" * 64,
        frozenset({("generate", ORIGINAL_SHA)} if registered else {("generate", "f" * 64)}),
    )
    pool = pool or PoolDouble(default=[concept(1)])
    stage = ConceptSelectionStage(
        settings=selection_settings(**(selection or {})),
        controller=controller,
        manifest=manifest,
        pool_client=pool,  # type: ignore[arg-type]
    )
    assert isinstance(factory.client, ScriptedClaude)
    return stage, store, factory.client, pool
