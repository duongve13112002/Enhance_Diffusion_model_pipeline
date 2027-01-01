"""Offline edit planning through real provider composition and labelled HTTP/SDK doubles."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import time
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction import claude_client
from image_correction.auto_reference_audit import _AUDIT_SYSTEM, _judgement_request
from image_correction.auto_reference_judge_receipt import KIND_AUDIT, JudgeReceiptError
from image_correction.auto_reference_negation_judge import (
    _SYSTEM,
    NegationJudgeError,
    response_schema,
)
from image_correction.claude_arm_manifest import ARM_MANIFEST_SCHEMA
from image_correction.claude_settings import ArmLimits, ClaudeSettings
from image_correction.concept_selection_schema import (
    JOB_NOT_REGISTERED,
    POOL_TOO_LARGE,
    evidence_class_of,
)
from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings
from image_correction.generation_concept_selection import ConceptSelectionStage
from image_correction.openai_vlm_media import transfer_receipt
from image_correction.openai_vlm_settings import CallAdmission, JobGrant, OpenAIVlmSettings
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import InlineImageAttachment
from image_correction.reference_judge_providers import (
    GeminiJudgeRefusedError,
    bound_judge_session,
    hosted_reference_judge_from_settings,
)
from image_correction.route_a_provider import route_a_provider_from_registry
from image_correction.secrets import LoadedSecret, SecretLoader
from image_correction.vlm_providers import ProviderImage
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit import claude_fixtures
from tests.unit.route_a_doubles import PoolDouble, concept, keyword, selection_settings
from tests.unit.test_auto_reference_config import _references, _with_references
from tests.unit.test_openai_visual_verifier import _sample, raw_profile
from tests.unit.test_openai_vlm import DUMMY as OPENAI_DUMMY
from tests.unit.test_openai_vlm import mock_sdk

pytestmark = pytest.mark.usefixtures("no_network")
EDIT = "edit_concept_select"
JUDGE = "reference_judge"
PROMPT = "Place a blue lantern on the table."
ORIGINAL = hashlib.sha256(PROMPT.encode()).hexdigest()
JOB = "offline-edit-planning"
DECISION = "1214"
SELECTED = {"reading": "The same concept.", "relations": {"C1": "same", "C2": "unrelated"}}
AUDITED = {
    "verdicts": [{"keyword_id": "k1", "reference_consistency": "consistent", "verdict": "matches"}]
}


def image(label: str, color: str, *, rotated: bool = False) -> InlineImageAttachment:
    output = io.BytesIO()
    exif = Image.Exif()
    if rotated:
        exif[274] = 6
    picture = Image.new("RGB", (3, 4) if rotated else (4, 3), color)
    picture.save(output, format="PNG", exif=exif)
    data = output.getvalue()
    return InlineImageAttachment(
        label, color, hashlib.sha256(data).hexdigest(), "image/png", 4, 3, data
    )


def configure(provider: str, role: str, *, cap: int = 2) -> dict[str, Any]:
    raw = _with_references(_references(max_audit_reference_images=1))
    raw["policy"]["allow_cloud"] = True
    refs = raw["correction"]["references"]
    lane = raw_profile(edit=False, generate=False, chat=False)
    if provider == "openai":
        block = lane["openai_vlm"]
        block["max_retries"] = 0
        block["window"].update(
            authorizing_decision=DECISION, role_limits={role: cap}, max_calls_per_job=cap
        )
        raw["openai_vlm"] = block
        model = block["model"]
    else:
        block = claude_fixtures.profile()
        for row in block["roles"].values():
            row["enabled"] = False
        block["escalation"].update(enabled=True)
        block["escalation"]["roles"][role] = {"enabled": True}
        block["escalation"]["budget"]["max_calls_per_job"] = cap
        block["escalation"]["primary_vlm_arm"] = {
            "authorizing_decision": DECISION,
            "arm_id": "offline-claude-edit-planning",
            "max_window_calls": 20,
            "repair_attempts": 0,
            "job_manifest_path": "configs/slice-b-claude-jobs.json",
            "job_manifest_sha256": "0" * 64,
            "granted_roles": [role],
        }
        block["role_inference"][role] = block["role_inference"]["concept_select_primary"]
        raw["claude"] = block
        model = block["model_id"]
    raw["vlm_backends"]["edit_planning_double"] = {
        "provider": provider,
        "model_id": model,
        "connection": None,
        "capabilities": {
            "image_input": role == JUDGE,
            "max_images": 2 if role == JUDGE else 0,
            "structured_output": "json_schema",
        },
    }
    raw["vlm_role_backends"][role] = "edit_planning_double"
    if role == EDIT:
        refs["knowledge"]["base_url"] = "https://knowledge.example.test:443"
        refs["knowledge"]["allow_remote_endpoint"] = True
        refs["max_keywords"] = cap
        refs["catalogue"] = {
            "reserve_per_keyword": 0,
            "selection": selection_settings(
                label=evidence_class_of(provider),
                provider_id=provider,
                model_id=model,
                arm_role=role,
                window_key=DECISION,
                max_calls_per_job=cap,
                max_pool_candidates=2,
            ).model_dump(mode="python"),
        }
        raw["correction"]["service"]["planning_timeout_seconds"] = 3000.0
        raw["scaling"]["drain_deadline_seconds"] = 4200
    else:
        refs["judge_provider_id"] = provider
        refs["judge_max_calls_per_job"] = cap
    return raw


def deploy(
    root: Path,
    provider: str,
    role: str,
    raw: dict[str, Any],
    pictures: tuple[InlineImageAttachment, ...] = (),
    *,
    grant_mode: str = "edit",
    grant_digest: str = ORIGINAL,
) -> ResolvedRuntimeSettings:
    key = {"mode": grant_mode, "original_sha256": grant_digest}
    if provider == "openai":
        block = OpenAIVlmSettings.model_validate(raw["openai_vlm"])
        path = root / block.window.job_manifest_path
        window = raw["openai_vlm"]["window"]
        transfers = []
        if pictures:
            receipts = []
            index = 0
            for item in pictures:
                if item.label == "SOURCE":
                    index = 0
                receipts.append(
                    transfer_receipt(index, ProviderImage(item.label, item.media_type, item.data))
                )
                index += 1
            transfers = [
                {
                    "role": role,
                    "receipts": receipts,
                }
            ]
        document = {
            "schema": "openai-vlm-jobs-v2",
            "authorizing_decision": DECISION,
            "limits": {
                "variants": [block.grant_sha256],
                "grants": [{**key, "parent": None, "roles": [role], "transfers": transfers}],
            },
            "jobs": [key],
        }
        paths = ProjectPaths(root)
    else:
        block = ClaudeSettings.model_validate(raw["claude"])
        window = raw["claude"]["escalation"]["primary_vlm_arm"]
        path = root / window["job_manifest_path"]
        document = {
            "schema": ARM_MANIFEST_SCHEMA,
            "authorizing_decision": DECISION,
            "limits": ArmLimits.of(block).as_record(),
            "jobs": [key],
        }
        paths = claude_fixtures.paths(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(document).encode()
    path.write_bytes(data)
    window["job_manifest_sha256"] = hashlib.sha256(data).hexdigest()
    return ResolvedRuntimeSettings(RuntimeSettings.model_validate(raw), paths, {}, {}, {})


def transport(
    monkeypatch: pytest.MonkeyPatch, provider: str, *replies: Any
) -> tuple[list[dict[str, Any]], list[str]]:
    reads: list[str] = []

    def secret(_loader: SecretLoader, path: str) -> LoadedSecret:
        reads.append(path)
        return LoadedSecret(OPENAI_DUMMY if provider == "openai" else claude_fixtures.DUMMY_KEY)

    monkeypatch.setattr(SecretLoader, "load", secret)
    if provider == "openai":
        calls = mock_sdk(monkeypatch, [_sample(False, json.dumps(item)) for item in replies])
    else:
        fake = claude_fixtures.FakeClient()
        results = iter(replies)

        async def create(**kwargs: Any) -> Any:
            fake.calls.append(kwargs)
            return claude_fixtures.message(json.dumps(next(results)))

        monkeypatch.setattr(fake, "create", create)
        monkeypatch.setattr(
            claude_client, "official_claude_client", claude_fixtures.FakeFactory(fake)
        )
        calls = fake.calls
    return calls, reads


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["openai", "claude"])
@pytest.mark.parametrize(
    "case", ["pick", "pool-cap", "wider-pool", "bad-pick", "missing-grant", "expired"]
)
async def test_edit_selector_lane(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: str, case: str
) -> None:
    raw = configure(provider, EDIT)
    if case == "wider-pool":
        raw["correction"]["references"]["catalogue"]["selection"]["max_pool_candidates"] = 3
    profile = deploy(
        tmp_path,
        provider,
        EDIT,
        raw,
        grant_digest="1" * 64 if provider == "openai" and case == "missing-grant" else ORIGINAL,
        grant_mode="generate" if provider == "claude" and case == "missing-grant" else "edit",
    )
    selection = profile.settings.correction.references.catalogue.selection
    reply = SELECTED
    if case == "bad-pick":
        reply = {**SELECTED, "relations": {"C3": "same"}}
    if case == "wider-pool":
        reply = {**SELECTED, "relations": {"C1": "same", "C2": "unrelated", "C3": "unrelated"}}
    calls, _ = transport(monkeypatch, provider, reply)
    adapter = route_a_provider_from_registry(profile, selection, edit_catalogue=True)
    size = 3 if case in {"pool-cap", "wider-pool"} else 2
    stage = ConceptSelectionStage(
        settings=selection,
        pool_client=PoolDouble(default=[concept(i) for i in range(1, size + 1)]),
        provider=adapter,
        edit_catalogue=True,
    )
    record = stage.new_record()
    result = await stage.select(
        job_id=JOB,
        allow_cloud=True,
        original_prompt_sha256=ORIGINAL,
        keywords=(keyword(1),),
        record=record,
        deadline_monotonic=time.monotonic() - 1 if case == "expired" else None,
    )
    assert len(calls) == (1 if case in {"pick", "wider-pool", "bad-pick"} else 0)
    if case in {"pick", "wider-pool"}:
        assert result.picks["R1"].concept_id == "concept-1"
        assert record.arm_role == EDIT
        assert "base64" not in json.dumps(calls)
    else:
        assert not result.picks
    if case == "pool-cap":
        assert record.keywords[0].outcome == POOL_TOO_LARGE
    if case == "missing-grant":
        assert record.refusal == JOB_NOT_REGISTERED


@pytest.mark.parametrize("provider", ["openai", "claude"])
@pytest.mark.parametrize(
    "case", ["audit", "swapped", "changed-pixels", "renamed-owner", "negation", "bad-binding"]
)
def test_reference_judge_lane(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: str, case: str
) -> None:
    source = image("SOURCE", "red", rotated=True)
    sample = image("REFERENCE k1", "blue")
    pictures = (source, sample)
    profile = deploy(tmp_path, provider, JUDGE, configure(provider, JUDGE), pictures)
    negation = {
        "request_sha256": "0" * 64 if case == "bad-binding" else ORIGINAL,
        "verdicts": [{"keyword_id": "N1", "verdict": "affirmed", "reason": "Requested."}],
    }
    calls, reads = transport(
        monkeypatch, provider, negation if case in {"negation", "bad-binding"} else AUDITED
    )
    judge = hosted_reference_judge_from_settings(profile)
    session = judge.new_session(
        request_id=JOB,
        ledger_sha256="a" * 64,
        original_prompt_sha256=ORIGINAL,
        allow_cloud=True,
        source_sha256=source.sha256,
        deadline=time.monotonic() + 30,
    )
    with bound_judge_session(session):
        if case in {"negation", "bad-binding"}:
            negation_args: dict[str, Any] = {
                "system_text": _SYSTEM,
                "user_text": json.dumps(
                    {
                        "task": "correction_negation_judgement",
                        "request_text": PROMPT,
                        "request_sha256": ORIGINAL,
                        "requirements": [],
                        "keywords": [{"keyword_id": "N1"}],
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                    sort_keys=True,
                ),
                "owner_run_id": f"{JOB}.auto-reference-negation",
                "response_schema": response_schema(["N1"], ORIGINAL),
                "timeout_seconds": 5.0,
            }
            if case == "bad-binding":
                with pytest.raises(NegationJudgeError):
                    judge.negation_judge()(**negation_args)
            else:
                assert json.loads(judge.negation_judge()(**negation_args).content) == negation
        else:
            text, schema = _judgement_request(
                KIND_AUDIT,
                "SOURCE",
                [("k1", "Blue lantern", ())],
                ("matches", "mismatch", "absent"),
            )
            if case == "changed-pixels":
                object.__setattr__(sample, "content", source.data)
            audit_args: dict[str, Any] = {
                "system_text": _AUDIT_SYSTEM,
                "user_text": text,
                "owner_run_id": (
                    f"{JOB}.different.auto-reference-audit"
                    if case == "renamed-owner"
                    else f"{JOB}.auto-reference-audit"
                ),
                "images": pictures if case != "swapped" else tuple(reversed(pictures)),
                "response_schema": schema,
            }
            if case == "audit":
                content, digest = judge.audit_judge()(**audit_args)
                assert json.loads(content) == AUDITED
                assert digest == hashlib.sha256(content.encode()).hexdigest()
            else:
                with pytest.raises(GeminiJudgeRefusedError):
                    judge.audit_judge()(**audit_args)
    receipt = judge.finish(session)
    if case in {"swapped", "changed-pixels", "renamed-owner"}:
        assert calls == reads == [] and not receipt.calls
    else:
        assert len(calls) == len(receipt.calls) == 1
        call = receipt.calls[0]
        assert call.wire_sha256 and call.request_sha256 != call.wire_sha256
        assert call.identity_verified is (case != "bad-binding")
        if case == "audit":
            parts = calls[0]["input" if provider == "openai" else "messages"][0]["content"]
            if provider == "openai":
                first = next(item for item in parts if item["type"] == "input_image")
                sent = base64.b64decode(first["image_url"].partition(",")[2])
            else:
                first = next(item for item in parts if item["type"] == "image")
                sent = base64.b64decode(first["source"]["data"])
            with Image.open(io.BytesIO(sent)) as upright:
                assert upright.size == (4, 3)
                assert upright.getexif().get(274, 1) == 1
            assert call.media is not None and call.media[0].original_sha256 == source.sha256
            assert call.media[0].transfer_sha256 == hashlib.sha256(sent).hexdigest()
            assert call.media[0].transfer_sha256 != source.sha256
        session.records[0] = call.model_copy(update={"wire_sha256": "9" * 64})
        with pytest.raises(JudgeReceiptError, match="differs"):
            judge.finish(session)


def test_openai_generation_grant_refuses_the_edit_role() -> None:
    with pytest.raises(ValidationError, match="role scope"):
        JobGrant.model_validate(
            {
                "mode": "generate",
                "original_sha256": ORIGINAL,
                "roles": [EDIT],
                "parent": None,
                "transfers": [],
            }
        )


@given(st.lists(st.integers(min_value=0, max_value=5), max_size=7))
def test_openai_judge_grant_allows_only_complete_ordered_groups(offered: list[int]) -> None:
    receipts = tuple(f"{value:064x}" for value in range(6))
    groups = ((0, 1, 2), (0, 3, 4))
    grant = JobGrant.model_validate(
        {
            "mode": "edit",
            "original_sha256": ORIGINAL,
            "roles": [JUDGE],
            "parent": None,
            "transfers": [
                {"role": JUDGE, "receipts": [receipts[i] for group in groups for i in group]}
            ],
        }
    )
    admission = CallAdmission(
        mode="edit",
        role="reference_judge",
        original_sha256=ORIGINAL,
        source_receipts=tuple(receipts[i] for i in offered),
    )
    assert grant.permits(admission) is (tuple(offered) in ((), *groups))


@pytest.mark.parametrize("provider", ["openai", "claude"])
@pytest.mark.parametrize(
    "field", ["provider_id", "model_id", "arm_role", "window_key", "max_pool_candidates"]
)
def test_edit_selector_requires_each_active_setting(provider: str, field: str) -> None:
    raw = configure(provider, EDIT)
    del raw["correction"]["references"]["catalogue"]["selection"][field]
    with pytest.raises(ValidationError, match=field):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("provider", ["openai", "claude"])
@pytest.mark.parametrize(
    "field", ["judge_provider_id", "judge_max_calls_per_job", "max_audit_reference_images"]
)
def test_edit_judge_requires_each_active_setting(provider: str, field: str) -> None:
    raw = configure(provider, JUDGE)
    del raw["correction"]["references"][field]
    with pytest.raises(ValidationError, match=f"{field}|declare every setting"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("provider", ["openai", "claude"])
@pytest.mark.parametrize("role", [EDIT, JUDGE])
@pytest.mark.parametrize("case", ["omitted", "invalid", "unbound"])
def test_selected_edit_roles_require_explicit_grants(provider: str, role: str, case: str) -> None:
    raw = configure(provider, role)
    if case == "unbound":
        raw["vlm_role_backends"][role] = "local_vlm"
    else:
        roles = (
            raw["openai_vlm"]["window"]["role_limits"]
            if provider == "openai"
            else raw["claude"]["escalation"]["roles"]
        )
        if case == "omitted":
            del roles[role]
        else:
            roles[role] = False
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("role", [EDIT, JUDGE])
@pytest.mark.parametrize("field", ["role_inference", "granted_roles"])
def test_claude_edit_arm_requires_inference_and_its_reviewed_role(role: str, field: str) -> None:
    raw = configure("claude", role)
    claude = raw["claude"]
    if field == "role_inference":
        del claude[field][role]
    else:
        del claude["escalation"]["primary_vlm_arm"][field]
    message = "explicit inference" if field == "role_inference" else "declare every setting"
    with pytest.raises(ValidationError, match=message):
        RuntimeSettings.model_validate(raw)
