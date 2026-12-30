"""Regression coverage for approval reports across SQLite commit boundaries."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction import knowledge_curator_cli as cli
from image_correction import knowledge_curator_prescreen as screen
from image_correction.knowledge_contracts import (
    AuditAction,
    ConceptPayload,
    KnowledgeRecord,
    ReviewState,
)
from image_correction.knowledge_curator_import import PROFILE_SECTION
from image_correction.knowledge_curator_review import decide_records_batched
from image_correction.knowledge_store import (
    KnowledgeStore,
    KnowledgeStoreError,
    _CuratorAuthorization,
)
from tests.knowledge_curator_support import import_profile_payload, png_bytes
from tests.unit.test_knowledge_curator_manifest import (
    CURATOR,
    RIGHTS,
    ConsoleDouble,
    VaultDouble,
    _seed_decisions,
    source_at,
)
from tests.unit.test_knowledge_curator_manifest import scratch_store as manifest_store_fixture

scratch_store = manifest_store_fixture


def _configured_cli(
    project_tmp: Path, fixture: Any, monkeypatch: pytest.MonkeyPatch
) -> tuple[list[str], Path]:
    store, runtime, profile = fixture
    configs = project_tmp / "configs"
    configs.mkdir()
    curator = configs / "curator.yaml"
    curator.write_text(
        yaml.safe_dump({PROFILE_SECTION: import_profile_payload(profile, mode="json")}),
        encoding="utf-8",
    )
    (configs / "runtime.yaml").write_text("owned runtime profile", encoding="utf-8")
    monkeypatch.setattr(cli, "_runtime", lambda *_args, **_kw: (runtime, store))
    monkeypatch.setattr(cli, "_vault", lambda *_: VaultDouble())
    flags = [
        "--project-root",
        str(project_tmp),
        "--config",
        "configs/runtime.yaml",
        "--profile",
        "configs/curator.yaml",
    ]
    return flags, curator


@pytest.mark.parametrize("drift", ["profile", "head", "interrupt", "post_commit", "store_error"])
def test_decision_reports_durable_prefix(
    scratch_store: Any,
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    drift: str,
) -> None:
    original = _seed_decisions(scratch_store, project_root, project_tmp / "inputs")
    store, _, profile = scratch_store
    other = KnowledgeStore(project_root, store.database_path, store.blob_root, store._limits)
    flags, curator = _configured_cli(project_tmp, scratch_store, monkeypatch)
    flags += ["decide", "--all-pending", "--approve", "--curator", CURATOR]
    write = store.create_versions
    committed: list[KnowledgeRecord] = []

    def write_then_drift(*args: Any, **kwargs: Any) -> Any:
        if len(committed) == 2 and drift == "interrupt":
            raise KeyboardInterrupt
        if len(committed) == 2 and drift == "store_error":
            raise KnowledgeStoreError("owned write failure")
        result = write(*args, **kwargs)
        committed.extend(result.records)
        if len(committed) == 2:
            if drift == "profile":
                with curator.open("ab") as handle:
                    handle.write(b"\n# changed after first commit\n")
            elif drift == "head":
                ids = {record.record_id for record in committed}
                prior = next(record for record in original if record.record_id not in ids)
                revised = type(prior).model_validate(
                    {
                        **prior.model_dump(mode="python"),
                        "version_id": "later-head-from-other-writer",
                        "revision_of": prior.version_id,
                        "revision_number": prior.revision_number + 1,
                    }
                )
                other.create_version(
                    revised,
                    actor_id=profile.importer_id,
                    idempotency_key="second-chunk-other-writer",
                    expected_version_id=prior.version_id,
                )
            elif drift == "post_commit":
                raise KeyboardInterrupt
        return result

    monkeypatch.setattr(store, "create_versions", write_then_drift)
    console = ConsoleDouble()
    assert cli._main([*flags, "--preview"], console=console) == 0
    shown = json.loads(capsys.readouterr().out)
    code = cli._main([*flags, "--expect-preview-id", shown["preview_id"]], console=console)
    output = capsys.readouterr()
    assert len(committed) == 2
    assert len(console.prompts) == 1
    assert sum(row.review.state is ReviewState.APPROVED for row in store.list_current(100)) == 2
    assert (
        sum(
            row.action is AuditAction.REVISE and row.actor_id == CURATOR
            for row in store.list_audit_events(100)
        )
        == 2
    )
    assert (code, bool(output.out)) == (3, True)
    report = json.loads(output.out)
    assert report["status"] == "partial"
    assert [(row["record_id"], row["version_id"]) for row in report["results"]] == [
        (row.record_id, row.version_id) for row in committed
    ]
    assert report["refusal"]["chunk_index"] == 1
    assert (
        report["refusal"]["type"]
        == {
            "profile": "CuratorPreviewError",
            "head": "KnowledgeAuthorizationChangedError",
            "interrupt": "KeyboardInterrupt",
            "post_commit": "KeyboardInterrupt",
            "store_error": "KnowledgeStoreError",
        }[drift]
    )


@pytest.mark.parametrize(
    ("attach", "fault"),
    [
        (False, "interrupt"),
        (True, "post_commit"),
        (True, "profile"),
        (False, "screen_profile"),
        (False, "head"),
        (False, "bytes"),
        (True, "directory"),
        (False, "report"),
    ],
)
def test_manifest_reports_commits_or_uses_its_sealed_inputs(
    scratch_store: Any,
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    attach: bool,
    fault: str,
) -> None:
    store, runtime, profile = scratch_store
    selectors: list[str] = []
    prior: tuple[KnowledgeRecord, ...] = ()
    if attach:
        prior = _seed_decisions(scratch_store, project_root, project_tmp / "known")
        decide_records_batched(
            store,
            prior,
            curator_id=CURATOR,
            approve=True,
            reason="fixture approval",
            batch_size=2,
            api_settings=runtime.api,
        )
        concept = next(row for row in prior if isinstance(row.payload, ConceptPayload))
        selectors.extend(["--attach", f"Bánh_Bột_Lọc={concept.record_id}"])
    source = source_at(project_tmp / "source", seed=70)
    if fault == "screen_profile":
        profile = profile.model_copy(
            update={
                "vlm_prescreen_enabled": True,
                "vlm_prescreen_profile": "configs/screen.yaml",
                "vlm_prescreen_stage": "planner",
                "vlm_prescreen_max_images": 2,
            }
        )
        monkeypatch.setattr(screen, "screen_prepared_folder", lambda *a, **k: {"status": "clear"})
    flags, configured = _configured_cli(project_tmp, (store, runtime, profile), monkeypatch)
    screen_config = configured.with_name("screen.yaml")
    screen_config.write_text("owned screen profile", encoding="utf-8")
    selectors.extend(["--source", str(source), "--rights-class", RIGHTS])
    console = ConsoleDouble()
    assert cli._main([*flags, "plan-folder-manifest", *selectors], console=console) == 0
    plan = json.loads(capsys.readouterr().out)
    manifest_id = plan["manifest_id"]
    assert (
        cli._main(
            [
                *flags,
                "approve-folder-manifest",
                *selectors,
                "--expect-manifest-id",
                manifest_id,
                "--curator",
                CURATOR,
            ],
            console=console,
        )
        == 0
    )
    capsys.readouterr()

    write = store.import_validated
    committed: list[KnowledgeRecord] = []
    concurrent: list[KnowledgeRecord] = []

    def write_then_change(*args: Any, **kwargs: Any) -> Any:
        if committed and fault == "interrupt":
            raise KeyboardInterrupt
        result = write(*args, **kwargs)
        first = not committed
        committed.extend(result.records)
        if first and fault == "post_commit":
            raise KeyboardInterrupt
        if first and fault in {"profile", "screen_profile"}:
            selected_profile = configured if fault == "profile" else screen_config
            with selected_profile.open("ab") as handle:
                handle.write(b"\n# after first commit\n")
        if first and fault == "head":
            other = KnowledgeStore(
                project_root, store.database_path, store.blob_root, store._limits
            )
            current = next(row for row in result.records if isinstance(row.payload, ConceptPayload))
            revised = type(current).model_validate(
                {
                    **current.model_dump(mode="python"),
                    "version_id": "concurrent-manifest-head",
                    "revision_of": current.version_id,
                    "revision_number": current.revision_number + 1,
                }
            )
            other.create_version(
                revised,
                actor_id=CURATOR,
                idempotency_key="other-manifest-writer",
                expected_version_id=current.version_id,
            )
            concurrent.append(revised)
        if first and fault == "bytes":
            (source / "Bánh_Bột_Lọc" / "1.png").write_bytes(png_bytes((3, 5, 7)))
        if first and fault == "directory":
            source.rename(source.with_name("moved-source"))
        return result

    monkeypatch.setattr(store, "import_validated", write_then_change)
    flags += ["import-approved-folder", *selectors, "--manifest-id", manifest_id]
    if fault == "report":
        flags += ["--report", str(source)]
    code = cli._main(flags, console=console)
    output = capsys.readouterr()
    if fault in {"bytes", "directory", "report"}:
        assert code == 0
        assert len(committed) == plan["manifest"]["record_count"]
    else:
        assert code == cli.EXIT_PARTIAL
    report = json.loads(output.out)
    assert len(console.prompts) == 1
    assert report["records_created"] == len(committed)
    assert {row["version_id"] for row in report["results"] if row["status"] == "ok"} == {
        row.version_id for row in committed
    }
    assert len(store.list_current(100)) == len(committed) + len(prior)
    assert all(store.get_version(record.version_id) == record for record in committed)
    if code == cli.EXIT_PARTIAL:
        assert report["status"] == "partial"
        assert report["refusal"]["chunk_index"] == 1
        assert (
            report["refusal"]["type"]
            == {
                "interrupt": "KeyboardInterrupt",
                "post_commit": "KeyboardInterrupt",
                "head": "KnowledgeAuthorizationChangedError",
                "profile": "CuratorPreviewError",
                "screen_profile": "CuratorPreviewError",
            }[fault]
        )
        if concurrent:
            assert concurrent[0].version_id not in {row["version_id"] for row in report["results"]}
    else:
        assert "refusal" not in report
    if fault == "report":
        assert "report destination unavailable" in output.err


@pytest.mark.parametrize(
    "fault", ["screen_failure", "worker_teardown", "grant_post_commit", "flagged_confirmed"]
)
def test_manifest_confirmation_reports_whether_the_grant_committed(
    scratch_store: Any,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fault: str,
) -> None:
    store, runtime, profile = scratch_store
    if fault != "grant_post_commit":
        profile = profile.model_copy(
            update={
                "vlm_prescreen_enabled": True,
                "vlm_prescreen_profile": "configs/screen.yaml",
                "vlm_prescreen_stage": "planner",
                "vlm_prescreen_max_images": 2,
            }
        )
        monkeypatch.setattr(
            screen,
            "screen_prepared_folder",
            lambda *a, **k: {
                "status": "flagged" if fault == "flagged_confirmed" else "hold",
                "reason": fault,
            },
        )
    flags, curator = _configured_cli(project_tmp, (store, runtime, profile), monkeypatch)
    curator.with_name("screen.yaml").write_text("owned screen profile", encoding="utf-8")
    source = source_at(project_tmp / "source", images=1)
    selectors = ["--source", str(source), "--rights-class", RIGHTS]
    console = ConsoleDouble()
    expecting_grant = fault in {"grant_post_commit", "flagged_confirmed"}
    assert cli._main([*flags, "plan-folder-manifest", *selectors], console=console) == (
        0 if expecting_grant else cli.EXIT_REFUSED
    )
    plan = json.loads(capsys.readouterr().out)
    manifest_id = plan["manifest_id"]
    if fault == "grant_post_commit":

        def interrupt_after_grant(*_args: Any, **_kwargs: Any) -> None:
            raise KeyboardInterrupt

        monkeypatch.setattr(_CuratorAuthorization, "committed", interrupt_after_grant)
    command = [
        *flags,
        "approve-folder-manifest",
        *selectors,
        "--expect-manifest-id",
        manifest_id,
        "--curator",
        CURATOR,
    ]
    if fault == "flagged_confirmed":
        command.append("--acknowledge-flags")
    code = cli._main(command, console=console)
    output = capsys.readouterr()
    report = json.loads(output.out)
    assert report["results"] == []
    assert not store.list_current(100)
    grant = store.manifest_approval(manifest_id, max_bytes=profile.manifest_max_bytes)
    if expecting_grant:
        assert (code, report["status"], len(console.prompts)) == (0, "approved", 1)
        assert grant is not None and grant.curator_id == report["curator"]
        assert [row.action for row in store.list_audit_events(100)] == [
            AuditAction.MANIFEST_APPROVE
        ]
        if fault == "flagged_confirmed":
            assert json.loads(output.err)["prescreen"]["status"] == "flagged"
    else:
        assert (code, report["status"], len(console.prompts)) == (cli.EXIT_REFUSED, "held", 0)
        assert report["prescreen"]["reason"] == fault
        assert report["refusal"]["type"] == "CuratorPreviewError"
        assert report["refusal"]["chunk_index"] is None
        assert grant is None and not store.list_audit_events(100)
