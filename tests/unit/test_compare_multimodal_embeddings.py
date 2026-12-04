"""CPU contracts for the comparison runner. No models or GPU are used."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from contextlib import closing, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from pydantic import ValidationError

from image_correction.config import load_profile_yaml
from image_correction.knowledge_contracts import (
    AssetPayload,
    KnowledgeRecord,
    RightsPolicyPayload,
    knowledge_payload_sha256,
    payload_identity,
)
from image_correction.references import ReferenceAsset, ReferenceRole, RightsPolicy
from image_correction.sqlite_driver import SqliteDriver, SqlitePolicy
from scripts.retrieval_eval import compare_multimodal_embeddings as comparison

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / "configs/evaluation/m833-multimodal-comparison.example.yaml"


def raw_profile() -> dict[str, Any]:
    value: dict[str, Any] = load_profile_yaml(PROFILE.read_text(encoding="utf-8"))[
        "multimodal_embedding_comparison"
    ]
    return value


@pytest.mark.parametrize(
    ("group", "key", "invalid"),
    [
        ("runtime", "max_image_pixels", 0),
        ("runtime", "worker_timeout_seconds", float("inf")),
        ("runtime", "minimum_free_vram_bytes", -1),
        ("runtime", "max_allocator_bytes", True),
        ("runtime", "gpu_id", -1),
        ("runtime", "warmup_items_per_role", 0),
        ("runtime", "cooldown_every_items", 0),
        ("runtime", "media_types", []),
        ("runtime", "max_image_bytes", "1024"),
        ("runtime", "lease_timeout_seconds", -1.0),
        ("runtime", "cooldown_seconds", 0.0),
        ("runtime", "latency_percentiles", [101]),
        ("runtime", "latency_percentiles", [25, 25]),
        ("runtime", "latency_percentiles", [75, 25]),
        ("runtime", "latency_percentiles", ["25"]),
        ("candidate", "max_text_tokens", 0),
        ("candidate", "use_cv2_resize", "off"),
        ("candidate", "image_size", 0),
        ("candidate", "transform", "unknown"),
        ("candidate", "dtype", "int8"),
        ("candidate", "label", "../escape"),
        ("candidate", "dimensions", 0),
    ],
)
def test_profile_refuses_invalid_and_missing_fields(group: str, key: str, invalid: object) -> None:
    data = raw_profile()
    nested = data[group] if group == "runtime" else data["candidates"][0]
    nested[key] = invalid
    with pytest.raises(ValidationError, match=key):
        comparison.ComparisonProfile.model_validate(data)
    del nested[key]
    with pytest.raises(ValidationError, match=key):
        comparison.ComparisonProfile.model_validate(data)


def test_profile_applies_nondefault_preprocessing_runtime_and_metrics() -> None:
    data = raw_profile()
    data["candidates"].append(
        {**data["candidates"][0], "label": "mistral-bicubic", "use_cv2_resize": False}
    )
    data["candidates"][1].update(image_size=224, max_text_tokens=888, dtype="float32")
    data["runtime"].update(
        worker_timeout_seconds=11.0, gpu_id=1, max_image_bytes=512, cooldown_seconds=0.25
    )
    data["k"] = [2, 3]
    data["runtime"]["latency_percentiles"] = [25, 75]
    parsed = comparison.ComparisonProfile.model_validate(data)
    candidate = parsed.candidates[1]
    assert (candidate.label, candidate.use_cv2_resize, candidate.image_size) == (
        "mistral-bicubic",
        False,
        224,
    )
    assert (candidate.max_text_tokens, candidate.dtype) == (888, "float32")
    assert (parsed.runtime.gpu_id, parsed.runtime.max_image_bytes) == (1, 512)
    assert (parsed.runtime.worker_timeout_seconds, parsed.runtime.cooldown_seconds) == (11.0, 0.25)
    assert parsed.k == [2, 3]
    assert comparison.latency_summary([0.0, 4.0], parsed.runtime.latency_percentiles) == {
        "p25": 1.0,
        "p75": 3.0,
    }
    data["k"] = [3, 2, 2]
    with pytest.raises(ValidationError, match="unique and increasing"):
        comparison.ComparisonProfile.model_validate(data)


@pytest.mark.parametrize(
    "value", ["../outside", "https://example.invalid/x", "C:/absolute", "a\\b", ".secrets/key"]
)
def test_project_path_rejects_outside_or_opaque_location(tmp_path: Path, value: str) -> None:
    with pytest.raises(comparison.ComparisonError, match="project-relative"):
        comparison.local_path(tmp_path, value, exists=False)


def snapshot_fixture(root: Path) -> tuple[Path, comparison.SnapshotManifest]:
    """Bytes masquerading as a tiny manifest snapshot, for integrity checks only."""
    snapshot = root / "models/mock"
    snapshot.mkdir(parents=True)
    payload = b"mock payload"
    (snapshot / "model.safetensors").write_bytes(payload)
    directory = root / "configs"
    directory.mkdir()
    path = directory / "manifest.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "source": "hugging_face",
                "repository": "test/model",
                "revision": "e" * 40,
                "destination": "models/mock",
                "platform": None,
                "archives": [],
                "files": [
                    {
                        "role": "model",
                        "filename": "model.safetensors",
                        "size_bytes": len(payload),
                        "sha256": comparison.digest(payload),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return snapshot, comparison.SnapshotManifest.model_validate_json(path.read_bytes())


@pytest.mark.parametrize(
    ("problem", "expected"),
    [
        ("size", "snapshot size does not match"),
        ("hash", "snapshot digest does not match"),
        ("extra", "unexpected snapshot entry"),
        ("missing", "snapshot files are missing"),
        ("link", "link"),
    ],
)
def test_snapshot_refuses_mismatch(tmp_path: Path, problem: str, expected: str) -> None:
    snapshot, manifest = snapshot_fixture(tmp_path)
    comparison.verify_snapshot(tmp_path, snapshot, manifest)
    target = snapshot / "model.safetensors"
    if problem == "size":
        target.write_bytes(b"small")
    elif problem == "hash":
        target.write_bytes(b"evil payload")
    elif problem == "extra":
        (snapshot / "unreviewed.py").write_text("# inert test fixture", encoding="utf-8")
    elif problem == "missing":
        target.unlink()
    elif problem == "link":
        # Hard links work on NTFS without requiring the symlink privilege.
        linked = tmp_path / "peer"
        try:
            os.link(target, linked)
        except OSError as error:
            pytest.skip(f"hard link unsupported by test filesystem: {error}")
    with pytest.raises(ValueError, match=expected):
        comparison.verify_snapshot(tmp_path, snapshot, manifest)


def test_snapshot_refuses_a_symbolic_link(tmp_path: Path) -> None:
    snapshot, manifest = snapshot_fixture(tmp_path)
    outside = tmp_path / "peer.safetensors"
    file = snapshot / "model.safetensors"
    file.replace(outside)
    try:
        file.symlink_to(outside)
    except OSError as error:
        pytest.skip(f"symlinks unsupported by test filesystem: {error}")
    with pytest.raises(ValueError, match="link"):
        comparison.verify_snapshot(tmp_path, snapshot, manifest)


def test_reviewed_manifest_matches_example_pin() -> None:
    profile = comparison.ComparisonProfile.model_validate(raw_profile())
    path = ROOT / profile.candidates[0].manifest
    assert comparison.file_digest(path) == comparison.REVIEWED_MANIFEST_SHA256
    manifest = comparison.SnapshotManifest.model_validate_json(path.read_bytes())
    assert len(manifest.files) == 18
    assert sum(item.size_bytes for item in manifest.files) == 2_500_488_159


def test_verify_only_checks_pinned_bytes_without_model_loading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    snapshot, _ = snapshot_fixture(tmp_path)
    manifest = tmp_path / "configs/manifest.json"
    monkeypatch.setattr(comparison, "REVIEWED_MANIFEST_SHA256", comparison.file_digest(manifest))
    monkeypatch.setattr(comparison, "__file__", str(tmp_path / "scripts/retrieval_eval/local.py"))
    raw = raw_profile()
    raw["candidates"][0].update(manifest="configs/manifest.json", snapshot="models/mock")
    (tmp_path / "profile.yaml").write_text(
        json.dumps({"multimodal_embedding_comparison": raw}), encoding="utf-8"
    )
    assert comparison.main(["--profile", "profile.yaml", "--verify-only"]) == 0
    assert "verified 1 files" in capsys.readouterr().out
    (snapshot / "model.safetensors").write_bytes(b"tampered")
    with pytest.raises(comparison.ComparisonError, match="size"):
        comparison.main(["--profile", "profile.yaml", "--verify-only"])


@pytest.mark.parametrize(
    "image", ["https://example.invalid/image.png", "ref.png", Path("ref.png"), b"raw"]
)
def test_image_adapters_refuse_url_path_and_other_unbound_values(
    tmp_path: Path, image: object
) -> None:
    profile = comparison.ComparisonProfile.model_validate(raw_profile())
    with pytest.raises(comparison.ComparisonError, match="no URL or path"):
        comparison.decode_bound_image(tmp_path, tmp_path, image, profile.runtime)
    with pytest.raises(comparison.ComparisonError, match="decoded in memory"):
        comparison.require_decoded_image(image)


def test_recall_at_k_has_stable_id_ties_and_counts_multiple_positives() -> None:
    result = comparison.rank_metrics(
        np.asarray([[0.5, 0.5, 0.5], [0.25, 0, 0.5]], dtype=np.float32),
        ["x", "y"],
        [("b", "x"), ("a", "y"), ("c", "x")],
        [0, 1],
        [1, 2, 3],
    )
    assert result == {
        "n": 2,
        "hits": {"1": 0, "2": 1, "3": 2},
        "hit_rate": {"1": 0.0, "2": 0.5, "3": 1.0},
        "mean_relevant_fraction": {"1": 0.0, "2": 0.25, "3": 1.0},
    }


def test_direction_and_split_keep_the_full_distractor_pool_and_report_denominators() -> None:
    assets = [
        comparison.ReferenceAsset(
            asset_id=label,
            concept_id=concept,
            sha256="a" * 64,
            content_type="image/jpeg",
            license_id=None,
            image_permitted=True,
            doc_text=concept,
        )
        for label, concept in [("a", "x"), ("b", "x"), ("c", "y")]
    ]
    queries = [
        comparison.Query(
            query_id=i, concept_id=c, language="en", text=c, mix_family=None, position=1
        )
        for i, c in [("a", "x"), ("b", "y")]
    ]
    values = comparison.normalized([[1, 0], [0, 1]], 2)
    images = comparison.normalized([[1, 0], [0, 1], [0, 1]], 2)
    result = comparison.measure_retrieval(
        values, images, values, queries, assets, ["x", "y"], {"x"}, [1, 2]
    )
    assert result["text_to_image"]["all"]["n"] == 2
    assert result["text_to_image"]["confirm"]["n"] == 1
    assert result["image_to_text"]["all"]["n"] == 3
    assert result["image_to_text"]["confirm"]["n"] == 2
    assert result["image_to_text"]["confirm"]["hit_rate"]["1"] == 0.5


@pytest.mark.parametrize("tokens", [[1, 5], [1, 2, 2], [1, 3, 4, 2], [1, 2, 7]])
def test_candidate_requires_one_terminal_eos_and_a_bounded_token_count(tokens: list[int]) -> None:
    comparison.validate_eos([1, 2], eos=2, max_tokens=3)
    with pytest.raises(comparison.ComparisonError, match=r"EOS|token budget"):
        comparison.validate_eos(tokens, eos=2, max_tokens=3)


def test_worker_environment_keeps_the_nvml_loader_key_and_drops_unrelated_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PROGRAMFILES", "X:/owned-program-files")
    monkeypatch.setenv("M833_UNRELATED_KEY", "dropped")
    env = comparison.worker_environment(tmp_path, tmp_path / "cache", tmp_path / "temp")
    kept = {key.upper(): value for key, value in env.items()}
    assert kept["PROGRAMFILES"] == "X:/owned-program-files"
    assert "M833_UNRELATED_KEY" not in kept


def test_worker_boundary_waits_for_owned_exit_before_next_arm(tmp_path: Path) -> None:
    events = []
    offline = comparison.worker_environment(tmp_path, tmp_path / "cache", tmp_path / "temp")

    def subprocess_double(command: list[str], **kwargs: Any) -> None:
        label = command[-1]
        if label == "mistral":
            assert events == [("start", "baseline"), ("exited", "baseline")]
        assert kwargs == {"cwd": tmp_path, "env": offline, "timeout": 7.0, "check": True}
        events.append(("start", label))
        events.append(("exited", label))

    comparison.run_workers(
        ["baseline", "mistral"],
        lambda label: ["mock", label],
        root=tmp_path,
        environment=offline,
        timeout=7.0,
        run=subprocess_double,
    )
    assert events[-1] == ("exited", "mistral")
    assert offline["HF_HUB_OFFLINE"] == "1"
    assert offline["HF_MODULES_CACHE"] == str(tmp_path / "cache/modules")


def test_second_arm_never_starts_after_worker_timeout(tmp_path: Path) -> None:
    seen = []

    def subprocess_double(command: list[str], **kwargs: Any) -> None:
        seen.append(command[-1])
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    with pytest.raises(subprocess.TimeoutExpired):
        comparison.run_workers(
            ["baseline", "mistral"],
            lambda label: ["mock", label],
            root=tmp_path,
            environment={},
            timeout=3.0,
            run=subprocess_double,
        )
    assert seen == ["baseline"]


def pin_fixture(root: Path, name: str, payload: bytes) -> dict[str, str]:
    (root / name).write_bytes(payload)
    return {"path": name, "sha256": comparison.digest(payload)}


@pytest.mark.parametrize("overlap", [False, True])
def test_frozen_query_rows_load_and_overlapping_split_is_refused(
    tmp_path: Path, overlap: bool
) -> None:
    assets = [
        {
            "asset_id": f"asset-{i}",
            "concept_id": f"concept-{i}",
            "sha256": str(i) * 64,
            "content_type": "image/png",
            "license_id": None,
            "image_permitted": True,
            "doc_text": f"Document {i}",
        }
        for i in (1, 2)
    ]
    queries = [
        {
            "query_id": f"vlq-000{i}",
            "concept_id": f"concept-{i}",
            "language": "mixed" if i == 1 else "vi",
            "mix_family": "en+vi" if i == 1 else None,
            "position": 1,
            "text": f"Query {i}",
        }
        for i in (1, 2)
    ]
    settings = raw_profile()["corpus"]
    for key, value in {
        "freeze": {"counts": {"assets": 2, "queries": 2, "concepts": 2}},
        "assets": {"assets": assets},
        "split": {
            "confirm": ["concept-1"],
            "fit": ["concept-1", "concept-2"] if overlap else ["concept-2"],
        },
    }.items():
        settings[key] = pin_fixture(tmp_path, key, json.dumps(value).encode())
    settings["queries"] = pin_fixture(
        tmp_path, "queries", "\n".join(map(json.dumps, queries)).encode()
    )
    corpus = comparison.CorpusSettings.model_validate(settings)
    if overlap:
        with pytest.raises(comparison.ComparisonError, match="split are inconsistent"):
            comparison.load_corpus(tmp_path, corpus)
    else:
        _, loaded, confirm, _ = comparison.load_corpus(tmp_path, corpus)
        assert [q.model_dump() for q in loaded] == queries
        assert confirm == {"concept-1"}


@pytest.mark.parametrize("image_index", [False, True])
def test_rights_check_uses_the_pinned_evaluation_map(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, image_index: bool
) -> None:
    sqlite = SqlitePolicy("stdlib", "3.0.0", "comparison unit fixture")
    sha = "a" * 64
    licence = "rights-class:rnd_noncommercial"
    asset = AssetPayload(
        asset=ReferenceAsset(
            asset_id="asset-1",
            version_id="asset-1-v1",
            sha256=sha,
            content_type="image/png",
            roles=(ReferenceRole.ILLUSTRATION,),
            rights_policy_id="rights-1",
        ),
        bundle_path="assets/fixture.png",
        applicability_id="app-1",
        transfer_policy_id="transfer-1",
    )
    policy = RightsPolicyPayload(
        rights_policy=RightsPolicy(
            policy_id="rights-1",
            version_id="rights-1-v1",
            license_id=licence,
            permissions={"index_text": "granted"},
        )
    )
    now = datetime(2026, 11, 4, tzinfo=UTC)
    with closing(SqliteDriver(sqlite).connect(str(tmp_path / "knowledge.sqlite3"))) as db:
        db.executescript(
            "CREATE TABLE knowledge_heads (version_id TEXT);"
            "CREATE TABLE knowledge_records (version_id TEXT, record_kind TEXT, record_json TEXT);"
        )
        for payload in (asset, policy):
            record_id = payload_identity(payload)
            record = KnowledgeRecord(
                record_id=record_id,
                version_id=f"{record_id}-r1",
                domain="other",
                revision_number=1,
                revision_of=None,
                created_at=now,
                created_by="fixture",
                lifecycle_state="active",
                review={"state": "approved", "reviewed_at": now, "reviewed_by": "fixture"},
                payload_sha256=knowledge_payload_sha256(payload),
                payload=payload,
            )
            db.execute("INSERT INTO knowledge_heads VALUES (?)", (record.version_id,))
            db.execute(
                "INSERT INTO knowledge_records VALUES (?, ?, ?)",
                (record.version_id, payload.kind, record.model_dump_json()),
            )
        db.commit()
    blobs = tmp_path / "blobs"
    blobs.mkdir()
    knowledge = SimpleNamespace(
        store=SimpleNamespace(
            database_path="knowledge.sqlite3",
            blob_root="blobs",
            sqlite_policy=sqlite,
        ),
        index=SimpleNamespace(rights_class_uses={"rnd_noncommercial": ["text_index"]}),
    )
    monkeypatch.setattr(
        comparison,
        "load_runtime_settings",
        lambda *_args, **_kwargs: SimpleNamespace(settings=SimpleNamespace(knowledge=knowledge)),
    )
    settings = raw_profile()["corpus"]
    uses = ["text_index", "image_index"] if image_index else ["text_index"]
    settings["rights_class_uses"] = pin_fixture(
        tmp_path, "rights.json", json.dumps({"rnd_noncommercial": uses}).encode()
    )
    settings["rights_profile"] = pin_fixture(tmp_path, "storage.yaml", b"labelled storage double")
    corpus = comparison.CorpusSettings.model_validate(settings)
    items = [
        comparison.ReferenceAsset(
            asset_id="asset-1",
            concept_id="concept-1",
            sha256=sha,
            content_type="image/png",
            license_id=licence,
            image_permitted=True,
            doc_text="fixture",
        )
    ]
    if image_index:
        assert comparison.check_rights(tmp_path, corpus, items)[0] == blobs
        (tmp_path / "rights.json").write_bytes(b"{}")
        with pytest.raises(comparison.ComparisonError, match="pinned input digest"):
            comparison.check_rights(tmp_path, corpus, items)
    else:
        with pytest.raises(comparison.ComparisonError, match="current rights"):
            comparison.check_rights(tmp_path, corpus, items)


def test_cold_torch_import_under_worker_egress_guard(tmp_path: Path) -> None:
    if importlib.util.find_spec("torch") is None:
        pytest.skip("the optional project Torch profile is not installed")
    child_code = (
        "import sys; "
        "from scripts.retrieval_eval import compare_multimodal_embeddings as c; "
        "assert 'torch' not in sys.modules; c.arm_worker_egress(); "
        "import torch; print(torch.__version__)"
    )
    result = subprocess.run(
        [sys.executable, "-B", "-X", "faulthandler", "-c", child_code],
        cwd=ROOT,
        env=comparison.worker_environment(ROOT, tmp_path / "cache", tmp_path),
        timeout=90,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip()


@pytest.mark.parametrize("operation", ["connect", "bind", "sendto", "getaddrinfo", "gethostbyname"])
def test_worker_guard_refuses_network_audit_events(operation: str) -> None:
    with pytest.raises(comparison.ComparisonError, match="network operations are disabled"):
        comparison.deny_worker_egress(f"socket.{operation}", ())


def test_every_candidate_is_verified_before_launch_and_retry_has_fresh_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = raw_profile()
    raw["baseline_profile"] = pin_fixture(tmp_path, "baseline.yaml", b"pinned baseline double")
    raw["candidates"].append({**raw["candidates"][0], "label": "alternative"})
    profile = comparison.ComparisonProfile.model_validate(raw)
    output_root = tmp_path / profile.runtime.output_directory
    seen = []
    attempts = []
    refuse = True

    def verify(_root: Path, arm: comparison.CandidateSettings) -> None:
        seen.append(arm.label)
        if refuse and arm.label == "alternative":
            raise comparison.ComparisonError("snapshot refused")

    def workers(labels: list[str], command: Any, **_kwargs: Any) -> None:
        assert seen[-2:] == ["mistral-opencv", "alternative"]
        seen.append("launch")
        for label in labels:
            args = command(label)
            attempt = tmp_path / args[args.index("--attempt") + 1]
            if label == "baseline":
                attempts.append(attempt)
            (attempt / f"{label}.json").write_text('{"metrics": {}}', encoding="utf-8")
            if len(attempts) == 1:
                raise RuntimeError("worker failed")

    monkeypatch.setattr(comparison, "verify_candidate", verify)
    monkeypatch.setattr(comparison, "run_workers", workers)
    monkeypatch.setattr(
        comparison,
        "GpuLeaseManager",
        lambda _policy: SimpleNamespace(acquire=lambda _devices: nullcontext()),
    )
    entry = (tmp_path, tmp_path / "profile", profile, "profile-digest")
    with pytest.raises(comparison.ComparisonError, match="snapshot refused"):
        comparison.run_comparison(*entry)
    assert not attempts and not output_root.exists()
    refuse = False
    with pytest.raises(RuntimeError, match="worker failed"):
        comparison.run_comparison(*entry)
    report_path = comparison.run_comparison(*entry)
    assert len(attempts) == 2 and attempts[0] != attempts[1]
    assert (attempts[0] / "baseline.json").is_file()
    assert not (attempts[0] / "comparison.json").exists()
    assert report_path == attempts[1] / "comparison.json"
    assert json.loads(report_path.read_bytes())["schema"] == "multimodal-embedding-comparison-v2"


def test_paired_deltas_distinguish_hit_rate_and_relevant_fraction() -> None:
    def metrics(hit: float, fraction: float) -> dict[str, Any]:
        split = {"hit_rate": {"1": hit}, "mean_relevant_fraction": {"1": fraction}}
        return {"metrics": {"text_to_image": {"all": split, "confirm": split}}}

    result = comparison.paired_deltas({"baseline": metrics(0.5, 0.25), "new": metrics(0.5, 0.5)})
    assert result["new"]["text_to_image"]["confirm"] == {
        "hit_rate": {"1": 0.0},
        "mean_relevant_fraction": {"1": 0.25},
    }


@pytest.mark.asyncio
async def test_worker_reports_device_used_at_the_end_of_model_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = comparison.ComparisonProfile.model_validate(raw_profile())
    asset = comparison.ReferenceAsset(
        asset_id="asset-1",
        concept_id="x",
        sha256="a" * 64,
        content_type="image/png",
        license_id=None,
        image_permitted=True,
        doc_text="Document",
    )
    query = comparison.Query(
        query_id="query-1",
        concept_id="x",
        language="en",
        text="Query",
        mix_family=None,
        position=1,
    )
    monkeypatch.setattr(comparison, "arm_worker_egress", lambda: None)
    monkeypatch.setattr(
        comparison, "load_corpus", lambda *_: ([asset], [query], {"x"}, {"x": "Document"})
    )
    monkeypatch.setattr(comparison, "check_rights", lambda *_: (tmp_path, "fixture"))
    monkeypatch.setattr(
        comparison,
        "verify_candidate",
        lambda *_: (
            tmp_path,
            SimpleNamespace(
                repository="fixture/mistral",
                revision="f" * 40,
            ),
        ),
    )
    monkeypatch.setattr(comparison, "decode_bound_image", lambda *_: "decoded image double")
    total = profile.runtime.minimum_free_vram_bytes + 2_000
    loaded = False
    cuda = SimpleNamespace(
        mem_get_info=lambda _: (total - (1_000 if loaded else 100), total),
        set_per_process_memory_fraction=lambda *_: None,
        reset_peak_memory_stats=lambda *_: None,
        max_memory_allocated=lambda _: 50,
        max_memory_reserved=lambda _: 80,
        synchronize=lambda _: None,
        get_device_name=lambda _: "CUDA measurement double",
    )
    torch = SimpleNamespace(cuda=cuda, device=lambda value: value, __version__="fixture")
    monkeypatch.setattr(comparison, "importlib", SimpleNamespace(import_module=lambda _: torch))

    async def encode(_role: comparison.Role, _item: object) -> list[float]:
        return [1.0] * profile.candidates[0].dimensions

    def load_candidate(*_args: Any) -> comparison.Encode:
        nonlocal loaded
        loaded = True
        return encode

    monkeypatch.setattr(comparison, "load_candidate", load_candidate)
    report = await comparison.run_worker(tmp_path, profile, profile.candidates[0].label)
    assert report["vram"]["free_before_load_bytes"] == total - 100
    assert report["vram"]["free_after_load_bytes"] == total - 1_000
    assert report["vram"]["device_used_after_load_bytes"] == 1_000
    assert report["vram"]["load_peak"]["reserved_bytes"] == 80
