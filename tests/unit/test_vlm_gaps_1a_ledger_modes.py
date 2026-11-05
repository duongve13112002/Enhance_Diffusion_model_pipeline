"""T-VLM-GAPS-1A (decision 555) pre-mortem layer L: stage mode sets in the shared Gemini window.

Labelled doubles only: a fake SDK client, a real ledger file below the project-local temp root and
an owned dummy key file (no network, no real key, no paid call). The new stages (``count``,
``prompt_enhancement``, ``reference_judge``) share one provider, ledger and manifest with the
older ones, so these tests pin what must never cross between them: the job mode (a stage admits a
SET of modes and the caller states which), the per-task binding, the per-stage reservation count
and the call-id prefixes.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from image_correction import gemini_vlm_provider as provider_module
from image_correction.gemini_count_route import (
    GEMINI_COUNT_CALL_PREFIX,
    GEMINI_COUNT_SOURCE_CALL_PREFIX,
)
from image_correction.gemini_vlm_ledger import (
    GeminiVlmBudgetExhaustedError,
    GeminiVlmCallLedger,
    GeminiVlmLedgerError,
)
from image_correction.gemini_vlm_manifest import GeminiJobManifest, parse_gemini_job_manifest
from image_correction.gemini_vlm_provider import JOB_NOT_ADMITTED, GeminiVlmProvider
from image_correction.gemini_vlm_settings import (
    GEMINI_COUNT_STAGE,
    GEMINI_ENHANCEMENT_STAGE,
    GEMINI_REFERENCE_JUDGE_STAGE,
    GEMINI_VLM_STAGE_MODE_SETS,
    GEMINI_VLM_STAGE_MODES,
    GEMINI_VLM_STAGES,
    GeminiVlmError,
    GeminiVlmSettings,
)
from image_correction.paths import ProjectPaths
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.secrets import SecretLoader
from image_correction.vlm_providers import ProviderRequest, ProviderSetupError
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit import gemini_vlm_fixtures as fx
from tests.unit.test_gemini_vlm_provider import (
    DUMMY_KEY,
    SCHEMA,
    FakeClient,
    response,
    write_key,
)

pytestmark = pytest.mark.usefixtures("no_network")

# Every stage except the edit planner, which needs its own settings block.
PLAIN_STAGES = tuple(stage for stage in GEMINI_VLM_STAGES if stage != "edit_planner")
MODES = ("generate", "edit")
# Spellings of an edit/generate mode that must never be taken for the real one.
SPOOFED_MODES: tuple[object, ...] = (
    "Edit",
    "EDIT",
    "edit ",
    " edit",
    "edit​",
    "ｅｄｉｔ",  # noqa: RUF001
    "generate\n",
    "",
    None,
    b"edit",
    1,
    ("edit",),
)


@dataclass
class ModeRig:
    root: Path
    settings: GeminiVlmSettings
    manifest: GeminiJobManifest
    ledger: GeminiVlmCallLedger
    paths: ProjectPaths
    clients: list[FakeClient] = field(default_factory=list)

    def provider(self, stage: str) -> GeminiVlmProvider:
        def factory(**_kwargs: Any) -> FakeClient:
            client = FakeClient(response())
            self.clients.append(client)
            return client

        return GeminiVlmProvider(
            settings=self.settings,
            manifest=self.manifest,
            ledger=self.ledger,
            secret_loader=SecretLoader(self.paths),
            stage=stage,
            call_prefix=f"gv-{stage.replace('_', '-')}",
            model_id=self.settings.model,
            client_factory=factory,
        )

    def rows(self) -> list[tuple[str, str, str]]:
        """(job_id, job_mode, stage) of every ledger row, oldest first."""

        with closing(sqlite3.connect(self.root / fx.LEDGER_PATH)) as connection:
            return list(
                connection.execute(
                    "SELECT job_id, job_mode, stage FROM gemini_vlm_reservations ORDER BY rowid"
                ).fetchall()
            )


def mode_rig(root: Path, stages: tuple[str, ...] = PLAIN_STAGES) -> ModeRig:
    """One window granting ``stages`` with a generate job (index 0) and an edit job (index 1)."""

    raw = fx.with_changes({"stages": list(stages), "stage_limits": dict.fromkeys(stages, 20)})
    jobs = [("generate", fx.job_digest(0)), ("edit", fx.job_digest(1))]
    settings, data = fx.bound(raw, jobs)
    manifest = parse_gemini_job_manifest(data, settings)
    root.mkdir(parents=True, exist_ok=True)
    write_key(root, DUMMY_KEY + "\n")
    paths = ProjectPaths(root)
    ledger = GeminiVlmCallLedger(paths, settings, manifest, clock=fx.Clock())
    return ModeRig(root, settings, manifest, ledger, paths)


@pytest.fixture
def two_mode_judge(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the judge stage admit generate AND edit, as the provider machinery supports.

    No production stage admits two modes since the reference judge became edit-only (fix round 1,
    A-F3), but the set-of-modes machinery (explicit mode, per-task binding, no crossover) is still
    shipped code, so these tests drive it through a patched table, labelled as such.
    """

    both = frozenset({"generate", "edit"})
    sets = {**GEMINI_VLM_STAGE_MODE_SETS, GEMINI_REFERENCE_JUDGE_STAGE: both}
    single = {stage: next(iter(modes)) for stage, modes in sets.items() if len(modes) == 1}
    monkeypatch.setattr(provider_module, "GEMINI_VLM_STAGE_MODE_SETS", sets)
    monkeypatch.setattr(provider_module, "GEMINI_VLM_STAGE_MODES", single)


def request(index: int) -> ProviderRequest:
    return ProviderRequest(
        call_id=f"gv-call:{index}",
        prompt_revision="rev-1",
        system_text="system",
        user_text="pick one",
        schema=SCHEMA,
    )


async def admit_and_call(
    provider: GeminiVlmProvider, *, job: int, mode: str | None, job_id: str, index: int
) -> Any:
    """Admission and the call in ONE task, as every stage does."""

    refusal = provider.admission_refusal(
        allow_cloud=True, original_prompt_sha256=fx.job_digest(job), mode=mode
    )
    assert refusal is None, refusal
    return await provider.complete(
        request(index),
        lambda payload: payload,
        job_id=job_id,
        deadline=asyncio.get_running_loop().time() + 20,
        role_cap=None,
        seen=ReplyCapture(),
    )


def test_the_mode_table_covers_every_stage_and_single_mode_stages_keep_their_mode() -> None:
    assert set(GEMINI_VLM_STAGE_MODE_SETS) == set(GEMINI_VLM_STAGES)
    for stage, modes in GEMINI_VLM_STAGE_MODE_SETS.items():
        assert modes and modes <= set(MODES)
        # A stage with one mode has it in the legacy map; a stage with two has none there.
        assert (stage in GEMINI_VLM_STAGE_MODES) == (len(modes) == 1)
    assert GEMINI_VLM_STAGE_MODE_SETS[GEMINI_COUNT_STAGE] == {"edit"}
    assert GEMINI_VLM_STAGE_MODE_SETS[GEMINI_ENHANCEMENT_STAGE] == {"generate"}
    # A-F3: the planning judges run only in an edit job; generation freezes local bundles.
    assert GEMINI_VLM_STAGE_MODE_SETS[GEMINI_REFERENCE_JUDGE_STAGE] == {"edit"}
    assert GEMINI_VLM_STAGE_MODES[GEMINI_REFERENCE_JUDGE_STAGE] == "edit"


def test_two_mode_stage_provider_constructs_and_requires_explicit_mode(
    project_tmp: Path, two_mode_judge: None
) -> None:
    rig = mode_rig(project_tmp)
    judge = rig.provider(GEMINI_REFERENCE_JUDGE_STAGE)

    assert judge.job_modes == {"generate", "edit"}
    with pytest.raises(ProviderSetupError):
        _ = judge.job_mode
    # A caller that states no mode is refused, never guessed.
    assert (
        judge.admission_refusal(allow_cloud=True, original_prompt_sha256=fx.job_digest(0))
        == "job_not_registered"
    )
    assert rig.provider(GEMINI_COUNT_STAGE).job_mode == "edit"
    assert rig.provider(GEMINI_ENHANCEMENT_STAGE).job_mode == "generate"


def test_binding_carries_mode_and_digest_per_task(project_tmp: Path, two_mode_judge: None) -> None:
    rig = mode_rig(project_tmp)
    judge = rig.provider(GEMINI_REFERENCE_JUDGE_STAGE)

    asyncio.run(admit_and_call(judge, job=0, mode="generate", job_id="job-g", index=0))
    asyncio.run(admit_and_call(judge, job=1, mode="edit", job_id="job-e", index=1))

    # The ledger row carries the BOUND mode, not an instance field.
    assert rig.rows() == [
        ("job-g", "generate", GEMINI_REFERENCE_JUDGE_STAGE),
        ("job-e", "edit", GEMINI_REFERENCE_JUDGE_STAGE),
    ]


def test_concurrent_generate_and_edit_jobs_never_share_a_mode(
    project_tmp: Path, two_mode_judge: None
) -> None:
    rig = mode_rig(project_tmp)
    judge = rig.provider(GEMINI_REFERENCE_JUDGE_STAGE)

    async def both() -> None:
        await asyncio.gather(
            admit_and_call(judge, job=0, mode="generate", job_id="job-g", index=0),
            admit_and_call(judge, job=1, mode="edit", job_id="job-e", index=1),
        )

    asyncio.run(both())

    assert sorted(rig.rows()) == [
        ("job-e", "edit", GEMINI_REFERENCE_JUDGE_STAGE),
        ("job-g", "generate", GEMINI_REFERENCE_JUDGE_STAGE),
    ]


def test_a_prompt_registered_for_one_mode_is_not_admitted_in_the_other(
    project_tmp: Path, two_mode_judge: None
) -> None:
    rig = mode_rig(project_tmp)
    judge = rig.provider(GEMINI_REFERENCE_JUDGE_STAGE)

    # Job 0 is registered in generate mode only, job 1 in edit mode only.
    assert (
        judge.admission_refusal(
            allow_cloud=True, original_prompt_sha256=fx.job_digest(0), mode="edit"
        )
        == "job_not_registered"
    )
    assert (
        judge.admission_refusal(
            allow_cloud=True, original_prompt_sha256=fx.job_digest(1), mode="generate"
        )
        == "job_not_registered"
    )
    assert rig.rows() == []


@pytest.mark.parametrize("stage", PLAIN_STAGES)
def test_stage_mode_matrix_refuses_every_pair_outside_the_set(
    project_tmp: Path, stage: str
) -> None:
    rig = mode_rig(project_tmp)
    provider = rig.provider(stage)
    allowed = GEMINI_VLM_STAGE_MODE_SETS[stage]

    for mode in (*MODES, *SPOOFED_MODES):
        digest = fx.job_digest(0 if mode == "generate" or allowed == {"generate"} else 1)
        refusal = provider.admission_refusal(
            allow_cloud=True,
            original_prompt_sha256=digest,
            mode=mode,  # type: ignore[arg-type]
        )
        # ``None`` states no mode: only a stage with exactly one mode takes its own, never a guess
        # for a stage with two.
        admitted = (isinstance(mode, str) and mode in allowed) or (
            mode is None and len(allowed) == 1
        )
        if admitted:
            assert refusal is None, (stage, mode)
        else:
            assert refusal == "job_not_registered", (stage, mode)
        assert provider.job_registered(digest, mode) == admitted  # type: ignore[arg-type]
    assert rig.rows() == []


# H6: a stage admits a (mode, job) pair exactly when the mode is in its set and the job is
# registered for that mode; every other text, spoofed or not, is refused with no ledger row.
@settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    stage=st.sampled_from(PLAIN_STAGES),
    mode=st.one_of(st.sampled_from([*MODES, *SPOOFED_MODES[:8]]), st.text(max_size=12)),
)
def test_property_a_stage_admits_a_mode_exactly_when_it_is_in_its_set(
    project_tmp: Path, stage: str, mode: str
) -> None:
    rig = mode_rig(project_tmp)
    allowed = GEMINI_VLM_STAGE_MODE_SETS[stage]
    # Job 0 is registered for generate, job 1 for edit: the digest of the mode under test.
    digest = fx.job_digest(0 if mode == "generate" else 1)
    refusal = rig.provider(stage).admission_refusal(
        allow_cloud=True, original_prompt_sha256=digest, mode=mode
    )

    assert (refusal is None) == (mode in allowed)
    assert rig.rows() == []


def test_complete_without_admission_in_same_task_is_refused(
    project_tmp: Path, two_mode_judge: None
) -> None:
    rig = mode_rig(project_tmp)
    judge = rig.provider(GEMINI_REFERENCE_JUDGE_STAGE)
    # Admission in one task; the call in a fresh task of a fresh run has no binding.
    asyncio.run(_admit_only(judge))

    async def call_only() -> None:
        await judge.complete(
            request(0),
            lambda payload: payload,
            job_id="job-g",
            deadline=asyncio.get_running_loop().time() + 10,
            role_cap=None,
            seen=ReplyCapture(),
        )

    with pytest.raises(ProviderSetupError, match=JOB_NOT_ADMITTED):
        asyncio.run(call_only())
    assert rig.rows() == [] and rig.clients == []


async def _admit_only(provider: GeminiVlmProvider) -> None:
    assert (
        provider.admission_refusal(
            allow_cloud=True, original_prompt_sha256=fx.job_digest(0), mode="generate"
        )
        is None
    )


def test_reservations_counts_one_stage(project_tmp: Path) -> None:
    rig = mode_rig(project_tmp)
    count = rig.provider(GEMINI_COUNT_STAGE)
    selection = rig.provider("concept_select")

    # The same job id books rows under two stages; each stage sees only its own. (The fixture
    # reserves in generate mode, so job 0 is the registered one.)
    fx.reserve(rig.ledger, 0, job=0, stage="count")
    fx.reserve(rig.ledger, 1, job=0, stage="count")
    fx.reserve(rig.ledger, 2, job=0, stage="concept_select")

    assert asyncio.run(count.reservations("job-0")) == 2
    assert asyncio.run(selection.reservations("job-0")) == 1
    assert asyncio.run(count.reservations("job-unseen")) == 0


def test_ledger_job_calls_without_a_stage_still_counts_every_stage(project_tmp: Path) -> None:
    rig = mode_rig(project_tmp)
    fx.reserve(rig.ledger, 0, job=0, stage="count")
    fx.reserve(rig.ledger, 1, job=0, stage="concept_select")

    assert rig.ledger.job_calls("job-0") == 2
    assert rig.ledger.job_calls("job-0", stage="count") == 1
    with pytest.raises(GeminiVlmLedgerError):
        rig.ledger.job_calls("job-0", stage="not-a-stage")


def test_call_prefixes_are_distinct_and_in_grammar() -> None:
    prefixes = [GEMINI_COUNT_CALL_PREFIX, GEMINI_COUNT_SOURCE_CALL_PREFIX]

    assert len(set(prefixes)) == len(prefixes)
    for prefix in prefixes:
        assert re.fullmatch(r"[A-Za-z0-9._-]{1,64}", prefix)
    # A prefix never contains another stage's prefix followed by the id separator.
    assert not any(
        first != second and second.startswith(first + ":")
        for first in prefixes
        for second in prefixes
    )


def test_same_call_id_other_stage_refused_not_free(project_tmp: Path) -> None:
    rig = mode_rig(project_tmp)
    fx.reserve(rig.ledger, 0, job=0, stage="count")

    # The same call id under another stage is a different request: the ledger refuses it.
    with pytest.raises(GeminiVlmLedgerError):
        fx.reserve(rig.ledger, 0, job=0, stage="concept_select")
    assert [row[2] for row in rig.rows()] == ["count"]


def test_role_cap_comes_from_the_stage_block(project_tmp: Path) -> None:
    rig = mode_rig(project_tmp)

    fx.reserve(rig.ledger, 0, job=0, stage="count", role_cap=1)
    # The stage's own cap of one is spent; the job cap (4) is not what refuses it.
    with pytest.raises(GeminiVlmBudgetExhaustedError):
        fx.reserve(rig.ledger, 1, job=0, stage="count", role_cap=1)
    # Another stage of the same job is still free under the job cap.
    fx.reserve(rig.ledger, 2, job=0, stage="concept_select", role_cap=1)


def test_adding_a_stage_without_a_new_manifest_is_refused() -> None:
    old = fx.with_changes({})
    _, data = fx.bound(old, [("generate", fx.job_digest(0))])
    widened = fx.with_changes(
        {
            "stages": ["concept_select", "count"],
            "stage_limits": {"concept_select": 20, "count": 20},
            "window.job_manifest_sha256": hashlib.sha256(data).hexdigest(),
        }
    )
    settings = GeminiVlmSettings.model_validate(widened)

    # The manifest binds the granted stages, so the old document no longer fits the profile.
    with pytest.raises(GeminiVlmError):
        parse_gemini_job_manifest(data, settings)
