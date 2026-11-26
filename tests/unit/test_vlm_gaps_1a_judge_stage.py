"""Decision 555 (1A) part C: the automatic reference stage with a Gemini planning judge.

The knowledge service and the Gemini SDK are labelled doubles; the stage, the audit runner, the
call ledger and the evidence are the real ones. No network, no key.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from image_correction.auto_reference_judge_receipt import (
    KIND_AUDIT,
    verify_judge_receipt,
)
from image_correction.auto_reference_stage import AutoReferenceStage
from image_correction.contracts import CorrectionPolicy
from image_correction.gemini_vlm_ledger import GeminiVlmCallLedger
from image_correction.gemini_vlm_manifest import parse_gemini_job_manifest
from image_correction.gemini_vlm_provider import GeminiVlmProvider
from image_correction.gemini_vlm_settings import GEMINI_REFERENCE_JUDGE_STAGE
from image_correction.paths import ProjectPaths
from image_correction.reference_judge_providers import (
    GEMINI_REFERENCE_JUDGE_CALL_PREFIX,
    GeminiReferenceJudge,
)
from image_correction.references import RightsDecision
from image_correction.secrets import SecretLoader
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit import gemini_vlm_fixtures as fx
from tests.unit.auto_reference_doubles import NOW, Ref, build_bundle
from tests.unit.test_auto_reference_client import Service
from tests.unit.test_auto_reference_client import _client as knowledge_client
from tests.unit.test_auto_reference_stage import (
    PLANNER,
    Harness,
    _context,
    _ledger,
    _references,
    _request,
    _run,
    _source,
)
from tests.unit.test_gemini_vlm_provider import (
    DUMMY_KEY,
    IMAGES,
    FakeClient,
    response,
    write_key,
)
from tests.unit.test_vlm_gaps_1a_ledger_modes import ModeRig

pytestmark = pytest.mark.usefixtures("no_network")

PROMPT = "entity:hat, entity:cat"
PROMPT_SHA256 = hashlib.sha256(PROMPT.encode("utf-8")).hexdigest()
MISMATCH = json.dumps(
    {
        # The matched keyword brings two candidate references; each is judged under its own id.
        "verdicts": [
            {"keyword_id": item, "reference_consistency": "consistent", "verdict": "mismatch"}
            for item in ("K1", "K1_reference_2")
        ]
    }
)


def rig_for_prompt(root: Path, *, mode: str = "edit") -> ModeRig:
    raw = fx.with_changes(
        {
            "stages": [GEMINI_REFERENCE_JUDGE_STAGE],
            "stage_limits": {GEMINI_REFERENCE_JUDGE_STAGE: 20},
            "send_images": True,
            # The stage fixtures are tiny (4 and 8 px edges) and an audit call carries the source
            # plus two candidate references.
            "images": {
                **IMAGES,
                "max_images_per_call": 3,
                "image_transfer": {**IMAGES["image_transfer"], "min_edge_px": 4},
            },
            "max_calls_per_job": 8,
        }
    )
    settings, data = fx.bound(raw, [(mode, PROMPT_SHA256)])
    manifest = parse_gemini_job_manifest(data, settings)
    root.mkdir(parents=True, exist_ok=True)
    write_key(root, DUMMY_KEY + "\n")
    paths = ProjectPaths(root)
    ledger = GeminiVlmCallLedger(paths, settings, manifest, clock=fx.Clock())
    return ModeRig(root, settings, manifest, ledger, paths)


def cloud_judge(
    rig: ModeRig, reply: str = MISMATCH
) -> tuple[GeminiReferenceJudge, list[FakeClient]]:
    clients: list[FakeClient] = []

    def factory(**_kwargs: Any) -> FakeClient:
        client = FakeClient(response(reply))
        clients.append(client)
        return client

    provider = GeminiVlmProvider(
        settings=rig.settings,
        manifest=rig.manifest,
        ledger=rig.ledger,
        secret_loader=SecretLoader(rig.paths),
        stage=GEMINI_REFERENCE_JUDGE_STAGE,
        call_prefix=GEMINI_REFERENCE_JUDGE_CALL_PREFIX,
        model_id=rig.settings.model,
        client_factory=factory,
    )
    return GeminiReferenceJudge(provider, mode="edit", role_cap=None), clients


class CloudHarness:
    """The stage over a knowledge double that freezes a ``cloud`` bundle."""

    def __init__(self, root: Path, rig: ModeRig, *, reply: str = MISMATCH) -> None:
        self.original, self.ledger = _ledger()
        hat, cat = (item.id for item in self.ledger.requirements[:2])
        self.built = build_bundle(
            [
                (
                    hat,
                    "hat",
                    [
                        Ref("hat-1", raw=0.9, cloud=RightsDecision.GRANTED),
                        Ref("hat-2", raw=0.8, cloud=RightsDecision.GRANTED),
                    ],
                ),
                (cat, "cat", [Ref("cat-1", raw=0.2, cloud=RightsDecision.GRANTED)]),
            ],
            job_id="auto-job",
            ledger_sha256=self.ledger.sha256,
            destination="cloud",
            request_k=2,  # the stage states k = 2 (decision 740)
        )
        self.service = Service(self.built)
        self.rig = rig
        self.judge, self.clients = cloud_judge(rig, reply)
        self.root = root
        self.stage = AutoReferenceStage(
            settings=_references(judge_provider_id="gemini"),
            planner_settings=PLANNER,
            client_factory=lambda: knowledge_client(self.service),
            cloud_judge=self.judge,
            project_root=root,
            max_source_bytes=1_000_000,
            clock=lambda: NOW,
        )
        self.local = Harness(root, self.ledger)

    def run(self, *, allow_cloud: bool = True) -> Any:
        request = _request(policy=CorrectionPolicy(max_extra_vlm_calls=1, allow_cloud=allow_cloud))
        return self.stage.run(
            request=request,
            original=self.original,
            source=_source(self.root),
            explicit_references=False,
            ledger=self.ledger,
            plan=self.local.plan(),
            context=_context(),
        )


def test_a_gemini_judged_stage_freezes_a_cloud_bundle_and_carries_the_receipt(
    project_tmp: Path,
) -> None:
    rig = rig_for_prompt(project_tmp)
    harness = CloudHarness(project_tmp, rig)
    result = harness.run()
    evidence = result.evidence

    assert evidence.destination == "cloud" and evidence.judge_receipt is not None
    assert [item.audit_verdict for item in evidence.keywords] == ["mismatch", "not_audited"]
    assert json.loads(harness.service.requests[0].content)["destination"] == "cloud"
    assert rig.rows() == [("auto-job", "edit", GEMINI_REFERENCE_JUDGE_STAGE)]
    receipt = evidence.judge_receipt
    assert receipt.answered(KIND_AUDIT) == 1 and receipt.model_id == rig.settings.model
    verify_judge_receipt(
        receipt,
        expected=harness.judge.identity,
        request_id="auto-job",
        ledger_sha256=harness.ledger.sha256,
        original_prompt_sha256=PROMPT_SHA256,
        reply_digests={KIND_AUDIT: evidence.audit_response_sha256s},
    )
    # Every image reached the SDK double; the reference bytes are not kept anywhere in the evidence.
    assert len(harness.clients) == 1 and len(harness.clients[0].models.calls) == 1
    assert "judge_receipt" in evidence.model_dump(mode="json")


def test_a_local_stage_keeps_its_evidence_free_of_cloud_fields(tmp_path: Path) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    evidence = _run(harness, ledger, original, _source(tmp_path)).evidence
    dumped = evidence.model_dump(mode="json")
    assert evidence.destination == "local" and evidence.judge_receipt is None
    assert "judge_receipt" not in dumped and dumped["destination"] == "local"


def test_a_refused_cloud_policy_sends_nothing_and_leaves_no_ledger_row(project_tmp: Path) -> None:
    rig = rig_for_prompt(project_tmp)
    harness = CloudHarness(project_tmp, rig)
    result = harness.run(allow_cloud=False)

    assert rig.rows() == [] and all(not c.models.calls for c in harness.clients)
    # The refusal is the policy's (the same stage answers under allow_cloud), so the keyword
    # stays unaudited-unsupported and the receipt records no call at all.
    assert [item.audit_verdict for item in result.evidence.keywords] == [
        "unsupported",
        "not_audited",
    ]
    receipt = result.evidence.judge_receipt
    assert result.evidence.destination == "cloud" and receipt is not None
    assert receipt.calls == ()


def test_the_stage_takes_the_judge_the_profile_names(project_tmp: Path) -> None:
    rig = rig_for_prompt(project_tmp)
    judge, _ = cloud_judge(rig)
    common: dict[str, Any] = {
        "planner_settings": PLANNER,
        "client_factory": lambda: None,
        "project_root": project_tmp,
        "max_source_bytes": 1_000_000,
    }
    with pytest.raises(ValueError, match="cloud judge"):
        AutoReferenceStage(settings=_references(), cloud_judge=judge, **common)
    with pytest.raises(ValueError, match="cloud judge"):
        AutoReferenceStage(
            settings=_references(judge_provider_id="gemini"), judge=lambda **_: ("", ""), **common
        )
    with pytest.raises(ValueError, match="either the local judges or one cloud judge"):
        AutoReferenceStage(
            settings=_references(judge_provider_id="gemini"),
            judge=lambda **_: ("", ""),
            cloud_judge=judge,
            **common,
        )
    with pytest.raises(ValueError, match="either the local judges or one cloud judge"):
        AutoReferenceStage(settings=_references(), **common)
