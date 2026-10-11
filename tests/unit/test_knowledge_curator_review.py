"""Curator review: identity gate, CLI decisions through the API, and import-to-retrieval E2E."""

from __future__ import annotations

import asyncio
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.config import RuntimeSettings, load_runtime_settings, resolve_runtime_settings
from image_correction.knowledge_api import RetrievalRequest
from image_correction.knowledge_contracts import (
    AssertionPayload,
    AssetPayload,
    KnowledgeLifecycleState,
    KnowledgeRecordKind,
    ReviewState,
)
from image_correction.knowledge_curator_cli import EXIT_OK, EXIT_REFUSED, main
from image_correction.knowledge_curator_import import CuratorImportProfile
from image_correction.knowledge_curator_review import (
    CuratorIdentityError,
    check_curator_identity,
    decide_records,
    pending_groups,
)
from image_correction.knowledge_index import RequirementApplicabilityContext
from image_correction.knowledge_production import ConcreteKnowledgeProductionService
from image_correction.knowledge_runtime import (
    KnowledgeRuntimeSettings,
    assemble_knowledge_runtime_settings,
)
from image_correction.knowledge_store import KnowledgeStore
from image_correction.openai_embeddings import EmbeddingBatchResult
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.references import BindingDecision, RightsAction
from image_correction.requirement_ledger import build_structured_requirement_ledger
from tests.knowledge_curator_support import (
    EXAMPLE_PROFILE,
    csv_row,
    example_profile,
    png_bytes,
    write_folder,
)

NOW = datetime(2026, 10, 11, 9, 0, tzinfo=UTC)
CURATOR = "local-curator"
CONFIG_NAME = "configs/knowledge-test.yaml"


@pytest.fixture
def profile(project_root: Path) -> CuratorImportProfile:
    return example_profile(project_root)


# --- identity gate -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "identity",
    [
        "claude-haiku-5-5-agent-review",
        "user-decision-238a",
        "r3-e2e-collector",
        "curator-import-tool",
        "",
        "LOCAL-CURATOR",
        "local-curator ",
    ],
)
def test_identity_gate_refuses_unlisted_and_agent_identities(
    profile: CuratorImportProfile, identity: str
) -> None:
    with pytest.raises(CuratorIdentityError):
        check_curator_identity(identity, profile)


def test_identity_gate_accepts_a_listed_human_and_matches_tokens_not_substrings(
    project_root: Path,
) -> None:
    base = example_profile(project_root)
    check_curator_identity(CURATOR, base)
    # "mai" must not be mistaken for the agent token "ai".
    listed = base.model_copy(update={"curator_ids": (CURATOR, "mai-curator")})
    check_curator_identity("mai-curator", listed)


@pytest.mark.parametrize(
    "identity", ["codex-reviewer", "Claude", "qwen3.5-curator", "curator-gpt", "Haiku_5"]
)
def test_identity_gate_refuses_listed_but_agent_looking_ids(
    project_root: Path, identity: str
) -> None:
    listed = example_profile(project_root).model_copy(update={"curator_ids": (CURATOR, identity)})
    with pytest.raises(CuratorIdentityError):
        check_curator_identity(identity, listed)


def test_identity_gate_refuses_record_authors_and_profile_patterns(project_root: Path) -> None:
    base = example_profile(project_root)
    with pytest.raises(CuratorIdentityError):
        check_curator_identity(CURATOR, base, record_authors=(CURATOR,))
    patterned = base.model_copy(update={"refused_identity_patterns": ("^local-",)})
    with pytest.raises(CuratorIdentityError):
        check_curator_identity(CURATOR, patterned)


# --- project with a real knowledge profile -----------------------------------------------


class _Embedding:
    """Test double for the embedding client; vectors are fixed and never a live inference."""

    supports_bounded_cancellation = True

    def __init__(self) -> None:
        self.closed = False

    async def embed(self, input_texts: tuple[str, ...], *, input_kind: str) -> EmbeddingBatchResult:
        del input_kind
        return EmbeddingBatchResult(
            model="Qwen/Qwen3-Embedding-0.6B",
            dimensions=3,
            vectors=tuple((1.0, 0.0, 0.0) for _ in input_texts),
            response_sha256="e" * 64,
            prompt_tokens=len(input_texts),
        )

    async def close(self) -> None:
        self.closed = True


def _rebase(value: Any, prefix: str) -> Any:
    if isinstance(value, str) and value.startswith("./data/knowledge"):
        return f"{prefix}{value[len('./data/knowledge') :]}"
    if isinstance(value, dict):
        return {key: _rebase(item, prefix) for key, item in value.items()}
    if isinstance(value, list):
        return [_rebase(item, prefix) for item in value]
    return value


@pytest.fixture
def curator_project(project_root: Path, project_tmp: Path) -> Path:
    """A project root below the test directory whose knowledge profile is the dev profile."""

    settings = load_runtime_settings("configs/dev.yaml", project_root).settings
    payload = settings.model_dump(mode="json")
    payload["knowledge"]["embedding"]["dimensions"] = 3
    RuntimeSettings.model_validate(payload)
    configs = project_tmp / "configs"
    configs.mkdir()
    (configs / "knowledge-test.yaml").write_text(
        yaml.safe_dump(_rebase(payload, "./data/knowledge")), encoding="utf-8"
    )
    (project_tmp / EXAMPLE_PROFILE).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(project_root / EXAMPLE_PROFILE, project_tmp / EXAMPLE_PROFILE)
    return project_tmp


def _cli(
    root: Path,
    *args: str,
    interactive: bool = True,
    answer: str = CURATOR,
    profile_path: str = EXAMPLE_PROFILE,
) -> int:
    return main(
        [
            "--project-root",
            str(root),
            "--config",
            CONFIG_NAME,
            "--profile",
            profile_path,
            *args,
        ],
        is_interactive=lambda: interactive,
        confirm=lambda prompt: answer,
    )


def _runtime(root: Path) -> KnowledgeRuntimeSettings:
    payload = load_runtime_settings(CONFIG_NAME, root).settings
    return assemble_knowledge_runtime_settings(resolve_runtime_settings(payload, root))


def _store(root: Path) -> KnowledgeStore:
    runtime = _runtime(root)
    return KnowledgeStore(root, runtime.database_path, runtime.blob_root, runtime.store_limits)


def _import_two(root: Path) -> Path:
    folder = write_folder(
        root / "incoming",
        {"a.png": png_bytes((250, 0, 0)), "b.png": png_bytes((0, 250, 0))},
        [
            csv_row("a.png", "Corgi dog", "welsh corgi"),
            csv_row("b.png", "Beagle dog", "", license_id="CC0-1.0"),
        ],
    )
    code = _cli(root, "import-folder", "--source", str(folder), "--report", "incoming-report.json")
    assert code == EXIT_OK
    return folder


def _states(store: KnowledgeStore) -> dict[tuple[str, str], int]:
    counts: dict[tuple[str, str], int] = {}
    for record in store.list_current(500, require_complete=True):
        key = (record.lifecycle_state.value, record.review.state.value)
        counts[key] = counts.get(key, 0) + 1
    return counts


def test_cli_import_folder_writes_drafts_report_and_audit(curator_project: Path) -> None:
    _import_two(curator_project)
    store = _store(curator_project)
    assert _states(store) == {("draft", "pending_review"): 2 * 7 + 2 + 1}
    report = json.loads((curator_project / "incoming-report.json").read_text(encoding="utf-8"))
    assert report["status"] == "imported"
    assert report["records_created"] == 17
    assert not list((curator_project / ".tmp" / "knowledge-import-staging").glob("*"))
    assert (
        _cli(curator_project, "import-folder", "--source", str(curator_project / "incoming")) == 0
    )
    assert _states(store) == {("draft", "pending_review"): 17}


def test_cli_import_refuses_a_bad_catalogue_without_writing(
    curator_project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = write_folder(
        curator_project / "bad",
        {"a.png": png_bytes()},
        [csv_row("a.png", license_id="proprietary")],
    )
    assert _cli(curator_project, "import-folder", "--source", str(folder)) == EXIT_REFUSED
    assert "unknown_license" in capsys.readouterr().out
    assert _states(_store(curator_project)) == {}


def test_cli_dry_run_writes_nothing(curator_project: Path) -> None:
    folder = write_folder(curator_project / "dry", {"a.png": png_bytes()}, [csv_row("a.png")])
    assert _cli(curator_project, "import-folder", "--source", str(folder), "--dry-run") == EXIT_OK
    assert _states(_store(curator_project)) == {}


def test_cli_rejects_a_profile_outside_configs_and_unknown_config(
    curator_project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _cli(curator_project, "pending", profile_path="incoming/profile.yaml") == EXIT_REFUSED
    assert "refused" in capsys.readouterr().err
    code = main(
        [
            "--project-root",
            str(curator_project),
            "--config",
            "configs/none.yaml",
            "--profile",
            EXAMPLE_PROFILE,
            "pending",
        ]
    )
    assert code == EXIT_REFUSED


def test_pending_lists_one_group_per_image_with_label_licence_and_url(
    curator_project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _import_two(curator_project)
    capsys.readouterr()
    assert _cli(curator_project, "pending", "--json") == EXIT_OK
    groups = json.loads(capsys.readouterr().out)
    assert sorted(label for group in groups for label in group["labels"]) == [
        "Beagle dog",
        "Corgi dog",
    ]
    by_label = {group["labels"][0]: group for group in groups}
    assert by_label["Corgi dog"]["license_ids"] == ["CC-BY-SA-4.0"]
    assert by_label["Beagle dog"]["license_ids"] == ["CC0-1.0"]
    assert all(len(group["records"]) == 7 for group in groups)
    assert all(len(group["shared_records"]) >= 1 for group in groups)
    assert _cli(curator_project, "pending") == EXIT_OK
    assert "2 image group(s) pending review" in capsys.readouterr().out


def _group_of(root: Path, label: str) -> str:
    store = _store(root)
    for group in pending_groups(store, 500):
        if label in group.labels:
            return group.group_id
    raise AssertionError(label)


@pytest.mark.parametrize(
    ("curator", "interactive", "answer"),
    [
        (CURATOR, False, CURATOR),
        (CURATOR, True, "someone-else"),
        (CURATOR, True, ""),
        ("claude-haiku-5-5-agent-review", True, "claude-haiku-5-5-agent-review"),
        ("not-in-profile", True, "not-in-profile"),
        ("curator-import-tool", True, "curator-import-tool"),
    ],
)
def test_decide_refuses_agents_unlisted_ids_and_unconfirmed_sessions(
    curator_project: Path, curator: str, interactive: bool, answer: str
) -> None:
    _import_two(curator_project)
    group = _group_of(curator_project, "Corgi dog")
    code = _cli(
        curator_project,
        "decide",
        "--curator",
        curator,
        "--group",
        group,
        "--approve",
        interactive=interactive,
        answer=answer,
    )
    assert code == EXIT_REFUSED
    assert _states(_store(curator_project)) == {("draft", "pending_review"): 17}


def test_decide_requires_a_target_a_known_group_and_a_reject_reason(
    curator_project: Path,
) -> None:
    _import_two(curator_project)
    assert _cli(curator_project, "decide", "--curator", CURATOR, "--approve") == EXIT_REFUSED
    assert (
        _cli(curator_project, "decide", "--curator", CURATOR, "--group", "nope", "--approve")
        == EXIT_REFUSED
    )
    group = _group_of(curator_project, "Corgi dog")
    assert (
        _cli(curator_project, "decide", "--curator", CURATOR, "--group", group, "--reject")
        == EXIT_REFUSED
    )
    assert _states(_store(curator_project)) == {("draft", "pending_review"): 17}


def test_decide_approve_moves_one_image_group_and_its_shared_records(
    curator_project: Path,
) -> None:
    _import_two(curator_project)
    group = _group_of(curator_project, "Corgi dog")
    code = _cli(curator_project, "decide", "--curator", CURATOR, "--group", group, "--approve")
    assert code == EXIT_OK
    store = _store(curator_project)
    approved = [
        r
        for r in store.list_current(500, require_complete=True)
        if r.review.state is ReviewState.APPROVED
    ]
    assert {r.kind for r in approved} >= {KnowledgeRecordKind.ASSET, KnowledgeRecordKind.CONCEPT}
    for record in approved:
        assert record.lifecycle_state is KnowledgeLifecycleState.ACTIVE
        assert record.review.reviewed_by == CURATOR
    remaining = pending_groups(store, 500)
    assert [g.labels for g in remaining] == [("Beagle dog",)]
    # The decisions are audit events written by the real API route.
    assert any(event.actor_id == CURATOR for event in store.list_audit_events(500))


def test_decide_reject_keeps_shared_records_and_needs_a_reason(curator_project: Path) -> None:
    _import_two(curator_project)
    group = _group_of(curator_project, "Beagle dog")
    code = _cli(
        curator_project,
        "decide",
        "--curator",
        CURATOR,
        "--group",
        group,
        "--reject",
        "--reason",
        "wrong breed",
    )
    assert code == EXIT_OK
    states = _states(_store(curator_project))
    assert states[("rejected", "rejected")] == 7
    assert ("active", "approved") not in states
    assert states[("draft", "pending_review")] == 17 - 7


def test_reimport_after_curator_approval_does_not_reset_the_decision(curator_project: Path) -> None:
    folder = _import_two(curator_project)
    group = _group_of(curator_project, "Corgi dog")
    assert _cli(curator_project, "decide", "--curator", CURATOR, "--group", group, "--approve") == 0
    before = _states(_store(curator_project))
    assert _cli(curator_project, "import-folder", "--source", str(folder)) == EXIT_OK
    assert _states(_store(curator_project)) == before


@pytest.mark.asyncio
async def test_decide_records_surfaces_api_refusals_per_record(curator_project: Path) -> None:
    from image_correction.knowledge_curator_review import build_review_app

    _import_two(curator_project)
    store = _store(curator_project)
    runtime = _runtime(curator_project)
    app = build_review_app(
        store, curator_id=CURATOR, import_limits=runtime.import_limits, api_settings=runtime.api
    )
    record = store.list_current(500, require_complete=True)[0]
    ghost = record.model_copy(update={"record_id": "no-such-record"})
    missing = await decide_records(app, [ghost], state="approved", reason=None)
    assert missing[0]["status"] == "error" and missing[0]["http_status"] == 404
    with pytest.raises(ValueError, match="reason"):
        await decide_records(app, [record], state="rejected", reason=None)
    with pytest.raises(ValueError, match="approved or rejected"):
        await decide_records(app, [record], state="active", reason=None)
    first = await decide_records(app, [record], state="approved", reason=None)
    again = await decide_records(app, [record], state="approved", reason=None)
    assert first[0]["status"] == "ok"
    assert again[0]["status"] == "error"


# --- import -> approve -> build -> activate -> retrieve ----------------------------------


async def _wait_until_ready(service: ConcreteKnowledgeProductionService) -> Any:
    for _ in range(300):
        status = await service.get_index_status()
        if status.state != "building":
            return status
        await asyncio.sleep(0.01)
    raise AssertionError("index build did not finish")


def _import_and_approve_corgi(root: Path) -> str:
    _import_two(root)
    corgi = _group_of(root, "Corgi dog")
    assert _cli(root, "decide", "--curator", CURATOR, "--group", corgi, "--approve") == 0
    return corgi


@pytest.mark.asyncio
async def test_import_approve_build_activate_retrieves_only_the_approved_asset(
    curator_project: Path,
) -> None:
    corgi = await asyncio.to_thread(_import_and_approve_corgi, curator_project)

    store = _store(curator_project)
    corgi_asset = next(
        r for r in store.list_current(500, require_complete=True) if r.record_id == corgi
    )
    assert isinstance(corgi_asset.payload, AssetPayload)
    assertion = next(
        r.payload.assertion
        for r in store.list_current(500, require_complete=True)
        if isinstance(r.payload, AssertionPayload)
        and r.payload.assertion.assertion_id == corgi_asset.payload.asset.assertion_ids[0]
    )
    embedding = _Embedding()
    service = ConcreteKnowledgeProductionService(
        store=store, runtime=_runtime(curator_project), embeddings=embedding, now=lambda: NOW
    )
    try:
        started = await service.start_index_build(actor_id=CURATOR, idempotency_key="build-1")
        assert started.state == "building"
        ready = await _wait_until_ready(service)
        assert ready.state == "ready"
        activated = await service.activate_index(
            build_id=ready.build_id, actor_id=CURATOR, expected_etag=ready.etag
        )
        assert activated.active_revision is not None

        envelope = build_prompt_envelope(
            prompt_id="original",
            role=PromptRole.ORIGINAL,
            raw_content="identity:Corgi dog",
            declared_format=PromptFormat.TAGS,
        )
        ledger = build_structured_requirement_ledger(envelope, max_atomic_excerpt_units=4)
        requirement = ledger.requirements[0]
        request = RetrievalRequest(
            requirementId=requirement.id,
            query="Corgi dog",
            language="en",
            domain="other",
            limit=5,
            ledger=ledger,
            applicabilityContext=RequirementApplicabilityContext(
                domain="other",
                target_entity_id=assertion.subject_id,
                facets=(),
                negated_facts=frozenset(),
                required_rights_actions=frozenset(
                    {RightsAction.INDEX_TEXT, RightsAction.USE_AS_EDITOR_INPUT}
                ),
                requested_transfers=frozenset({"shape"}),
                evaluated_at=NOW,
            ),
        )
        result = await service.retrieve(request)
    finally:
        await service.close()
    assert embedding.closed
    # Candidate ids are "<asset id>:<role>"; only the approved image may appear.
    assert [c.record_id for c in result.candidates] == [f"{corgi}:illustration"]
    assert result.candidates[0].binding.decision is BindingDecision.ACCEPTED
