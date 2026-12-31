"""Curator approval, exact inventory binding and non-attesting screening."""

from __future__ import annotations

import importlib
import json
import sqlite3
from base64 import b64decode
from collections.abc import Sequence
from contextlib import closing, contextmanager
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from threading import Barrier, Lock
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import knowledge_curator_cli as cli
from image_correction import knowledge_curator_prescreen as prescreen
from image_correction import knowledge_store as storage
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.knowledge_api import ReviewDecisionBody, reviewed_revision
from image_correction.knowledge_contracts import (
    AssertionPayload,
    AssetPayload,
    AuditAction,
    ConceptPayload,
    KnowledgeRecord,
    ProvenanceActivityPayload,
    ReviewState,
    knowledge_payload_sha256,
)
from image_correction.knowledge_curator_import import (
    CuratorImportError,
    CuratorImportProfile,
    CuratorPreviewError,
)
from image_correction.knowledge_curator_manifest import (
    DECLARED_MANIFEST_SCHEMA,
    MANIFEST_SCHEMA,
    canonical_folder_manifest,
    execute_folder_manifest,
    prepare_folder_manifest,
    read_folder_approval,
)
from image_correction.knowledge_curator_pin import CuratorPinError
from image_correction.knowledge_curator_prescreen import parse_screen_reply
from image_correction.knowledge_curator_review import CuratorIdentityError, decide_records_batched
from image_correction.knowledge_import import ValidatedKnowledgeImport
from image_correction.knowledge_infor_import import plan_infor_import
from image_correction.knowledge_runtime import (
    KnowledgeRuntimeSettings,
    assemble_knowledge_runtime_settings,
)
from image_correction.knowledge_store import KnowledgeStore, KnowledgeStoreError
from tests.knowledge_curator_support import (
    example_profile,
    import_profile_payload,
    link_directory,
    make_store,
    png_bytes,
    remove_link,
)
from tests.support.embedding_service_profile import managed_knowledge_dev_payload
from tests.unit.test_knowledge_infor_import import declared_profile, write_declared_folder

CURATOR = "local-curator"
RIGHTS = "rnd_noncommercial"


def test_exact_repeat_is_listed_in_the_review_and_bound_to_the_pin(
    declared_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store, _, legacy = declared_store
    profile = declared_profile(legacy)
    source = project_tmp / "source"
    folder = write_declared_folder(source, "a", "Áo dài", "Clothing.", (1,))
    image = (folder / "1.png").read_bytes()
    duplicate = folder / "0.png"
    duplicate.write_bytes(image)
    args = ("--source", str(source), "--rights-class", RIGHTS)
    console = ConsoleDouble()
    assert cli_run(project_root, profile, console, "plan-folder-manifest", *args) == cli.EXIT_OK
    preview = json.loads(capsys.readouterr().out)
    manifest = preview["manifest"]
    assert manifest["skipped_duplicates"] == [
        {"path": "a/1.png", "retained_path": "a/0.png", "sha256": sha256(image).hexdigest()}
    ]
    assert [picture["path"] for picture in manifest["pictures"]] == ["a/0.png"]
    assert {item["path"] for item in manifest["files"]} == {"a/0.png", "a/1.png", "a/infor.txt"}
    assert canonical_folder_manifest(manifest)[0] == preview["manifest_id"]
    assert (
        canonical_folder_manifest({**manifest, "skipped_duplicates": []})[0]
        != preview["manifest_id"]
    )
    (folder / "1.png").rename(folder / "2.png")
    with pytest.raises(CuratorPreviewError, match="reviewed manifest id"):
        cli_run(
            project_root,
            profile,
            console,
            "approve-folder-manifest",
            *args,
            "--curator",
            CURATOR,
            "--expect-manifest-id",
            preview["manifest_id"],
        )
    assert not store.list_current(100) and not console.prompts
    (folder / "2.png").rename(folder / "1.png")
    assert (
        cli_run(
            project_root,
            profile,
            console,
            "approve-folder-manifest",
            *args,
            "--curator",
            CURATOR,
            "--expect-manifest-id",
            preview["manifest_id"],
        )
        == cli.EXIT_OK
    )
    approved = json.loads(capsys.readouterr().out)
    assert approved["manifest"]["skipped_duplicates"] == manifest["skipped_duplicates"]
    assert (
        cli_run(
            project_root,
            profile,
            console,
            "import-approved-folder",
            *args,
            "--manifest-id",
            preview["manifest_id"],
        )
        == cli.EXIT_OK
    )
    assert json.loads(capsys.readouterr().out)["status"] == "imported"
    assets = [
        row.payload for row in store.list_current(100) if isinstance(row.payload, AssetPayload)
    ]
    assert [asset.asset.sha256 for asset in assets] == [sha256(image).hexdigest()]


def test_declared_repeat_across_folders_names_both_files_in_manifest_refusal(
    declared_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
) -> None:
    _, _, legacy = declared_store
    source = project_tmp / "source"
    write_declared_folder(source, "a", "Áo dài", "Clothing.", (1,))
    right = write_declared_folder(source, "b", "Nón quai thao", "Headwear.", (1,))
    (right / "1.png").rename(right / "copy.png")
    with pytest.raises(CuratorImportError, match=r"duplicate_image_bytes.*a/1\.png.*b/copy\.png"):
        cli_run(
            project_root,
            declared_profile(legacy),
            ConsoleDouble(),
            "plan-folder-manifest",
            "--source",
            str(source),
            "--rights-class",
            RIGHTS,
        )


@pytest.fixture
def scratch_store(
    project_root: Path, project_tmp: Path
) -> tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile]:
    store = make_store(project_root, project_tmp, max_records_per_transaction=9)
    config = RuntimeSettings.model_validate(managed_knowledge_dev_payload(project_root))
    runtime = assemble_knowledge_runtime_settings(resolve_runtime_settings(config, project_root))
    runtime = replace(
        runtime,
        database_path=store.database_path,
        blob_root=store.blob_root,
        store_limits=store._limits,
        api=runtime.api.model_copy(update={"record_scan_limit": store._limits.max_read_records}),
    )
    profile = example_profile(
        project_root,
        concept_labels=None,
        staging_dir=str(project_tmp / "staging"),
        decision_batch_size=2,
    )
    return store, runtime, profile


def source_at(
    parent: Path,
    *,
    topic: str = "Bánh_Bột_Lọc",
    description: str = "Initial description.",
    seed: int = 0,
    images: int = 2,
) -> Path:
    folder = parent / topic
    folder.mkdir(parents=True)
    (folder / "infor.txt").write_text(f"{topic}\n{description}\n", encoding="utf-8")
    for index in range(images):
        (folder / f"{index}.png").write_bytes(png_bytes((seed + index, 10, 20)))
    return parent


class ConsoleDouble:
    def __init__(self, interactive: bool = True) -> None:
        self.interactive = interactive
        self.prompts: list[str] = []

    def is_interactive(self) -> bool:
        return self.interactive

    def read_secret(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return "owned test factor"


class VaultDouble:
    def __init__(self, refuse: bool = False) -> None:
        self.refuse = refuse

    def verify(self, console: ConsoleDouble, *, curator_id: str, action: str) -> None:
        assert curator_id == CURATOR
        console.read_secret(action)
        if self.refuse:
            raise CuratorPinError("owned test factor refused")


def cli_run(root: Path, profile: CuratorImportProfile, console: ConsoleDouble, *args: str) -> int:
    return cli._run_folder_manifest(
        cli._parser().parse_args(["--config", "injected", "--profile", "injected", *args]),
        root,
        profile,
        console,
        None,
    )


def test_model_descriptions_are_reviewed_before_pin_and_imported(
    declared_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from image_correction import (
        knowledge_curator_manifest,
        knowledge_store_description_stage,
        knowledge_store_description_vectors,
        resources,
    )
    from image_correction.config import load_service_settings
    from image_correction.image_vector_cache import ImageVectorSettings
    from image_correction.knowledge_runtime import assemble_embedding_service_settings
    from image_correction.knowledge_store_description_lanes import description_transport_reply_limit
    from image_correction.managed_embeddings import (
        ManagedEmbeddingBackendFactory,
        ManagedEmbeddingBackendResult,
        ManagedEmbeddingSettings,
    )
    from image_correction.rights_classes import RightsClassUse
    from image_correction.vlm_backends import bound_backend
    from tests.support.precision import precision_backends
    from tests.unit.test_knowledge_store_description import (
        SELECTION,
        SenderDouble,
        reply,
        settings,
    )
    from tests.unit.test_managed_embeddings import settings as embedding_settings

    store, runtime, legacy = declared_store
    path = project_tmp / "description-replies"
    path.mkdir()
    config = settings(path, vlm_profile="configs/sealed-vlm.yaml")
    payload = import_profile_payload(legacy)
    description_policy = config.model_dump()
    payload["infor_import"]["declared_names"] = {
        "separator": "|",
        "visibility_mode": "trust_declaration",
        "description_mode": "model_describe",
        "description_order": "single_name_folder_first",
        "description": description_policy,
    }
    vector_directory = project_tmp / "vectors"
    vector_settings = ImageVectorSettings(
        max_new_images_per_build=2,
        image_max_soft_tokens=256,
        max_image_bytes=1024,
        max_image_pixels=1024,
        allowed_media_types=("image/png",),
        cache_directory=str(vector_directory),
    )
    embedding_profile = "configs/services/embedding-qwen3-vl.example.yaml"
    embedding_payload = yaml.safe_load((project_root / embedding_profile).read_bytes())
    engine_payload = embedding_payload["embedding"]["engine"]
    lease_directory = project_tmp / "gpu-leases"
    relative_lease_directory = lease_directory.relative_to(project_root)
    engine_payload["gpu_lease"]["lease_directory"] = relative_lease_directory.as_posix()
    engine_payload.update(
        allow_tf32=True,
        dimensions=64,
        image_max_soft_tokens=vector_settings.image_max_soft_tokens,
    )
    engine, _ = assemble_embedding_service_settings(
        load_service_settings(
            embedding_profile,
            project_root,
            "embedding",
            encoded=yaml.safe_dump(embedding_payload).encode(),
        )
    )
    rights = runtime.retrieval.rights_class_uses
    runtime = replace(
        runtime,
        image_vectors=vector_settings,
        reference_selection=SELECTION,
        managed_embedding=engine,
        external_embedding=None,
        retrieval=runtime.retrieval.model_copy(
            update={
                "rights_class_uses": {
                    **rights,
                    RIGHTS: rights[RIGHTS] | {RightsClassUse.IMAGE_INDEX},
                }
            }
        ),
    )
    source = project_tmp / "source"
    folder = write_declared_folder(source, "a", "Áo dài | Khăn vấn", "Curated context.", (10, 11))

    vlm = managed_knowledge_dev_payload(project_root)
    vlm["vlm_role_backends"]["store_description"] = vlm["vlm_role_backends"]["edit_planner"]
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(vlm), project_root)
    backend = bound_backend(resolved.settings, "store_description")
    assert backend is not None and backend.provider == "local"
    description_model = backend.model_id
    transport_limit = description_transport_reply_limit(resolved, backend)
    description_policy["max_reply_bytes"] = transport_limit
    profile = CuratorImportProfile.model_validate(payload)

    class LocalSenderDouble(SenderDouble):
        def send(self, call: Any, call_id: str, sources: Any) -> Any:
            captured = super().send(call, call_id, sources)
            result = json.loads(captured.content)
            assert result == reply(call)
            result["items"][-1]["description"] = None
            content = json.dumps(result)
            return captured.model_copy(
                update={
                    "provider": "local",
                    "model": description_model,
                    "content": content,
                    "reply_sha256": sha256(content.encode()).hexdigest(),
                }
            )

    sender = LocalSenderDouble()
    accessed_profiles = []

    def read_config(root: Path, name: str) -> bytes:
        assert root == project_root
        accessed_profiles.append(name)
        if name == embedding_profile:
            encoded: str = yaml.safe_dump(embedding_payload)
            return encoded.encode()
        return name.encode()

    monkeypatch.setattr(knowledge_curator_manifest, "read_curator_config", read_config)
    monkeypatch.setattr(cli, "read_curator_config", read_config)
    vectors = knowledge_store_description_vectors
    monkeypatch.setattr(vectors, "read_curator_config", read_config)
    torch_double = ModuleType("torch")
    vars(torch_double).update(
        backends=precision_backends(), get_float32_matmul_precision=lambda: "highest"
    )
    monkeypatch.setattr(resources, "_TF32_OWNER", None)
    monkeypatch.setattr(resources, "_TF32_STARTED", False)
    monkeypatch.setattr(resources, "_TF32_POISONED", False)
    monkeypatch.setattr(resources, "_TF32_LEASES", set())
    monkeypatch.delenv("NVIDIA_TF32_OVERRIDE", raising=False)
    monkeypatch.delenv("TORCH_ALLOW_TF32_CUBLAS_OVERRIDE", raising=False)
    real_import_module = importlib.import_module
    torch_imports: list[str] = []

    def import_module(name: str, package: str | None = None) -> ModuleType:
        if name == "torch":
            torch_imports.append(name)
            return torch_double
        return real_import_module(name, package)

    monkeypatch.setattr(importlib, "import_module", import_module)
    embedded: list[str] = []
    closed: list[str] = []

    class EmbeddingBackendDouble:
        async def encode(
            self, input_texts: Sequence[str], *, instruction: str | None
        ) -> ManagedEmbeddingBackendResult:
            pytest.fail("description vector fill must use the image role")

        async def encode_role(self, inputs: Any, *, role: str) -> ManagedEmbeddingBackendResult:
            assert role == "image"
            embedded.extend(image.sha256 for image in inputs)
            return ManagedEmbeddingBackendResult(
                vectors=tuple(
                    (1.0, float(int(image.sha256[-1], 16)), 0.5) + (0.0,) * (engine.dimensions - 3)
                    for image in inputs
                ),
                token_counts=tuple(1 for _ in inputs),
            )

        async def aclose(self) -> None:
            closed.append(engine.device_ids[0])

    async def backend_factory(
        settings: ManagedEmbeddingSettings, *, device_id: str
    ) -> EmbeddingBackendDouble:
        assert settings == engine and device_id == engine.device_ids[0]
        assert len(list(lease_directory.glob("protocol-v4-*"))) == 1
        return EmbeddingBackendDouble()

    def build_backend(settings: ManagedEmbeddingSettings) -> ManagedEmbeddingBackendFactory:
        assert settings == engine
        assert torch_imports == ["torch"], "precision startup must precede backend construction"
        owner = resources.torch_precision_ownership(torch_double, True)
        assert owner["entrypoint"] == "cli"
        assert vars(torch_double)["backends"].cudnn.conv.fp32_precision == "tf32"
        return backend_factory

    monkeypatch.setattr(vectors, "_backend", build_backend)
    monkeypatch.setattr(
        knowledge_store_description_stage, "load_service_settings", lambda *a, **k: resolved
    )
    monkeypatch.setattr(
        knowledge_store_description_stage, "open_description_sender", lambda *a: sender.open()
    )
    monkeypatch.setattr(cli, "_runtime", lambda *a, **k: (runtime, store))
    console = ConsoleDouble()

    def command_args(name: str, *options: str) -> list[str]:
        return [
            "--project-root",
            str(project_root),
            "--config",
            "config",
            "--profile",
            "profile",
            name,
            "--source",
            str(source),
            "--rights-class",
            RIGHTS,
            *options,
        ]

    def command(name: str, *options: str) -> int:
        args = cli._parser().parse_args(command_args(name, *options))
        args._profile_inputs = {
            name: sha256(name.encode()).hexdigest() for name in ("config", "profile")
        }
        return cli._run_folder_manifest(args, project_root, profile, console, None)

    with pytest.raises(CuratorImportError, match="missing 2 picture vectors"):
        command("plan-folder-descriptions")
    fill_args = ("fill-folder-description-vectors", "--embedding-profile", embedding_profile)
    assert not torch_imports and resources.current_precision_ownership() is None
    with monkeypatch.context() as patch:
        patch.setattr(
            vectors,
            "assemble_embedding_service_settings",
            lambda *a: (embedding_settings(project_tmp), None),
        )
        with pytest.raises(CuratorImportError, match="requires a supported local image embedding"):
            command(*fill_args)
    complete_runtime = runtime
    runtime = replace(
        runtime, image_vectors=vector_settings.model_copy(update={"max_new_images_per_build": 1})
    )
    with pytest.raises(CuratorImportError, match="max_new_images_per_build=1 is below 2"):
        command(*fill_args)
    runtime = complete_runtime
    monkeypatch.setattr(cli, "load_import_profile", lambda *a, **k: profile)
    with monkeypatch.context() as patch:
        patch.delitem(engine_payload, "allow_tf32")
        assert cli.main(command_args(*fill_args)) == cli.EXIT_REFUSED
        assert "configuration did not pass validation" in capsys.readouterr().err
    with monkeypatch.context() as patch:
        patch.setenv("NVIDIA_TF32_OVERRIDE", "0")
        assert cli.main(command_args(*fill_args)) == cli.EXIT_REFUSED
        output = capsys.readouterr()
        assert not output.out
        assert output.err == (
            "refused: CuratorImportError: vector fill refused: unsupported_precision_baseline\n"
        )
    assert not torch_imports and resources.current_precision_ownership() is None
    assert not embedded and not closed and not lease_directory.exists()
    assert cli.main(command_args(*fill_args)) == cli.EXIT_OK
    fill = json.loads(capsys.readouterr().out)
    assert fill["devices"] == list(engine.device_ids) and fill["embedded"] == fill["pictures"] == 2
    assert len(embedded) == 2 and closed == list(engine.device_ids) and not store.list_current(100)
    assert not list(lease_directory.glob("protocol-v4-*"))
    assert cli.main(command_args(*fill_args)) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["embedded"] == 0
    assert len(embedded) == 2 and closed == list(engine.device_ids)
    assert torch_imports == ["torch"]
    description_policy["vector_binding_sha256"] = fill["vector_binding_sha256"]
    profile = CuratorImportProfile.model_validate(payload)
    complete_profile = profile
    description_policy["max_reply_bytes"] = transport_limit - 1
    profile = CuratorImportProfile.model_validate(payload)
    with pytest.raises(CuratorImportError, match=f"{transport_limit}-byte VLM response envelope"):
        command("plan-folder-descriptions")
    profile = complete_profile
    assert command("plan-folder-descriptions") == cli.EXIT_OK
    plan_report = json.loads(capsys.readouterr().out)
    schedule = plan_report["description_schedule"]
    peak = schedule["manifest_bytes_upper_bound"]
    roomy = profile
    profile = profile.model_copy(update={"manifest_max_bytes": peak - 1})
    with pytest.raises(
        CuratorImportError, match=f"manifest_max_bytes={peak - 1} needs {peak} document bytes"
    ):
        command("plan-folder-descriptions")
    profile = roomy
    assert schedule["budget"]["planned_calls"] == 1
    assert schedule["budget"]["maximum_usd"] == "0"
    assert not sender.sent and not console.prompts
    assert config.vlm_profile in accessed_profiles
    assert not store.list_current(100)

    info = folder / "infor.txt"
    original = info.read_bytes()
    info.write_bytes(original + b"\nChanged context.\n")
    with pytest.raises(CuratorImportError, match="approved description schedule"):
        command(
            "run-folder-descriptions", "--approved-schedule-sha256", schedule["schedule_sha256"]
        )
    assert not sender.sent
    info.write_bytes(original)

    assert (
        command(
            "run-folder-descriptions", "--approved-schedule-sha256", schedule["schedule_sha256"]
        )
        == cli.EXIT_OK
    )
    review = json.loads(capsys.readouterr().out)
    assert review["description_schedule"] == schedule
    assert review["manifest"]["description_state"] == "complete"
    assert len(review["manifest"]["description_evidence"]) == 1
    topic_descriptions = [row["description"] for row in review["manifest"]["topics"]]
    assert sum(value is None for value in topic_descriptions) == 1
    assert any(value and "A visual description" in value for value in topic_descriptions)
    assert len(sender.sent) == 1 and not console.prompts
    assert not store.list_current(100)

    assert (
        command(
            "approve-folder-manifest",
            "--curator",
            CURATOR,
            "--expect-manifest-id",
            review["manifest_id"],
        )
        == cli.EXIT_OK
    )
    assert command("import-approved-folder", "--manifest-id", review["manifest_id"]) == cli.EXIT_OK
    assert len(sender.sent) == 1 and console.prompts
    descriptions = [
        row.payload.concept.description
        for row in store.list_current(100)
        if isinstance(row.payload, ConceptPayload)
    ]
    assert len(descriptions) == 2 and set(descriptions) == set(topic_descriptions)
    assert torch_imports == ["torch"]


@pytest.fixture
def declared_store(
    scratch_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile]:
    _, runtime, legacy = scratch_store
    folder = project_tmp / "declared-store"
    folder.mkdir()
    store = make_store(project_root, folder, max_records_per_transaction=12)
    runtime = replace(
        runtime,
        database_path=store.database_path,
        blob_root=store.blob_root,
        store_limits=store._limits,
    )
    monkeypatch.setattr(cli, "_runtime", lambda *_args, **_kwargs: (runtime, store))
    monkeypatch.setattr(cli, "_vault", lambda *_args: VaultDouble())
    return store, runtime, legacy


def test_v3_preview_pin_import_and_replay_exact_graph(
    declared_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store, _, legacy = declared_store
    profile = declared_profile(legacy, settings={"separator": "|"})
    source = project_tmp / "source"
    write_declared_folder(source, "a", "Áo giao lĩnh | Nón quai thao", "Shared.", (1, 2, 3, 4))
    write_declared_folder(source, "b", "Nón quai thao | Khăn vấn", "Second.", (5,))
    args = ("--source", str(source), "--rights-class", RIGHTS)
    console = ConsoleDouble()
    assert cli_run(project_root, profile, console, "plan-folder-manifest", *args) == cli.EXIT_OK
    preview = json.loads(capsys.readouterr().out)
    manifest = preview["manifest"]
    assert manifest["schema_version"] == DECLARED_MANIFEST_SCHEMA
    assert manifest["visibility_mode"] == "trust_declaration"
    assert manifest["description_source"] == "shared_paragraph"
    assert {(topic["folder"], topic["keyword"]) for topic in manifest["topics"]} == {
        ("a", "Áo giao lĩnh"),
        ("a", "Nón quai thao"),
        ("b", "Nón quai thao"),
        ("b", "Khăn vấn"),
    }
    assert {item["preferred_label"]: item["description"] for item in manifest["concepts"]} == {
        "Áo giao lĩnh": "Shared.",
        "Nón quai thao": "Shared.\n\nSecond.",
        "Khăn vấn": "Second.",
    }
    assert {item["path"] for item in manifest["pictures"]} == {
        "a/1.png",
        "a/2.png",
        "a/3.png",
        "a/4.png",
        "b/5.png",
    }
    for picture in manifest["pictures"]:
        expected = (
            {"Áo giao lĩnh", "Nón quai thao"}
            if picture["path"].startswith("a/")
            else {"Nón quai thao", "Khăn vấn"}
        )
        assert {link["keyword"] for link in picture["links"]} == expected
        assert {link["visibility"] for link in picture["links"]} == {"declared"}
    assert not any(preview["difference"][key] for key in ("unchanged", "changed", "missing"))
    manifest_id = preview["manifest_id"]
    assert (
        cli_run(
            project_root,
            profile,
            console,
            "approve-folder-manifest",
            *args,
            "--curator",
            CURATOR,
            "--expect-manifest-id",
            manifest_id,
        )
        == cli.EXIT_OK
    )
    approved = json.loads(capsys.readouterr().out)
    assert approved["manifest"] == manifest
    assert len(console.prompts) == 1 and manifest_id in console.prompts[0]
    assert store.list_current(100, require_complete=True) == ()
    with pytest.raises(CuratorImportError, match="manifest approval is invalid"):
        read_folder_approval(store, manifest_id, legacy)
    for created in (44, 0):
        assert (
            cli_run(
                project_root,
                profile,
                console,
                "import-approved-folder",
                *args,
                "--manifest-id",
                manifest_id,
            )
            == cli.EXIT_OK
        )
        assert json.loads(capsys.readouterr().out)["records_created"] == created
    assert len(console.prompts) == 1
    heads = store.list_current(100, require_complete=True)
    assert len(heads) == 44
    assert sum(isinstance(record.payload, AssetPayload) for record in heads) == 5
    assertions = [
        record.payload.assertion for record in heads if isinstance(record.payload, AssertionPayload)
    ]
    assert len(assertions) == 10
    assert all(item.qualifiers == {"visibility": "declared"} for item in assertions)


def test_v3_difference_accepts_additions_and_reports_changed_and_missing(
    declared_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store, runtime, legacy = declared_store
    profile = declared_profile(legacy)
    source = project_tmp / "source"
    first = write_declared_folder(source, "a", "Áo dài;Nón quai thao", "Shared.", (1, 2))
    write_declared_folder(source, "b", "Nón quai thao", "Second.", (3,))
    attachments: dict[str, str] = {}
    manifest_args = (project_root, str(source), RIGHTS, attachments, profile, runtime, store)
    for expected_new in (26, 8):
        with prepare_folder_manifest(*manifest_args) as initial:
            approval = store.record_manifest_approval(
                initial.document,
                curator_id=CURATOR,
                expected_heads=initial.guard_heads,
                _authorization=initial._authorization,
            )
        with prepare_folder_manifest(*manifest_args, approval=approval) as prepared:
            assert (
                execute_folder_manifest(store, prepared, approval)["records_created"]
                == expected_new
            )
        if expected_new == 26:
            (first / "4.png").write_bytes(png_bytes((4, 12, 27)))
    args = ("--source", str(source), "--rights-class", RIGHTS)
    console = ConsoleDouble()
    assert cli_run(project_root, profile, console, "plan-folder-manifest", *args) == cli.EXIT_OK
    unchanged = json.loads(capsys.readouterr().out)["difference"]
    assert len(unchanged["unchanged"]) == 34
    assert not any(unchanged[key] for key in ("new", "changed", "missing"))
    (first / "1.png").unlink()
    (first / "infor.txt").write_bytes("Áo dài;Nón quai thao\nChanged.".encode())
    assert (
        cli_run(project_root, profile, console, "plan-folder-manifest", *args) == cli.EXIT_REFUSED
    )
    held = json.loads(capsys.readouterr().out)
    assert held["status"] == "held"
    assert {row["path"] for row in held["difference"]["missing"] if row["kind"] == "asset"} == {
        "a/1.png"
    }
    assert {row["label"] for row in held["difference"]["changed"] if row["kind"] == "concept"} == {
        "Áo dài",
        "Nón quai thao",
    }
    assert (
        cli_run(
            project_root,
            profile,
            console,
            "approve-folder-manifest",
            *args,
            "--curator",
            CURATOR,
            "--expect-manifest-id",
            held["manifest_id"],
        )
        == cli.EXIT_REFUSED
    )
    assert not console.prompts
    assert len(store.list_current(100, require_complete=True)) == 34

    for name in ("2.png", "4.png"):
        (first / name).unlink()
    with pytest.raises(CuratorImportError, match=r"a: no_images; missing prior pictures: a/1\.png"):
        cli_run(project_root, profile, console, "plan-folder-manifest", *args)


def test_v3_refuses_attachments_before_they_can_select_a_subset(
    declared_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
) -> None:
    store, runtime, legacy = declared_store
    source = project_tmp / "source"
    write_declared_folder(source, "a", "Áo dài;Nón quai thao", "Shared.", (1, 2))
    with (
        pytest.raises(CuratorImportError, match="folder attachments are not implemented yet"),
        prepare_folder_manifest(
            project_root,
            str(source),
            RIGHTS,
            {"a": "concept-existing"},
            declared_profile(legacy),
            runtime,
            store,
        ),
    ):
        pytest.fail("declared import accepted an attachment")


def test_v3_refuses_the_one_keyword_legacy_prescreen(
    declared_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
) -> None:
    _, _, legacy = declared_store
    payload = import_profile_payload(declared_profile(legacy))
    payload.update(
        vlm_prescreen_enabled=True,
        vlm_prescreen_profile="configs/owned-fixture.yaml",
        vlm_prescreen_stage="planner",
        vlm_prescreen_max_images=2,
    )
    with pytest.raises(ValidationError, match="pre-screen for declared-name folders"):
        CuratorImportProfile.model_validate(payload)


def test_null_declared_names_preserves_the_v2_manifest_bytes(
    scratch_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
) -> None:
    _, runtime, _ = scratch_store
    store_dir = project_tmp / "golden-store"
    store_dir.mkdir()
    store = make_store(project_root, store_dir)
    runtime = replace(runtime, store_limits=store._limits)
    source = project_tmp / "source"
    folder = write_declared_folder(source, "folder", "Áo giao lĩnh | Nón quai thao", "Shared.", ())
    # Freeze raster bytes independently of the host's PNG encoder.
    images = (
        "iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAIAAABLbSncAAAAFElEQVR4"
        "nGNk5JFmwAaYsIoOWgkAJd4AOILMgDMAAAAASUVORK5CYII=",
        "iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAIAAABLbSncAAAAFElEQVR4"
        "nGNk4pFmwAaYsIoOWgkAJqUAOexL8R4AAAAASUVORK5CYII=",
    )
    for index, image in enumerate(images, start=1):
        (folder / f"{index}.png").write_bytes(b64decode(image))
    payload = import_profile_payload(example_profile(project_root, concept_labels=None))
    # The golden binds the previous example's limit. S7 raises the example to fit its source.
    payload["infor_import"]["max_images_per_folder"] = 16
    profile = CuratorImportProfile.model_validate(payload)
    with prepare_folder_manifest(
        project_root, str(source), RIGHTS, {}, profile, runtime, store
    ) as prepared:
        # Replace machine-specific values so the baseline identity can be checked cross-platform.
        fixed = {
            **prepared.content,
            "source": "fixture/source",
            "store_binding": "fixture-store",
            "source_directories": {".": (1, 2), "folder": (1, 3)},
        }
        identity, _ = canonical_folder_manifest(fixed)
    assert identity == "manifest-984e14e710b36e034a7b49d5fbc5395fa2c1ff5b05244243dd7213f422cb8bd6"


def test_v3_rejects_v2_approval_and_refuses_changes_after_its_pin(
    declared_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store, runtime, legacy = declared_store
    source = project_tmp / "legacy"
    write_declared_folder(source, "a", "Áo dài | Nón quai thao", "Shared.", (9,))
    with prepare_folder_manifest(
        project_root, str(source), RIGHTS, {}, legacy, runtime, store
    ) as old:
        assert old.content["schema_version"] == MANIFEST_SCHEMA
        assert old.content["topics"][0]["keyword"] == "Áo dài | Nón quai thao"
        assert "pictures" not in old.content
        legacy_approval = store.record_manifest_approval(
            old.document,
            curator_id=CURATOR,
            expected_heads=old.guard_heads,
            _authorization=old._authorization,
        )
    profile = declared_profile(legacy)
    assert read_folder_approval(store, legacy_approval.manifest_id, legacy) == legacy_approval
    with pytest.raises(CuratorImportError, match="manifest approval is invalid"):
        read_folder_approval(store, legacy_approval.manifest_id, profile)
    folder = write_declared_folder(project_tmp / "v3", "a", "Áo dài;Nón quai thao", "Shared.", (1,))
    args = ("--source", str(folder.parent), "--rights-class", RIGHTS)
    console = ConsoleDouble()
    assert cli_run(project_root, profile, console, "plan-folder-manifest", *args) == cli.EXIT_OK
    manifest_id = json.loads(capsys.readouterr().out)["manifest_id"]

    class ChangingVault(VaultDouble):
        def verify(self, console: ConsoleDouble, *, curator_id: str, action: str) -> None:
            super().verify(console, curator_id=curator_id, action=action)
            (folder / "infor.txt").write_bytes("Áo dài;Nón quai thao\nChanged.".encode())

    monkeypatch.setattr(cli, "_vault", lambda *_args: ChangingVault())
    with pytest.raises(CuratorPreviewError, match="changed after preview"):
        cli_run(
            project_root,
            profile,
            console,
            "approve-folder-manifest",
            *args,
            "--curator",
            CURATOR,
            "--expect-manifest-id",
            manifest_id,
        )
    assert len(console.prompts) == 1
    assert store.manifest_approval(manifest_id, max_bytes=profile.manifest_max_bytes) is None
    assert store.list_current(100, require_complete=True) == ()


def _seed_decisions(
    fixture: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    root: Path,
    path: Path,
) -> tuple[KnowledgeRecord, ...]:
    store, runtime, profile = fixture
    source = source_at(path, images=1)
    with prepare_folder_manifest(root, str(source), RIGHTS, {}, profile, runtime, store) as plan:
        (chunk,) = plan.chunks
    store.create_versions(
        chunk.records,
        actor_id=profile.importer_id,
        idempotency_key="decision-fixture",
        expected_heads={record.record_id: None for record in chunk.records},
    )
    return chunk.records


@pytest.mark.parametrize("advance_generation", (False, True))
def test_decide_refuses_changed_verified_row_bytes(
    scratch_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    advance_generation: bool,
) -> None:
    records = _seed_decisions(scratch_store, project_root, project_tmp / "known")
    store, runtime, _ = scratch_store
    write = store.create_versions
    changed = False

    def change_bytes(*args: Any, **kwargs: Any) -> Any:
        nonlocal changed
        if changed:
            return write(*args, **kwargs)
        changed = True
        if advance_generation:
            current = records[-1]
            revised = reviewed_revision(
                current, CURATOR, ReviewDecisionBody(state="approved", reason="concurrent writer")
            )
            write(
                (revised,),
                actor_id=CURATOR,
                idempotency_key="concurrent-writer",
                expected_heads={current.record_id: current.version_id},
            )
        with closing(sqlite3.connect(store.database_path)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("DROP TRIGGER knowledge_records_no_update")
            connection.execute(
                "UPDATE knowledge_records SET record_json = record_json || ' ' "
                "WHERE version_id = ?",
                (records[-1].version_id,),
            )
        return write(*args, **kwargs)

    monkeypatch.setattr(store, "create_versions", change_bytes)
    with pytest.raises(KnowledgeStoreError, match="verified row bytes"):
        decide_records_batched(
            store,
            records[:2],
            curator_id=CURATOR,
            approve=True,
            reason="verified bytes",
            batch_size=2,
            api_settings=runtime.api,
        )
    revised = [
        event.record_id
        for event in store.list_audit_events(100)
        if event.action is AuditAction.REVISE
    ]
    assert revised == ([records[-1].record_id] if advance_generation else [])


def test_manifest_consume_refuses_a_concurrent_head_change(
    scratch_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store, runtime, profile = scratch_store
    known = source_at(project_tmp / "known", images=1)
    with prepare_folder_manifest(
        project_root, str(known), RIGHTS, {}, profile, runtime, store
    ) as plan:
        current = next(
            record
            for record in plan.chunks[0].records
            if isinstance(record.payload, ConceptPayload)
        )
    store.create_versions(
        (current,),
        actor_id=profile.importer_id,
        idempotency_key="known-concept",
        expected_heads={current.record_id: None},
    )
    source = source_at(project_tmp / "source", topic="Another concept", seed=33)
    args = ("--source", str(source), "--rights-class", RIGHTS)
    monkeypatch.setattr(cli, "_runtime", lambda *_: (runtime, store))
    monkeypatch.setattr(cli, "_vault", lambda *_: VaultDouble())
    console = ConsoleDouble()
    assert cli_run(project_root, profile, console, "plan-folder-manifest", *args) == 0
    manifest_id = json.loads(capsys.readouterr().out)["manifest_id"]
    assert (
        cli_run(
            project_root,
            profile,
            console,
            "approve-folder-manifest",
            *args,
            "--curator",
            CURATOR,
            "--expect-manifest-id",
            manifest_id,
        )
        == 0
    )
    capsys.readouterr()
    original = store.import_validated

    def race(*args: Any, **kwargs: Any) -> Any:
        revised = reviewed_revision(
            current, CURATOR, ReviewDecisionBody(state="approved", reason="concurrent writer")
        )
        store.create_versions(
            (revised,),
            actor_id=CURATOR,
            idempotency_key="concurrent-writer",
            expected_heads={current.record_id: current.version_id},
        )
        return original(*args, **kwargs)

    monkeypatch.setattr(store, "import_validated", race)
    assert (
        cli_run(
            project_root,
            profile,
            console,
            "import-approved-folder",
            *args,
            "--manifest-id",
            manifest_id,
        )
        == cli.EXIT_FAILED
    )
    result = json.loads(capsys.readouterr().out)
    assert result["records_created"] == 0 and "snapshot changed" in result["error"]
    assert len(console.prompts) == 1


def test_decision_authorization_does_not_rescan_per_chunk(
    scratch_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    records = _seed_decisions(scratch_store, project_root, project_tmp / "known")
    store, runtime, _ = scratch_store
    counts = {"head_scan": 0, "full_hierarchy": 0, "verified_row": 0}

    def count(label: str, function: Any) -> Any:
        def counted(*args: Any, **kwargs: Any) -> Any:
            counts[label] += 1
            return function(*args, **kwargs)

        return counted

    for owner, name, label in (
        (storage.KnowledgeSnapshot, "list_current", "head_scan"),
        (storage._CuratorAuthorization, "_scan", "head_scan"),
        (storage, "validate_hierarchy_acyclic", "full_hierarchy"),
        (storage, "_verified_record", "verified_row"),
    ):
        monkeypatch.setattr(owner, name, count(label, getattr(owner, name)))
    results = decide_records_batched(
        store,
        records,
        curator_id=CURATOR,
        approve=True,
        reason="count transactions",
        batch_size=1,
        api_settings=runtime.api,
    )
    assert len(results) == len(records) and all(row["status"] == "ok" for row in results)
    print(f"{len(records)} decisions: {counts}")
    assert counts["head_scan"] <= 1 and counts["full_hierarchy"] <= 1, counts
    assert counts["verified_row"] <= 2 * len(records), counts


def test_incremental_review_checks_dependants_of_the_replaced_version(
    scratch_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
) -> None:
    records = _seed_decisions(scratch_store, project_root, project_tmp / "known")
    store, runtime, profile = scratch_store
    concept = next(record for record in records if isinstance(record.payload, ConceptPayload))
    activity = next(
        record for record in records if isinstance(record.payload, ProvenanceActivityPayload)
    )
    assert isinstance(activity.payload, ProvenanceActivityPayload)
    payload = activity.payload.model_copy(update={"input_version_ids": (concept.version_id,)})
    pinned = KnowledgeRecord.model_validate(
        {
            **activity.model_dump(mode="python"),
            "revision_of": activity.version_id,
            "revision_number": activity.revision_number + 1,
            "version_id": f"{activity.version_id}-pinned",
            "payload": payload,
            "payload_sha256": knowledge_payload_sha256(payload),
        }
    )
    store.create_versions(
        (pinned,),
        actor_id=profile.importer_id,
        idempotency_key="pin-concept-version",
        expected_heads={activity.record_id: activity.version_id},
    )
    other = next(record for record in records if record not in (concept, activity))
    results = decide_records_batched(
        store,
        (other, concept),
        curator_id=CURATOR,
        approve=True,
        reason="validate reverse version dependency",
        batch_size=1,
        api_settings=runtime.api,
    )
    assert [item["status"] for item in results] == ["ok", "error"]
    assert store.get_current(concept.record_id) == concept


def test_one_human_event_then_exact_resume(
    scratch_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store, runtime, profile = scratch_store
    source = source_at(project_tmp / "source")
    args = ("--source", str(source), "--rights-class", RIGHTS)
    monkeypatch.setattr(cli, "_runtime", lambda *_: (runtime, store))
    monkeypatch.setattr(cli, "_vault", lambda *_: VaultDouble())
    console = ConsoleDouble()
    assert cli_run(project_root, profile, console, "plan-folder-manifest", *args) == 0
    manifest = json.loads(capsys.readouterr().out)
    manifest_id = manifest["manifest_id"]
    assert manifest["manifest"]["record_count"] == 16
    assert console.prompts == []
    with pytest.raises(CuratorImportError, match="no human approval"):
        cli_run(
            project_root,
            profile,
            console,
            "import-approved-folder",
            *args,
            "--manifest-id",
            manifest_id,
        )
    approve = (
        "approve-folder-manifest",
        *args,
        "--curator",
        CURATOR,
        "--expect-manifest-id",
        manifest_id,
    )
    with pytest.raises(CuratorIdentityError, match="terminal"):
        cli_run(project_root, profile, ConsoleDouble(False), *approve)
    monkeypatch.setattr(cli, "_vault", lambda *_: VaultDouble(refuse=True))
    with pytest.raises(CuratorPinError, match="refused"):
        cli_run(project_root, profile, ConsoleDouble(), *approve)
    assert store.list_audit_events(100) == ()
    monkeypatch.setattr(cli, "_vault", lambda *_: VaultDouble())
    assert cli_run(project_root, profile, console, *approve) == 0
    capsys.readouterr()
    assert len(console.prompts) == 1 and manifest_id in console.prompts[0]
    assert len(store.list_current(100)) == 0
    approval = read_folder_approval(store, manifest_id, profile)
    original_write = store.import_validated
    attempted = 0
    legacy_digests: list[str] = []

    def interrupted(batch: ValidatedKnowledgeImport, **kwargs: Any) -> Any:
        nonlocal attempted
        attempted += 1
        if attempted == 2:
            raise KnowledgeStoreError("injected second chunk failure")
        legacy_digests.extend(asset.sha256 for asset in batch.assets.values())
        legacy = replace(
            batch,
            assets={path: replace(asset, raster=None) for path, asset in batch.assets.items()},
        )
        return original_write(legacy, **kwargs)

    monkeypatch.setattr(store, "import_validated", interrupted)
    consume = ("import-approved-folder", *args, "--manifest-id", manifest_id)
    assert cli_run(project_root, profile, console, *consume) == cli.EXIT_PARTIAL
    first = json.loads(capsys.readouterr().out)
    assert first["chunks_committed"] == 1
    assert legacy_digests and all(store.blob_raster_metadata(key) is None for key in legacy_digests)
    before = store.list_audit_events(100)

    def changed_after_preflight() -> None:
        raise CuratorPreviewError("injected replay input drift")

    def refuse_replay(batch: ValidatedKnowledgeImport, **kwargs: Any) -> Any:
        kwargs["_verify_input"] = changed_after_preflight
        return original_write(batch, **kwargs)

    monkeypatch.setattr(store, "import_validated", refuse_replay)
    assert cli_run(project_root, profile, console, *consume) == cli.EXIT_FAILED
    refused = json.loads(capsys.readouterr().out)
    assert refused["results"] == [] and refused["chunks_replayed"] == 0
    assert refused["refusal"]["chunk_index"] == 0
    assert refused["refusal"]["type"] == "CuratorPreviewError"
    assert store.list_audit_events(100) == before
    assert all(store.blob_raster_metadata(key) is None for key in legacy_digests)

    monkeypatch.setattr(store, "import_validated", original_write)
    assert cli_run(project_root, profile, console, *consume) == 0
    resumed = json.loads(capsys.readouterr().out)
    assert resumed["chunks_replayed"] == 1
    assert resumed["records_created"] + first["records_created"] == 16
    for item in manifest["manifest"]["files"]:
        if item["path"].endswith(".png"):
            assert store.blob_raster_metadata(item["sha256"]) == ("image/png", 8, 8, item["bytes"])
    assert cli_run(project_root, profile, console, *consume) == 0
    assert json.loads(capsys.readouterr().out)["records_created"] == 0
    assert len(console.prompts) == 1
    audit = store.list_audit_events(100)
    approvals = [event for event in audit if event.action is AuditAction.MANIFEST_APPROVE]
    assert len(approvals) == 1 and approvals[0].actor_id == approval.curator_id == CURATOR
    assert all(event.manifest_id == manifest_id for event in audit)
    assert {record.review.state for record in store.list_current(100)} == {ReviewState.APPROVED}


def test_enabled_screen_changes_eligibility_and_cannot_skip_pin(
    scratch_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store, runtime, profile = scratch_store
    source = source_at(project_tmp / "source", images=1)
    args = ("--source", str(source), "--rights-class", RIGHTS)
    console = ConsoleDouble()
    monkeypatch.setattr(cli, "_runtime", lambda *_: (runtime, store))
    monkeypatch.setattr(cli, "_vault", lambda *_: VaultDouble())
    calls: list[str] = []
    status = "flagged"

    def screen(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        calls.append(status)
        return {"status": status, "findings": [], "calls": 1}

    monkeypatch.setattr(prescreen, "screen_prepared_folder", screen)
    assert cli_run(project_root, profile, console, "plan-folder-manifest", *args) == 0
    assert calls == []
    capsys.readouterr()
    profile = CuratorImportProfile.model_validate(
        {
            **import_profile_payload(profile),
            "vlm_prescreen_enabled": True,
            "vlm_prescreen_profile": "configs/dev.yaml",
            "vlm_prescreen_stage": "planner",
            "vlm_prescreen_max_images": 6,
        }
    )
    assert cli_run(project_root, profile, console, "plan-folder-manifest", *args) == 0
    report = json.loads(capsys.readouterr().out)
    manifest_id = report["manifest_id"]
    approve = (
        "approve-folder-manifest",
        *args,
        "--curator",
        CURATOR,
        "--expect-manifest-id",
        manifest_id,
    )
    assert cli_run(project_root, profile, console, *approve) == 2
    assert calls == ["flagged", "flagged"] and console.prompts == []
    assert store.manifest_approval(manifest_id, max_bytes=profile.manifest_max_bytes) is None
    status = "clear"
    assert cli_run(project_root, profile, console, *approve) == 0
    assert len(console.prompts) == 1
    assert [event.action for event in store.list_audit_events(100)] == [
        AuditAction.MANIFEST_APPROVE
    ]


def test_screen_uses_both_configured_replicas_and_holds_on_timeout(
    scratch_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, runtime, profile = scratch_store
    source = source_at(project_tmp / "source")
    profile = CuratorImportProfile.model_validate(
        {
            **import_profile_payload(profile),
            "vlm_prescreen_enabled": True,
            "vlm_prescreen_profile": "configs/dev.yaml",
            "vlm_prescreen_stage": "planner",
            "vlm_prescreen_max_images": 4,
        }
    )
    ready = Barrier(2, timeout=3)
    lock = Lock()
    used: set[int] = set()
    leased = 0

    class ClientDouble:
        def __init__(self, replica: int) -> None:
            self.replica = replica

        def request_inline_completion(self, **kwargs: Any) -> Any:
            assert len(kwargs["images"]) == 1
            with lock:
                used.add(self.replica)
            ready.wait()
            if self.replica == 2:
                raise TimeoutError("owned timeout double")
            return SimpleNamespace(
                content='{"disposition":"clear","issue":null}',
                sha256="a" * 64,
                model_identity="double",
                model="double",
            )

    class PoolDouble:
        pool = SimpleNamespace(supervisors=(object(), object()))
        stopped = False

        @contextmanager
        def lease(self, **_: Any) -> Any:
            nonlocal leased
            with lock:
                leased += 1
                replica = leased
            try:
                yield ClientDouble(replica)
            finally:
                with lock:
                    leased -= 1

        def stop(self) -> None:
            assert leased == 0
            self.stopped = True

    pool = PoolDouble()
    selected = SimpleNamespace(
        settings=SimpleNamespace(
            require_vision=lambda: SimpleNamespace(
                deployment_mode="managed_local",
                model_alias="double",
            )
        )
    )
    monkeypatch.setattr(prescreen, "load_service_settings", lambda *_, **__: selected)
    monkeypatch.setattr(prescreen, "role_settings", lambda *_: selected)
    monkeypatch.setattr(prescreen, "managed_qwen_client_pool_from_settings", lambda *_, **__: pool)
    with prepare_folder_manifest(
        project_root, str(source), RIGHTS, {}, profile, runtime, store
    ) as prepared:
        limited = profile.model_copy(update={"vlm_prescreen_max_images": 1})
        refused = prescreen.screen_prepared_folder(
            project_root, limited, prepared, max_pixels=runtime.import_limits.max_image_pixels
        )
        assert refused["reason"] == "image_budget_exceeded" and refused["calls"] == 0
        report = prescreen.screen_prepared_folder(
            project_root, profile, prepared, max_pixels=runtime.import_limits.max_image_pixels
        )
    assert report["calls"] == report["replicas"] == 2
    assert report["status"] == "hold" and used == {1, 2} and pool.stopped
    assert {finding["sha256"] for finding in report["findings"]} == {
        asset.sha256 for asset in prepared.plan.sources.values()
    }
    assert not store.list_audit_events(100)


@pytest.mark.parametrize("change", ["bytes", "extra", "missing", "rights", "location"])
def test_changed_inventory_or_policy_never_activates(
    change: str,
    scratch_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
) -> None:
    store, runtime, profile = scratch_store
    source = source_at(project_tmp / "source")
    with prepare_folder_manifest(
        project_root, str(source), RIGHTS, {}, profile, runtime, store
    ) as plan:
        approval = store.record_manifest_approval(
            plan.document, curator_id=CURATOR, expected_heads=plan.guard_heads
        )
    original = source / "Bánh_Bột_Lọc" / "0.png"
    if change == "bytes":
        original.write_bytes(png_bytes((190, 20, 10)))
    elif change == "extra":
        original.with_name("extra.png").write_bytes(png_bytes((190, 20, 10)))
    elif change == "missing":
        original.unlink()
    elif change == "rights":
        profile = profile.model_copy(update={"cloud_use": "granted"})
    else:
        source = source_at(project_tmp / "other")
    with (
        pytest.raises(CuratorImportError, match="differ"),
        prepare_folder_manifest(
            project_root,
            str(source),
            RIGHTS,
            {},
            profile,
            runtime,
            store,
            approval=approval,
        ),
    ):
        pytest.fail("changed manifest reached activation")
    assert not store.list_current(100)
    assert [event.action for event in store.list_audit_events(100)] == [
        AuditAction.MANIFEST_APPROVE
    ]


def test_folder_junction_and_staging_swap_refuse(
    scratch_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction import knowledge_curator_manifest as implementation

    store, runtime, profile = scratch_store
    source = source_at(project_tmp / "source")
    alias = project_tmp / "alias"
    link_directory(alias, source)
    try:
        with (
            pytest.raises(ValueError, match=r"link|junction"),
            prepare_folder_manifest(project_root, str(alias), RIGHTS, {}, profile, runtime, store),
        ):
            pytest.fail("a junction was read")
    finally:
        remove_link(alias)
    original = plan_infor_import

    def swap(**kwargs: Any) -> Any:
        snapshot = kwargs["source_dir"]
        (snapshot / "Bánh_Bột_Lọc" / "0.png").write_bytes(png_bytes((90, 0, 5)))
        return original(**kwargs)

    def swap_plan(first: CuratorImportProfile, **kwargs: Any) -> Any:
        return swap(profile=first, **kwargs)

    monkeypatch.setattr(implementation, "plan_infor_import", swap_plan)
    with (
        pytest.raises(ValueError, match="identity"),
        prepare_folder_manifest(project_root, str(source), RIGHTS, {}, profile, runtime, store),
    ):
        pytest.fail("swapped snapshot was accepted")
    assert not store.list_audit_events(100)


def test_attach_preserves_exact_active_head_and_refuses_head_change(
    scratch_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
) -> None:
    store, runtime, profile = scratch_store
    original = source_at(project_tmp / "before", images=1)

    def approve(source: Path, attachments: dict[str, str]) -> str:
        with prepare_folder_manifest(
            project_root, str(source), RIGHTS, attachments, profile, runtime, store
        ) as plan:
            if attachments:
                topic = plan.content["topics"][0]
                assert (
                    topic["description_sha256"] != topic["attachment"]["stored_description_sha256"]
                )
            return store.record_manifest_approval(
                plan.document, curator_id=CURATOR, expected_heads=plan.guard_heads
            ).manifest_id

    def consume(source: Path, manifest_id: str, attachments: dict[str, str]) -> dict[str, Any]:
        grant = read_folder_approval(store, manifest_id, profile)
        with prepare_folder_manifest(
            project_root, str(source), RIGHTS, attachments, profile, runtime, store, approval=grant
        ) as plan:
            return execute_folder_manifest(store, plan, grant)

    assert consume(original, approve(original, {}), {})["status"] == "imported"
    concept = next(r for r in store.list_current(100) if isinstance(r.payload, ConceptPayload))
    attached = {"Bánh_Bột_Lọc": concept.record_id}
    incoming = source_at(
        project_tmp / "incoming", description="Different source description.", seed=100
    )
    assert consume(incoming, approve(incoming, attached), attached)["records_created"] == 14
    assert store.get_current(concept.record_id) == concept
    pending = source_at(project_tmp / "later", description="Different later description.", seed=130)
    manifest_id = approve(pending, attached)
    newer = reviewed_revision(
        concept, CURATOR, ReviewDecisionBody(state="approved", reason="new head")
    )
    store.create_version(
        newer,
        actor_id=CURATOR,
        idempotency_key="changed-concept",
        expected_version_id=concept.version_id,
    )
    with pytest.raises(CuratorImportError, match="dependency head changed"):
        consume(pending, manifest_id, attached)


def test_batch_preview_race_refuses_before_any_curator_write(
    scratch_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store, runtime, profile = scratch_store
    source = source_at(project_tmp / "source")
    with prepare_folder_manifest(
        project_root, str(source), RIGHTS, {}, profile, runtime, store
    ) as plan:
        first = plan.chunks[0].records
        create = store.create_versions
        create(
            first,
            actor_id=profile.importer_id,
            idempotency_key="drafts",
            expected_heads={r.record_id: None for r in first},
        )
    targets = first[:4]
    chosen = targets[1]
    injected = False

    def race(*args: Any, **kwargs: Any) -> Any:
        nonlocal injected
        if not injected:
            assert len(args[0]) == 3
            injected = True
            won = reviewed_revision(
                chosen, CURATOR, ReviewDecisionBody(state="approved", reason="other process")
            )
            create(
                (won,),
                actor_id=CURATOR,
                idempotency_key="other-writer",
                expected_heads={chosen.record_id: chosen.version_id},
            )
        return create(*args, **kwargs)

    monkeypatch.setattr(store, "create_versions", race)
    monkeypatch.setattr(cli, "_runtime", lambda *_: (runtime, store))
    monkeypatch.setattr(cli, "_vault", lambda *_: VaultDouble())
    args = cli._parser().parse_args(
        [
            "--config",
            "injected",
            "--profile",
            "injected",
            "decide",
            "--curator",
            CURATOR,
            "--approve",
            *(part for record in targets for part in ("--record", record.record_id)),
        ]
    )
    console = ConsoleDouble()
    large = profile.model_copy(update={"decision_batch_size": 10})
    with pytest.raises(CuratorImportError, match="store transaction limit"):
        cli._run_decide(args, project_root, large, console, None)
    assert not console.prompts and not injected
    width_three = profile.model_copy(update={"decision_batch_size": 3})
    args.preview = True
    assert cli._run_decide(args, project_root, width_three, console, None) == cli.EXIT_OK
    preview = json.loads(capsys.readouterr().out)
    assert not console.prompts
    args.preview = False
    args.expect_preview_id = preview["preview_id"]
    assert cli._run_decide(args, project_root, width_three, console, None) == cli.EXIT_REFUSED
    blocked = json.loads(capsys.readouterr().out)
    assert blocked["results"] == []
    assert blocked["refusal"]["chunk_index"] == 0
    assert len(console.prompts) == 1
    assert store.get_current(targets[0].record_id) == targets[0]
    assert store.get_current(targets[2].record_id) == targets[2]
    assert store.get_current(targets[3].record_id) == targets[3]
    assert [
        event.record_id
        for event in store.list_audit_events(100)
        if event.action is AuditAction.REVISE
    ] == [
        targets[1].record_id,
    ]


@pytest.mark.parametrize(
    "field",
    [
        "decision_batch_size",
        "attachment_image_limit",
        "manifest_max_files",
        "manifest_max_bytes",
        "manifest_max_snapshot_bytes",
        "vlm_prescreen_enabled",
        "vlm_prescreen_profile",
        "vlm_prescreen_stage",
        "vlm_prescreen_max_images",
    ],
)
def test_curator_configuration_fields_are_required(project_root: Path, field: str) -> None:
    raw = import_profile_payload(example_profile(project_root))
    raw.pop(field)
    with pytest.raises(ValidationError, match=field):
        CuratorImportProfile.model_validate(raw)


@pytest.mark.parametrize(
    ("field", "limit", "error"),
    [
        ("manifest_max_files", 2, "entry bound"),
        ("manifest_max_bytes", 64, "document byte bound"),
        ("manifest_max_snapshot_bytes", 1, "configured bound"),
    ],
)
def test_manifest_limits_enforced(
    field: str,
    limit: int,
    error: str,
    scratch_store: tuple[KnowledgeStore, KnowledgeRuntimeSettings, CuratorImportProfile],
    project_root: Path,
    project_tmp: Path,
) -> None:
    store, runtime, profile = scratch_store
    source = source_at(project_tmp / "source")
    raw = import_profile_payload(profile)
    with pytest.raises(ValidationError, match=field):
        CuratorImportProfile.model_validate({**raw, field: 0})
    limited = CuratorImportProfile.model_validate({**raw, field: limit})
    with (
        pytest.raises(ValueError, match=error),
        prepare_folder_manifest(project_root, str(source), RIGHTS, {}, limited, runtime, store),
    ):
        pytest.fail("a configured capacity was ignored")
    assert not store.list_audit_events(100)


@given(st.lists(st.integers(min_value=0, max_value=1000), unique=True, min_size=1, max_size=12))
def test_manifest_order_independent_and_every_file_digest_bound(values: list[int]) -> None:
    files = [
        {"path": f"Bánh/{value}.png", "sha256": f"{value:064x}", "bytes": value} for value in values
    ]
    content = {"files": files, "store_binding": "store", "record_count": len(files)}
    manifest_id, encoded = canonical_folder_manifest(content)
    assert canonical_folder_manifest({**content, "files": files[::-1]}) == (manifest_id, encoded)
    assert canonical_folder_manifest({**content, "files": files[1:]})[0] != manifest_id
    changed = [{**files[0], "sha256": f"{values[0] + 1:064x}"}, *files[1:]]
    assert canonical_folder_manifest({**content, "files": changed})[0] != manifest_id
    assert (
        canonical_folder_manifest({**content, "store_binding": "another-store"})[0] != manifest_id
    )
    assert canonical_folder_manifest({**content, "record_count": len(files) + 1})[0] != manifest_id


@pytest.mark.parametrize("other", ["Ba\u0301nh/b.png", "BÁNH/b.png", "../b.png", "C:/b.png"])
def test_alias_or_unsafe_manifest_path_refused(other: str) -> None:
    with pytest.raises(CuratorImportError):
        canonical_folder_manifest({"files": [{"path": "Bánh/a.png"}, {"path": other}]})


@pytest.mark.parametrize(
    "reply",
    [
        '{"disposition":"approve","issue":null}',
        '{"disposition":"block","disposition":"clear","issue":null}',
        '{"disposition":"clear","issue":"watermark"}',
        '{"disposition":"flag","issue":null}',
        "[" * 33 + "]" * 33,
    ],
)
def test_screen_cannot_supply_authority(reply: str) -> None:
    with pytest.raises(ValueError):
        parse_screen_reply(reply)
