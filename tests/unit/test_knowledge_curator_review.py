"""Curator review: identity gate, CLI decisions through the API, and import-to-retrieval E2E."""

from __future__ import annotations

import asyncio
import inspect
import io
import json
import shutil
from contextlib import redirect_stdout
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

from image_correction.config import (
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
    runtime_settings_profile_payload,
)
from image_correction.knowledge_api import (
    BundleFreezeRequest,
    KnowledgeApiError,
    RetrievalRequest,
)
from image_correction.knowledge_contracts import (
    AssertionPayload,
    AssetPayload,
    KnowledgeDomain,
    KnowledgeLifecycleState,
    KnowledgeRecordKind,
    ReviewState,
    knowledge_payload_sha256,
)
from image_correction.knowledge_curator_cli import EXIT_OK, EXIT_REFUSED, _main, main
from image_correction.knowledge_curator_import import CuratorImportError, CuratorImportProfile
from image_correction.knowledge_curator_pin import PinVault
from image_correction.knowledge_curator_review import (
    CLI_DECISION_MARKER,
    CuratorIdentityError,
    check_curator_identity,
    cli_decision_reason,
    decide_records,
    pending_groups,
)
from image_correction.knowledge_index import RequirementApplicabilityContext
from image_correction.knowledge_runtime import (
    KnowledgeRuntimeSettings,
    assemble_knowledge_runtime_settings,
)
from image_correction.knowledge_store import KnowledgeStore
from image_correction.openai_embeddings import EmbeddingBatchResult
from image_correction.paths import ProjectPaths
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.references import AssertionStatus, BindingDecision, RightsAction
from tests.knowledge_curator_support import (
    CHEAP_PIN_COST,
    EXAMPLE_PROFILE,
    TEST_PIN,
    ScriptedConsole,
    csv_row,
    example_profile,
    png_bytes,
    store_test_pin,
    write_folder,
)
from tests.support.embedding_service_profile import managed_knowledge_dev_payload
from tests.support.model_ledger_fixtures import annotated_model_ledger
from tests.support.store_transfer import (
    LabelledStoreProductionService as ConcreteKnowledgeProductionService,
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
def test_identity_gate_uses_explicit_principal_authorization_without_name_inference(
    project_root: Path, identity: str
) -> None:
    listed = example_profile(project_root).model_copy(update={"curator_ids": (CURATOR, identity)})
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
    return make_curator_project(project_root, project_tmp)


def make_curator_project(project_root: Path, project_tmp: Path) -> Path:
    """A project root below the test directory whose knowledge profile is the dev profile."""

    # The managed knowledge embedding the dev profile carried before decision 426.
    settings = RuntimeSettings.model_validate(managed_knowledge_dev_payload(project_root))
    payload = cast(dict[str, Any], runtime_settings_profile_payload(settings, mode="json"))
    payload["knowledge"]["embedding"]["dimensions"] = 3
    RuntimeSettings.model_validate(payload)
    configs = project_tmp / "configs"
    configs.mkdir()
    (configs / "knowledge-test.yaml").write_text(
        yaml.safe_dump(_rebase(payload, "./data/knowledge")), encoding="utf-8"
    )
    (project_tmp / EXAMPLE_PROFILE).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(project_root / EXAMPLE_PROFILE, project_tmp / EXAMPLE_PROFILE)
    # The pinned label table and approval the example profile names (import-infor reads them).
    shutil.copytree(
        project_root / "evaluation-data" / "r3-vn-aliases",
        project_tmp / "evaluation-data" / "r3-vn-aliases",
    )
    store_test_pin(project_tmp, CURATOR)
    return project_tmp


def _cli(
    root: Path,
    *args: str,
    console: ScriptedConsole | None = None,
    profile_path: str = EXAMPLE_PROFILE,
    config: str = CONFIG_NAME,
) -> int:
    """Run the CLI with a scripted terminal; by default the user types the right PIN once."""

    prefix = ["--project-root", str(root), "--config", config, "--profile", profile_path]
    owner = console or ScriptedConsole(TEST_PIN)
    if args[0] == "decide" and "--preview" not in args and "--expect-preview-id" not in args:
        with redirect_stdout(io.StringIO()) as shown:
            code = _main([*prefix, *args, "--preview"], console=owner, pin_cost=CHEAP_PIN_COST)
        if code != EXIT_OK:
            return code
        args = (*args, "--expect-preview-id", json.loads(shown.getvalue())["preview_id"])
    return _main([*prefix, *args], console=owner, pin_cost=CHEAP_PIN_COST)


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


def _infor_source(project_root: Path, root: Path) -> Path:
    """The tracked two-folder infor fixture plus generated images, inside the test project."""

    source = root / "database"
    for name in ("banh_bot_loc", "hau_dong"):
        shutil.copytree(project_root / "tests/fixtures/infor_import" / name, source / name)
    (source / "banh_bot_loc" / "a.png").write_bytes(png_bytes((250, 0, 0)))
    (source / "hau_dong" / "c.png").write_bytes(png_bytes((0, 250, 0)))
    return source


def _import_infor(
    root: Path, source: Path, *extra: str, rights_class: str = "rnd_noncommercial"
) -> int:
    return _cli(
        root, "import-infor", "--source", str(source), "--rights-class", rights_class, *extra
    )


def test_cli_import_infor_dry_run_lists_drafts_and_writes_nothing(
    project_root: Path, curator_project: Path
) -> None:
    source = _infor_source(project_root, curator_project)
    assert _import_infor(curator_project, source, "--dry-run", "--report", "infor.json") == EXIT_OK
    assert _states(_store(curator_project)) == {}
    report = json.loads((curator_project / "infor.json").read_text(encoding="utf-8"))
    assert report["status"] == "dry_run"
    assert report["records_planned"] == 2 * 7 + 2 + 1
    drafts = report["origin"]["drafts"]
    assert [draft["keyword"] for draft in drafts] == ["Bánh bột lọc", "Hầu đồng"]
    assert all(draft["rights_class"] == "rnd_noncommercial" for draft in drafts)
    assert all(len(draft["image_sha256"]) == draft["image_count"] == 1 for draft in drafts)
    assert all(draft["description_characters"] > 0 for draft in drafts)


def test_cli_import_infor_stores_drafts_and_pending_shows_the_descriptions(
    project_root: Path, curator_project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _infor_source(project_root, curator_project)
    assert _import_infor(curator_project, source) == EXIT_OK
    assert _states(_store(curator_project)) == {("draft", "pending_review"): 17}
    capsys.readouterr()
    assert _cli(curator_project, "pending", "--json") == EXIT_OK
    groups = json.loads(capsys.readouterr().out)
    by_label = {group["labels"][0]: group for group in groups}
    assert by_label["Hầu đồng"]["license_ids"] == ["rights-class:rnd_noncommercial"]
    assert by_label["Hầu đồng"]["descriptions"] == [
        {
            "label": "Hầu đồng",
            "description": "Hầu đồng là nghi lễ trong tín ngưỡng thờ Mẫu của người Việt.",
        }
    ]
    assert by_label["Bánh bột lọc"]["descriptions"][0]["description"].endswith("loại trần.")
    assert _cli(curator_project, "pending") == EXIT_OK
    text = capsys.readouterr().out
    assert "  description of Bánh bột lọc (" in text
    assert "    Có loại gói lá chuối và loại trần." in text


def test_cli_import_infor_refuses_an_undeclared_class_and_a_concept_conflict(
    project_root: Path, curator_project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _infor_source(project_root, curator_project)
    assert _import_infor(curator_project, source, rights_class="cc_by") == EXIT_REFUSED
    assert "not declared" in capsys.readouterr().err
    assert _states(_store(curator_project)) == {}
    # A CSV import already owns the concept id of "Bánh bột lọc" without a description.
    folder = write_folder(
        curator_project / "incoming",
        {"z.png": png_bytes((5, 5, 250))},
        [csv_row("z.png", "Bánh bột lọc", "", license_id="CC0-1.0")],
    )
    assert _cli(curator_project, "import-folder", "--source", str(folder)) == EXIT_OK
    before = _states(_store(curator_project))
    capsys.readouterr()
    assert _import_infor(curator_project, source) == EXIT_REFUSED
    assert '"conflicts"' in capsys.readouterr().out
    assert _states(_store(curator_project)) == before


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
    ("curator", "interactive"),
    [
        (CURATOR, False),
        ("claude-haiku-5-5-agent-review", True),
        ("not-in-profile", True),
        ("curator-import-tool", True),
    ],
)
def test_decide_refuses_agents_unlisted_ids_and_sessions_without_a_terminal(
    curator_project: Path, curator: str, interactive: bool
) -> None:
    _import_two(curator_project)
    group = _group_of(curator_project, "Corgi dog")
    console = ScriptedConsole(TEST_PIN, interactive=interactive)
    code = _cli(
        curator_project,
        "decide",
        "--curator",
        curator,
        "--group",
        group,
        "--approve",
        console=console,
    )
    assert code == EXIT_REFUSED
    assert console.prompts == []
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


# --- the terminal decision gate: development profile, terminal, PIN ----------------------


def _variant(root: Path, source: str, name: str, edit: Any) -> str:
    """Write an edited copy of a project YAML under configs/ and return its relative path."""

    payload = yaml.safe_load((root / source).read_text(encoding="utf-8"))
    edit(payload)
    target = root / "configs" / name
    target.write_text(yaml.safe_dump(payload), encoding="utf-8")
    return target.relative_to(root).as_posix()


def _profile_variant(root: Path, name: str, **updates: Any) -> str:
    def edit(payload: dict[str, Any]) -> None:
        payload["knowledge_curator_import"].update(updates)

    return _variant(root, EXAMPLE_PROFILE, name, edit)


def _config_variant(root: Path, name: str, *, gateway: bool, actor: str | None) -> str:
    def edit(payload: dict[str, Any]) -> None:
        payload["knowledge"]["api"]["trusted_gateway_required"] = gateway
        payload["knowledge"]["api"]["development_actor_id"] = actor

    return _variant(root, CONFIG_NAME, name, edit)


def _decide_args(root: Path, curator: str, *extra: str) -> tuple[str, ...]:
    group = _group_of(root, "Corgi dog")
    return ("decide", "--curator", curator, "--group", group, *extra)


def _assert_untouched(root: Path) -> None:
    assert _states(_store(root)) == {("draft", "pending_review"): 17}


@pytest.mark.parametrize("actor", [None, CURATOR])
def test_decide_and_set_pin_are_refused_under_a_trusted_gateway_profile(
    curator_project: Path, capsys: pytest.CaptureFixture[str], actor: str | None
) -> None:
    _import_two(curator_project)
    config = _config_variant(curator_project, "gateway.yaml", gateway=True, actor=actor)
    console = ScriptedConsole(TEST_PIN, TEST_PIN)
    args = _decide_args(curator_project, CURATOR, "--approve")
    capsys.readouterr()
    assert _cli(curator_project, *args, console=console, config=config) == EXIT_REFUSED
    refusal = capsys.readouterr().err
    # A gateway profile that also names a development actor is already invalid configuration,
    # so the CLI gate is defence in depth there.
    assert ("trusted-gateway" if actor is None else "ConfigurationError") in refusal
    assert _cli(
        curator_project, "set-pin", "--curator", CURATOR, console=console, config=config
    ) == (EXIT_REFUSED)
    assert console.prompts == []
    _assert_untouched(curator_project)


def test_decide_accepts_only_the_development_actor_even_when_more_curators_are_listed(
    curator_project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _import_two(curator_project)
    profile = _profile_variant(curator_project, "two.yaml", curator_ids=[CURATOR, "mary"])
    console = ScriptedConsole(TEST_PIN)
    capsys.readouterr()
    code = _cli(
        curator_project,
        *_decide_args(curator_project, "mary", "--approve"),
        console=console,
        profile_path=profile,
    )
    assert code == EXIT_REFUSED
    assert "development_actor_id" in capsys.readouterr().err
    assert console.prompts == []
    _assert_untouched(curator_project)


def test_an_agent_written_curator_id_in_both_profiles_is_still_refused(
    curator_project: Path,
) -> None:
    _import_two(curator_project)
    agent = "claude-haiku-5-5-agent-review"
    profile = _profile_variant(curator_project, "agent.yaml", curator_ids=[agent])
    config = _config_variant(curator_project, "agent-config.yaml", gateway=False, actor=agent)
    console = ScriptedConsole(TEST_PIN)
    code = _cli(
        curator_project,
        *_decide_args(curator_project, agent, "--approve"),
        console=console,
        config=config,
        profile_path=profile,
    )
    assert code == EXIT_REFUSED
    assert console.prompts == []
    _assert_untouched(curator_project)


def test_decide_without_a_stored_pin_is_a_setup_refusal(
    curator_project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _import_two(curator_project)
    for stored in (curator_project / ".secrets").glob("curator-pin*"):
        stored.unlink()
    console = ScriptedConsole(TEST_PIN)
    capsys.readouterr()
    code = _cli(
        curator_project, *_decide_args(curator_project, CURATOR, "--approve"), console=console
    )
    assert code == EXIT_REFUSED
    assert "set-pin" in capsys.readouterr().err
    assert console.prompts == []
    _assert_untouched(curator_project)


def test_wrong_pins_lock_decide_and_the_right_pin_is_then_refused(curator_project: Path) -> None:
    _import_two(curator_project)
    args = _decide_args(curator_project, CURATOR, "--approve")
    limit = example_profile(curator_project).pin_max_attempts
    wrong = ScriptedConsole(*(f"wrong pin {n:03d}" for n in range(limit + 2)))
    assert _cli(curator_project, *args, console=wrong) == EXIT_REFUSED
    assert len(wrong.prompts) == limit
    right = ScriptedConsole(TEST_PIN)
    assert _cli(curator_project, *args, console=right) == EXIT_REFUSED
    assert right.prompts == []
    _assert_untouched(curator_project)


def test_pin_attempt_limit_min_length_and_file_come_from_the_profile(curator_project: Path) -> None:
    _import_two(curator_project)
    profile = _profile_variant(
        curator_project,
        "pin.yaml",
        pin_max_attempts=1,
        pin_min_length=6,
        pin_file=".secrets/second-pin",
    )
    second = PinVault(
        ProjectPaths(curator_project),
        ".secrets/second-pin",
        max_attempts=1,
        min_length=6,
        cost=CHEAP_PIN_COST,
    )
    second.set_pin(ScriptedConsole("abc123", "abc123"), curator_id=CURATOR)
    args = _decide_args(curator_project, CURATOR, "--approve")
    one_wrong = ScriptedConsole("nope12", "abc123")
    assert _cli(curator_project, *args, console=one_wrong, profile_path=profile) == EXIT_REFUSED
    assert len(one_wrong.prompts) == 1, "pin_max_attempts: 1 allows exactly one try"
    for slot in (curator_project / ".secrets").glob("second-pin.attempt-*"):
        slot.unlink()
    ok = ScriptedConsole("abc123")
    assert _cli(curator_project, *args, console=ok, profile_path=profile) == EXIT_OK


@pytest.mark.parametrize(
    "override",
    [
        {"pin_max_attempts": 0},
        {"pin_max_attempts": -1},
        {"pin_max_attempts": True},
        {"pin_min_length": 5},
        {"pin_min_length": 129},
        {"pin_file": "curator-pin"},
        {"pin_file": ".secrets/sub/pin"},
        {"pin_file": ".secrets/../pin"},
        {"pin_file": "/etc/pin"},
        {"pin_file": ""},
    ],
)
def test_invalid_pin_profile_settings_are_refused(
    curator_project: Path, override: dict[str, Any]
) -> None:
    profile = _profile_variant(curator_project, "bad-pin.yaml", **override)
    assert _cli(curator_project, "pending", profile_path=profile) == EXIT_REFUSED


def test_pin_attempt_limit_is_an_explicit_profile_value_without_a_source_ceiling(
    curator_project: Path,
) -> None:
    profile = _profile_variant(curator_project, "raised-attempts.yaml", pin_max_attempts=11)
    assert _cli(curator_project, "pending", profile_path=profile) == EXIT_OK


@pytest.mark.parametrize("length", [65, 128])
def test_pin_min_length_is_a_profile_value_up_to_the_vault_parser_bound(
    curator_project: Path, length: int
) -> None:
    profile = _profile_variant(curator_project, "long-pin.yaml", pin_min_length=length)
    assert _cli(curator_project, "pending", profile_path=profile) == EXIT_OK


@pytest.mark.parametrize("missing", ["pin_file", "pin_max_attempts", "pin_min_length"])
def test_pin_profile_settings_have_no_hidden_default(curator_project: Path, missing: str) -> None:
    def edit(payload: dict[str, Any]) -> None:
        del payload["knowledge_curator_import"][missing]

    profile = _variant(curator_project, EXAMPLE_PROFILE, "no-pin.yaml", edit)
    assert _cli(curator_project, "pending", profile_path=profile) == EXIT_REFUSED


def test_the_example_profile_pin_settings_are_the_documented_ones(project_root: Path) -> None:
    loaded = example_profile(project_root)
    assert (loaded.pin_file, loaded.pin_max_attempts, loaded.pin_min_length) == (
        ".secrets/curator-pin",
        5,
        8,
    )


def test_decide_never_takes_the_pin_from_argv_environment_or_a_pipe(
    curator_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _import_two(curator_project)
    base = [
        "--project-root",
        str(curator_project),
        "--config",
        CONFIG_NAME,
        "--profile",
        EXAMPLE_PROFILE,
    ]
    decide = _decide_args(curator_project, CURATOR, "--approve")
    with pytest.raises(SystemExit):
        main([*base, *decide, "--pin", TEST_PIN])
    for name in ("CURATOR_PIN", "PIN", "KNOWLEDGE_CURATOR_PIN"):
        monkeypatch.setenv(name, TEST_PIN)
    monkeypatch.setattr("sys.stdin", io.StringIO(TEST_PIN + "\n"))
    # The public entry point has no console parameter; a pipe is not a terminal.
    assert main([*base, *decide]) == EXIT_REFUSED
    assert list(inspect.signature(main).parameters) == ["argv"]
    _assert_untouched(curator_project)


def test_decide_records_the_cli_audit_marker_and_never_the_pin(
    curator_project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _import_two(curator_project)
    console = ScriptedConsole(TEST_PIN)
    capsys.readouterr()
    code = _cli(
        curator_project,
        *_decide_args(curator_project, CURATOR, "--approve", "--reason", "looks right"),
        console=console,
    )
    assert code == EXIT_OK
    shown = capsys.readouterr()
    assert TEST_PIN not in shown.out + shown.err
    assert not any(TEST_PIN in prompt for prompt in console.prompts)
    approved = [
        record
        for record in _store(curator_project).list_current(500, require_complete=True)
        if record.review.state is ReviewState.APPROVED
    ]
    assert approved
    assert {record.review.reason for record in approved} == {f"{CLI_DECISION_MARKER}: looks right"}
    assert {record.review.reviewed_by for record in approved} == {CURATOR}


def _assertions(root: Path) -> list[Any]:
    return [
        record
        for record in _store(root).list_current(500, require_complete=True)
        if record.kind is KnowledgeRecordKind.ASSERTION
    ]


def test_imported_assertions_stay_unverified_until_a_human_approves_them(
    curator_project: Path,
) -> None:
    _import_two(curator_project)
    before = _assertions(curator_project)
    assert before
    for record in before:
        assertion = record.payload.assertion
        assert (assertion.status, assertion.reviewed_by) == (AssertionStatus.UNVERIFIED, None)
    code = _cli(curator_project, *_decide_args(curator_project, CURATOR, "--approve"))
    assert code == EXIT_OK
    approved = [r for r in _assertions(curator_project) if r.review.state is ReviewState.APPROVED]
    assert approved
    for record in approved:
        assertion = record.payload.assertion
        assert assertion.status is AssertionStatus.USER_APPROVED
        assert assertion.reviewed_by == CURATOR
        assert assertion.reviewed_at == record.review.reviewed_at
        assert record.payload_sha256 == knowledge_payload_sha256(record.payload)
    untouched = [
        r for r in _assertions(curator_project) if r.review.state is not ReviewState.APPROVED
    ]
    assert untouched
    assert all(r.payload.assertion.status is AssertionStatus.UNVERIFIED for r in untouched)


def test_reject_needs_the_curators_own_reason_before_any_pin_prompt(curator_project: Path) -> None:
    _import_two(curator_project)
    console = ScriptedConsole(TEST_PIN)
    code = _cli(
        curator_project, *_decide_args(curator_project, CURATOR, "--reject"), console=console
    )
    assert code == EXIT_REFUSED
    assert console.prompts == []
    assert cli_decision_reason(False, None) == CLI_DECISION_MARKER
    assert cli_decision_reason(True, "blurry") == f"{CLI_DECISION_MARKER}: blurry"
    with pytest.raises(CuratorImportError):
        cli_decision_reason(True, "  ")
    with pytest.raises(CuratorImportError):
        cli_decision_reason(False, "x" * 5000)


def test_set_pin_with_the_default_cost_stores_a_hash_and_guards_replacement(
    curator_project: Path,
) -> None:
    for stored in (curator_project / ".secrets").glob("curator-pin*"):
        stored.unlink()
    pin = "brand new pin"
    base = [
        "--project-root",
        str(curator_project),
        "--config",
        CONFIG_NAME,
        "--profile",
        EXAMPLE_PROFILE,
        "set-pin",
        "--curator",
        CURATOR,
    ]
    # No injected cost: the documented default scrypt cost is used end to end.
    assert _main(base, console=ScriptedConsole(pin, pin)) == EXIT_OK
    pin_file = curator_project / ".secrets" / "curator-pin"
    stored_line = pin_file.read_text(encoding="ascii")
    assert "$131072$8$1$" in stored_line
    assert pin not in stored_line
    intruder = ScriptedConsole("guess one 11", "guess two 22", "guess three", "attacker pin 1")
    assert _main(base, console=intruder, pin_cost=CHEAP_PIN_COST) == EXIT_REFUSED
    assert pin_file.read_text(encoding="ascii") == stored_line


@pytest.mark.parametrize(
    ("curator", "interactive"),
    [("claude-haiku-5-5-agent-review", True), ("not-in-profile", True), (CURATOR, False)],
)
def test_set_pin_refuses_agents_unlisted_ids_and_missing_terminals(
    curator_project: Path, curator: str, interactive: bool
) -> None:
    for stored in (curator_project / ".secrets").glob("curator-pin*"):
        stored.unlink()
    console = ScriptedConsole("some pin 1234", "some pin 1234", interactive=interactive)
    assert _cli(curator_project, "set-pin", "--curator", curator, console=console) == EXIT_REFUSED
    assert not (curator_project / ".secrets" / "curator-pin").exists()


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
    service = ConcreteKnowledgeProductionService(  # type: ignore[no-untyped-call]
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
        ledger = annotated_model_ledger(envelope)
        requirement = ledger.requirements[0]
        request = RetrievalRequest(
            requirementId=requirement.id,
            query="Corgi dog",
            language="en",
            domain="other",
            limit=5,
            ledger=ledger,
            applicabilityContext=RequirementApplicabilityContext(
                domain=KnowledgeDomain.OTHER,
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


def _grant_cloud_use(root: Path) -> None:
    """Opt the copied example profile's import into the cloud (it commits ``denied``)."""

    path = root / EXAMPLE_PROFILE
    text = path.read_text(encoding="utf-8")
    assert text.count("  cloud_use: denied\n") == 1
    path.write_text(
        text.replace("  cloud_use: denied\n", "  cloud_use: granted\n"), encoding="utf-8"
    )


def _set_class_uses(root: Path, uses: list[str]) -> None:
    path = root / CONFIG_NAME
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    payload["knowledge"]["index"]["rights_class_uses"] = {"rnd_noncommercial": uses}
    path.write_text(yaml.safe_dump(payload), encoding="utf-8")


def _import_and_approve_hau_dong(project_root: Path, root: Path) -> str:
    assert _import_infor(root, _infor_source(project_root, root)) == EXIT_OK
    group = _group_of(root, "Hầu đồng")
    assert _cli(root, "decide", "--curator", CURATOR, "--group", group, "--approve") == 0
    return group


async def _freeze_hau_dong(root: Path, asset_id: str) -> Any:
    """Build, activate, retrieve "Hầu đồng" and freeze the curator bundle of its one hit."""

    store = _store(root)
    current = store.list_current(500, require_complete=True)
    asset = next(r for r in current if r.record_id == asset_id)
    assert isinstance(asset.payload, AssetPayload)
    assertion = next(
        r.payload.assertion
        for r in current
        if isinstance(r.payload, AssertionPayload)
        and r.payload.assertion.assertion_id == asset.payload.asset.assertion_ids[0]
    )
    service = ConcreteKnowledgeProductionService(  # type: ignore[no-untyped-call]
        store=store, runtime=_runtime(root), embeddings=_Embedding(), now=lambda: NOW
    )
    try:
        await service.start_index_build(actor_id=CURATOR, idempotency_key="build-1")
        ready = await _wait_until_ready(service)
        assert ready.state == "ready", ready.failure_code
        await service.activate_index(
            build_id=ready.build_id, actor_id=CURATOR, expected_etag=ready.etag
        )
        envelope = build_prompt_envelope(
            prompt_id="original",
            role=PromptRole.ORIGINAL,
            raw_content="identity:Hầu đồng",
            declared_format=PromptFormat.TAGS,
        )
        ledger = annotated_model_ledger(envelope)
        request = RetrievalRequest(
            requirementId=ledger.requirements[0].id,
            query="Hầu đồng",
            language="vi",
            domain="other",
            limit=5,
            ledger=ledger,
            applicabilityContext=RequirementApplicabilityContext(
                domain=KnowledgeDomain.OTHER,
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
        assert [c.binding.decision for c in result.candidates] == [BindingDecision.ACCEPTED]
        freeze = BundleFreezeRequest(
            mapping_version="curator-mapping-v1",
            retrieval_result=result,
            selected_record_ids=(result.candidates[0].record_id,),
            retrieval_request=request,
            ledger=ledger,
        )
        return await service.freeze_bundle(freeze, actor_id=CURATOR, idempotency_key="freeze-1")
    finally:
        await service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("uses", "in_editor", "in_cloud_verifier"),
    [
        (["text_index", "editor_reference", "local_vlm", "cloud_vlm"], True, True),
        (["text_index", "local_vlm"], False, False),
    ],
)
async def test_curator_freeze_projects_a_class_record_only_into_its_permitted_uses(
    project_root: Path,
    curator_project: Path,
    uses: list[str],
    in_editor: bool,
    in_cloud_verifier: bool,
) -> None:
    _set_class_uses(curator_project, uses)
    _grant_cloud_use(curator_project)
    asset_id = await asyncio.to_thread(_import_and_approve_hau_dong, project_root, curator_project)

    bundle = await _freeze_hau_dong(curator_project, asset_id)

    assert [e.reference_asset_id for e in bundle.verifier_projection] == [asset_id]
    assert bool(bundle.editor_projection) is in_editor
    # The import is opted in with cloud_use granted (decision 498): the cloud verifier
    # holds the record exactly when the class permits cloud_vlm; the cloud editor needs its own
    # cloud_editor_reference use, which neither case lists.
    assert bool(bundle.cloud_verifier_projection) is in_cloud_verifier
    assert bundle.cloud_editor_projection == ()


@pytest.mark.asyncio
async def test_index_status_reports_the_class_records_left_out_and_keeps_it_on_restart(
    project_root: Path, curator_project: Path
) -> None:
    # F5: the class grants no text_index, so the build indexes Corgi only and says why.
    _set_class_uses(curator_project, ["local_vlm"])
    await asyncio.to_thread(_import_and_approve_corgi, curator_project)
    source = _infor_source(project_root, curator_project)
    # Images of their own, so the infor assets are not the Corgi import's assets.
    (source / "banh_bot_loc" / "a.png").write_bytes(png_bytes((0, 0, 250)))
    (source / "hau_dong" / "c.png").write_bytes(png_bytes((250, 250, 0)))
    assert await asyncio.to_thread(_import_infor, curator_project, source) == EXIT_OK
    group = _group_of(curator_project, "Hầu đồng")
    decided = await asyncio.to_thread(
        _cli, curator_project, "decide", "--curator", CURATOR, "--group", group, "--approve"
    )
    assert decided == 0

    def service() -> ConcreteKnowledgeProductionService:
        return ConcreteKnowledgeProductionService(  # type: ignore[no-untyped-call]
            store=_store(curator_project),
            runtime=_runtime(curator_project),
            embeddings=_Embedding(),
            now=lambda: NOW,
        )

    first = service()
    try:
        await first.start_index_build(actor_id=CURATOR, idempotency_key="build-1")
        ready = await _wait_until_ready(first)
        assert (ready.state, ready.indexed_records, ready.skipped_rights_class) == ("ready", 1, 1)
        activated = await first.activate_index(
            build_id=ready.build_id, actor_id=CURATOR, expected_etag=ready.etag
        )
        assert activated.skipped_rights_class == 1
    finally:
        await first.close()
    restarted = service()
    try:
        status = await restarted.get_index_status()
    finally:
        await restarted.close()
    assert (status.indexed_records, status.skipped_rights_class) == (1, 1)
    assert status.model_dump(by_alias=True)["skippedRightsClass"] == 1


@pytest.mark.asyncio
async def test_curator_freeze_refuses_a_class_record_without_the_local_verifier(
    project_root: Path, curator_project: Path
) -> None:
    _set_class_uses(curator_project, ["text_index", "editor_reference", "cloud_vlm"])
    asset_id = await asyncio.to_thread(_import_and_approve_hau_dong, project_root, curator_project)

    with pytest.raises(KnowledgeApiError) as refused:
        await _freeze_hau_dong(curator_project, asset_id)

    assert (refused.value.status_code, refused.value.code) == (
        422,
        "bundle_selection_rights_class",
    )
    assert refused.value.message.startswith("1 selected record(s)")
    assert not list((curator_project / "data").rglob("bundle-*.json"))
