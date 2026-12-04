"""Compare two pinned multimodal embedders on the frozen R-261 reference set."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib
import json
import os
import platform
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal

import numpy as np
import numpy.typing as npt
from pydantic import Field, StrictBool, StrictFloat, StrictInt, field_validator, model_validator

from image_correction.config import FrozenConfigModel, load_profile_yaml, load_runtime_settings
from image_correction.embedding_inputs import (
    EmbeddingImage,
    EmbeddingImageLimits,
    EncodedEmbeddingImage,
    decode_embedding_image,
)
from image_correction.gpu_lease import EMBEDDING_LEASE_LABEL, GpuLeaseManager, GpuLeasePolicy
from image_correction.knowledge_contracts import AssetPayload, KnowledgeRecord, RightsPolicyPayload
from image_correction.knowledge_runtime import assemble_embedding_service_settings
from image_correction.model_artifacts import ArtifactRole
from image_correction.references import RightsAction, RightsDecision
from image_correction.rights_classes import RightsClassUse, class_permits, parse_rights_class_uses
from image_correction.safe_artifact_io import (
    read_bounded_project_file,
    require_safe_project_artifact_path,
)
from image_correction.sqlite_driver import SqliteDriver

# This is the trust anchor for Python executed by the two local Auto loaders.
REVIEWED_MANIFEST_SHA256 = "2f50f0a19872a4c1e484ee7524104010b16ff0c17516860c9f6c38e6e405a319"
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]*$")]
PositiveInt = Annotated[StrictInt, Field(gt=0)]
NonnegativeInt = Annotated[StrictInt, Field(ge=0)]
Percentile = Annotated[StrictInt, Field(ge=0, le=100)]
PositiveSeconds = Annotated[StrictFloat, Field(gt=0)]
Role = Literal["query", "document", "image"]
Vector = list[float]
Matrix = npt.NDArray[np.float32]
Encode = Callable[[Role, str | EmbeddingImage], Awaitable[Vector]]


class ComparisonError(ValueError):
    """A comparison input or result failed validation."""


class FilePin(FrozenConfigModel):
    path: str
    sha256: Sha256


class CorpusSettings(FrozenConfigModel):
    freeze: FilePin
    assets: FilePin
    queries: FilePin
    split: FilePin
    rights_profile: FilePin
    rights_class_uses: FilePin


class CandidateSettings(FrozenConfigModel):
    label: Name
    manifest: str
    snapshot: str
    dimensions: PositiveInt
    dtype: Literal["bfloat16", "float32"]
    max_text_tokens: PositiveInt
    image_size: PositiveInt
    transform: Literal["keep_ratio", "squash", "center_crop"]
    use_cv2_resize: StrictBool

    @model_validator(mode="after")
    def validate_preset(self) -> CandidateSettings:
        if self.transform != "keep_ratio" and self.image_size % 28 != 0:
            raise ValueError("fixed-size Mistral preprocessing needs the artifact's 28-pixel grid")
        return self


class SnapshotFile(FrozenConfigModel):
    role: ArtifactRole
    filename: Annotated[str, Field(pattern=r"^(?:[A-Za-z0-9][A-Za-z0-9_.-]*|\.gitattributes)$")]
    sha256: Sha256
    size_bytes: PositiveInt


class SnapshotManifest(FrozenConfigModel):
    """Pinned flat Hub snapshot, including its inert repository metadata."""

    schema_version: Literal[1]
    source: Literal["hugging_face"]
    repository: str
    revision: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    destination: str
    platform: None
    files: Annotated[list[SnapshotFile], Field(min_length=1)]
    archives: Annotated[list[object], Field(max_length=0)]

    @model_validator(mode="after")
    def validate_names(self) -> SnapshotManifest:
        if len({entry.filename.casefold() for entry in self.files}) != len(self.files):
            raise ValueError("snapshot file names collide")
        return self


class RuntimeSettings(FrozenConfigModel):
    gpu_id: NonnegativeInt
    lease_directory: str
    lease_timeout_seconds: PositiveSeconds
    worker_timeout_seconds: PositiveSeconds
    cache_directory: str
    temp_directory: str
    output_directory: str
    max_allocator_bytes: PositiveInt
    minimum_free_vram_bytes: PositiveInt
    warmup_items_per_role: PositiveInt
    cooldown_every_items: PositiveInt
    cooldown_seconds: PositiveSeconds
    max_image_bytes: PositiveInt
    max_image_pixels: PositiveInt
    latency_percentiles: Annotated[list[Percentile], Field(min_length=1)]
    media_types: Annotated[
        list[Literal["image/png", "image/jpeg", "image/webp"]], Field(min_length=1)
    ]

    @field_validator("latency_percentiles")
    @classmethod
    def unique_percentiles(cls, percentiles: list[int]) -> list[int]:
        if sorted(set(percentiles)) != percentiles:
            raise ValueError("latency percentiles must be unique and increasing")
        return percentiles


class ComparisonProfile(FrozenConfigModel):
    schema_version: Literal[1]
    baseline_profile: FilePin
    corpus: CorpusSettings
    candidates: Annotated[list[CandidateSettings], Field(min_length=1)]
    runtime: RuntimeSettings
    k: Annotated[list[PositiveInt], Field(min_length=1)]

    @field_validator("k")
    @classmethod
    def unique_cutoffs(cls, k: list[int]) -> list[int]:
        if sorted(set(k)) != k:
            raise ValueError("rank cutoffs must be unique and increasing")
        return k

    @model_validator(mode="after")
    def unique_labels(self) -> ComparisonProfile:
        labels = [item.label for item in self.candidates]
        if "baseline" in labels or len(labels) != len(set(labels)):
            raise ValueError("candidate labels must be distinct and differ from baseline")
        return self


class ReferenceAsset(FrozenConfigModel):
    asset_id: str
    concept_id: str
    sha256: Sha256
    content_type: str
    license_id: str | None
    image_permitted: StrictBool
    doc_text: str


class Query(FrozenConfigModel):
    query_id: str
    concept_id: str
    language: str
    mix_family: str | None
    position: StrictInt
    text: str


def local_path(root: Path, value: str, *, exists: bool, file: bool = True) -> Path:
    relative = PurePosixPath(value)
    if (
        not relative.parts
        or relative.is_absolute()
        or ".." in relative.parts
        or any(part.casefold().startswith(".secrets") for part in relative.parts)
        or any(char in value for char in "\\:%")
    ):
        raise ComparisonError("expected a project-relative path")
    return require_safe_project_artifact_path(
        root / relative, project_root=root, must_exist=exists, require_file=file
    )


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def parse_profile(raw: bytes) -> ComparisonProfile:
    data = load_profile_yaml(raw.decode("utf-8"))
    if not isinstance(data, dict) or set(data) != {"multimodal_embedding_comparison"}:
        raise ComparisonError("expected one multimodal_embedding_comparison block")
    return ComparisonProfile.model_validate(data["multimodal_embedding_comparison"])


def load_profile(root: Path, path: Path) -> ComparisonProfile:
    return parse_profile(local_path(root, path.as_posix(), exists=True).read_bytes())


def pinned_bytes(root: Path, pin: FilePin) -> bytes:
    payload = local_path(root, pin.path, exists=True).read_bytes()
    if digest(payload) != pin.sha256:
        raise ComparisonError(f"pinned input digest does not match: {pin.path}")
    return payload


def verify_snapshot(root: Path, snapshot: Path, manifest: SnapshotManifest) -> None:
    """Verify the exact snapshot tree without following any links."""
    require_safe_project_artifact_path(
        snapshot, project_root=root, must_exist=True, require_file=False
    )
    expected = {item.filename: item for item in manifest.files}
    directories = {parent.as_posix() for name in expected for parent in PurePosixPath(name).parents}
    pending = [snapshot]
    seen: set[str] = set()
    while pending:
        directory = pending.pop()
        for path in directory.iterdir():
            name = path.relative_to(snapshot).as_posix()
            require_safe_project_artifact_path(
                path, project_root=root, must_exist=True, require_file=False
            )
            info = path.lstat()
            if stat.S_ISDIR(info.st_mode) and name in directories:
                pending.append(path)
                continue
            if name not in expected or not stat.S_ISREG(info.st_mode):
                raise ComparisonError(f"unexpected snapshot entry: {name}")
            if info.st_nlink != 1:
                raise ComparisonError(f"snapshot file is a hard link: {name}")
            entry = expected[name]
            if info.st_size != entry.size_bytes:
                raise ComparisonError(f"snapshot size does not match: {name}")
            if file_digest(path) != entry.sha256:
                raise ComparisonError(f"snapshot digest does not match: {name}")
            seen.add(name)
    if expected.keys() != seen:
        raise ComparisonError(f"snapshot files are missing: {sorted(expected.keys() - seen)}")


def verify_candidate(root: Path, arm: CandidateSettings) -> tuple[Path, SnapshotManifest]:
    trusted = local_path(root, arm.manifest, exists=True)
    payload = trusted.read_bytes()
    if digest(payload) != REVIEWED_MANIFEST_SHA256:
        raise ComparisonError("candidate manifest is not the audited remote-code manifest")
    manifest = SnapshotManifest.model_validate_json(payload)
    snapshot = local_path(root, arm.snapshot, exists=True, file=False)
    if not snapshot.is_relative_to(root / "models"):
        raise ComparisonError("candidate snapshot must be in project models")
    verify_snapshot(root, snapshot, manifest)
    return snapshot, manifest


def load_corpus(
    root: Path, settings: CorpusSettings
) -> tuple[list[ReferenceAsset], list[Query], set[str], dict[str, str]]:
    freeze = json.loads(pinned_bytes(root, settings.freeze))
    assets = [
        ReferenceAsset.model_validate(row)
        for row in json.loads(pinned_bytes(root, settings.assets))["assets"]
    ]
    queries = [
        Query.model_validate_json(line)
        for line in pinned_bytes(root, settings.queries).splitlines()
        if line.strip()
    ]
    split = json.loads(pinned_bytes(root, settings.split))
    confirm = set(split["confirm"])
    texts: dict[str, str] = {}
    for asset in assets:
        if not asset.image_permitted or not asset.doc_text.strip():
            raise ComparisonError("the frozen asset lacks a permitted image or document")
        if texts.setdefault(asset.concept_id, asset.doc_text) != asset.doc_text:
            raise ComparisonError("the frozen concept has multiple document texts")
    if (
        len({asset.asset_id for asset in assets}) != len(assets)
        or len({asset.sha256 for asset in assets}) != len(assets)
        or len({query.query_id for query in queries}) != len(queries)
        or len(set(texts.values())) != len(texts)
        or {query.concept_id for query in queries} != texts.keys()
        or not confirm
        or confirm & set(split["fit"])
        or confirm | set(split["fit"]) != texts.keys()
        or any(not query.text.strip() for query in queries)
        or (len(assets), len(queries), len(texts))
        != (freeze["counts"]["assets"], freeze["counts"]["queries"], freeze["counts"]["concepts"])
    ):
        raise ComparisonError("the frozen corpus, query IDs or split are inconsistent")
    return assets, queries, confirm, texts


def check_rights(
    root: Path, corpus: CorpusSettings, expected: Sequence[ReferenceAsset]
) -> tuple[Path, str]:
    pin = corpus.rights_profile
    class_uses = parse_rights_class_uses(json.loads(pinned_bytes(root, corpus.rights_class_uses)))
    rights_profile = local_path(root, pin.path, exists=True)
    settings = load_runtime_settings(rights_profile, root, encoded=pinned_bytes(root, pin)).settings
    knowledge = settings.knowledge
    if knowledge is None:
        raise ComparisonError("rights profile needs a knowledge store")
    store = knowledge.store
    db = local_path(root, store.database_path, exists=True)
    blobs = local_path(root, store.blob_root, exists=True, file=False)
    wal = local_path(root, str(db.relative_to(root).as_posix()) + "-wal", exists=False)
    if wal.exists() and wal.stat().st_size:
        raise ComparisonError("use a quiescent knowledge DB with no pending WAL")
    with closing(
        SqliteDriver(store.sqlite_policy).connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)
    ) as db_connection:
        rows = db_connection.execute(
            "SELECT r.record_json FROM knowledge_heads h "
            "JOIN knowledge_records r ON h.version_id = r.version_id "
            "WHERE r.record_kind IN ('asset', 'rights_policy')"
        )
        records = [KnowledgeRecord.model_validate_json(row[0]) for row in rows]
    active_assets = {}
    active_policies = {}
    for record in records:
        if record.lifecycle_state != "active" or record.review.state != "approved":
            continue
        if (
            isinstance(record.payload, AssetPayload)
            and record.payload.asset.lifecycle_state == "active"
        ):
            active_assets[record.payload.asset.asset_id] = record.payload.asset
        elif isinstance(record.payload, RightsPolicyPayload):
            active_policies[record.record_id] = record.payload.rights_policy
    now = datetime.now(UTC)
    for item in expected:
        asset = active_assets.get(item.asset_id)
        policy = None if asset is None else active_policies.get(asset.rights_policy_id)
        if (
            asset is None
            or asset.sha256 != item.sha256
            or asset.content_type != item.content_type
            or policy is None
            or policy.license_id != item.license_id
            or policy.decision_for(RightsAction.INDEX_TEXT) != RightsDecision.GRANTED
            or (
                policy.expires_at is not None
                and (policy.expires_at.utcoffset() is None or policy.expires_at <= now)
            )
            or not class_permits(policy, RightsClassUse.TEXT_INDEX, class_uses)
            or not class_permits(policy, RightsClassUse.IMAGE_INDEX, class_uses)
        ):
            raise ComparisonError(f"current rights or approval refused asset {item.asset_id}")
    return blobs, now.isoformat()


def decode_bound_image(
    root: Path, blobs: Path, asset: object, settings: RuntimeSettings
) -> EmbeddingImage:
    if not isinstance(asset, ReferenceAsset):
        raise ComparisonError("image input must be a frozen asset, with no URL or path")
    path = blobs / asset.sha256[:2] / asset.sha256
    data = read_bounded_project_file(path, project_root=root, max_bytes=settings.max_image_bytes)
    if digest(data) != asset.sha256:
        raise ComparisonError(f"asset digest does not match: {asset.asset_id}")
    return decode_embedding_image(
        EncodedEmbeddingImage(asset.content_type, data, asset.sha256),
        EmbeddingImageLimits(
            1, settings.max_image_bytes, settings.max_image_pixels, frozenset(settings.media_types)
        ),
        alpha_on_white=True,
    )


def normalized(vectors: Sequence[Vector], dimensions: int) -> Matrix:
    matrix = np.asarray(vectors, dtype=np.float32)
    if matrix.ndim != 2 or matrix.shape[1] != dimensions or not np.isfinite(matrix).all():
        raise ComparisonError("embedding dimensions or numeric values are invalid")
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    if not np.isfinite(norms).all() or np.any(norms <= 0):
        raise ComparisonError("embeddings must have positive finite norms")
    return np.asarray(matrix / norms, dtype=np.float32)


def rank_metrics(
    scores: Matrix,
    concepts: Sequence[str],
    targets: Sequence[tuple[str, str]],
    rows: Iterable[int],
    cutoffs: Sequence[int],
) -> dict[str, Any]:
    hits = dict.fromkeys(cutoffs, 0)
    coverage = dict.fromkeys(cutoffs, 0.0)
    n = 0
    for row in rows:
        positives = {i for i, (_, concept) in enumerate(targets) if concept == concepts[row]}
        if not positives:
            raise ComparisonError("a benchmark row has no relevant target")
        ranked = sorted(range(len(targets)), key=lambda i: (-float(scores[row, i]), targets[i][0]))
        for k in cutoffs:
            found = len(positives.intersection(ranked[:k]))
            hits[k] += int(found > 0)
            coverage[k] += found / len(positives)
        n += 1
    return {
        "n": n,
        "hits": {str(k): hits[k] for k in cutoffs},
        "hit_rate": {str(k): hits[k] / n if n else None for k in cutoffs},
        "mean_relevant_fraction": {str(k): coverage[k] / n if n else None for k in cutoffs},
    }


def measure_retrieval(
    q: Matrix,
    images: Matrix,
    docs: Matrix,
    queries: Sequence[Query],
    assets: Sequence[ReferenceAsset],
    concepts: Sequence[str],
    confirm: set[str],
    cutoffs: Sequence[int],
) -> dict[str, Any]:
    report = {}
    for direction, scores, sources, targets in (
        (
            "text_to_image",
            q @ images.T,
            [x.concept_id for x in queries],
            [(x.asset_id, x.concept_id) for x in assets],
        ),
        (
            "image_to_text",
            images @ docs.T,
            [x.concept_id for x in assets],
            [(x, x) for x in concepts],
        ),
    ):
        report[direction] = {
            "all": rank_metrics(scores, sources, targets, range(len(sources)), cutoffs),
            "confirm": rank_metrics(
                scores,
                sources,
                targets,
                (i for i, c in enumerate(sources) if c in confirm),
                cutoffs,
            ),
        }
        if direction == "text_to_image":
            report[direction]["language"] = {
                language: rank_metrics(
                    scores,
                    sources,
                    targets,
                    (i for i, row in enumerate(queries) if row.language == language),
                    cutoffs,
                )
                for language in sorted({row.language for row in queries})
            }
    return report


def validate_eos(token_ids: Sequence[int], *, eos: int, max_tokens: int) -> None:
    if not token_ids or len(token_ids) > max_tokens:
        raise ComparisonError("candidate text exceeds the token budget")
    if token_ids[-1] != eos or token_ids.count(eos) != 1:
        raise ComparisonError("candidate text requires one terminal EOS")


def worker_environment(root: Path, cache: Path, temp: Path) -> dict[str, str]:
    # Inherit only OS loader essentials and prepend the source tree for the spawned script.
    # PROGRAMFILES: on Windows nvidia-smi exits 255 "Failed to initialize NVML" without it
    # (measured 2026-12-04), which fails the baseline's GPU inventory probe.
    inherited = {
        "PATH",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "PROGRAMFILES",
        "LD_LIBRARY_PATH",
    }
    env = {key: value for key, value in os.environ.items() if key.upper() in inherited}
    env.update(
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONPATH=(root / "src").as_posix(),
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
        HF_HUB_DISABLE_UPDATE_CHECK="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        HF_HOME=str(cache),
        HF_HUB_CACHE=str(cache / "hub"),
        HF_ASSETS_CACHE=str(cache / "assets"),
        HF_XET_CACHE=str(cache / "xet"),
        HF_MODULES_CACHE=str(cache / "modules"),
        HF_TOKEN_PATH=str(cache / "absent-token"),
        XDG_CACHE_HOME=str(cache / "xdg"),
        TORCH_HOME=str(cache / "torch"),
        TORCH_EXTENSIONS_DIR=str(cache / "extensions"),
        CUDA_CACHE_PATH=str(cache / "cuda"),
        TRITON_CACHE_DIR=str(cache / "triton"),
        TEMP=str(temp),
        TMP=str(temp),
        TMPDIR=str(temp),
    )
    return env


def deny_worker_egress(event: str, _args: tuple[object, ...]) -> None:
    if event.startswith("socket.") and event != "socket.__new__":
        raise ComparisonError("network operations are disabled in the offline comparison worker")


def arm_worker_egress() -> None:
    # On Windows Torch's platform.machine() uses uname's cached hostname lookup.
    platform.uname()
    sys.addaudithook(deny_worker_egress)


def require_decoded_image(item: object) -> EmbeddingImage:
    if not isinstance(item, EmbeddingImage):
        raise ComparisonError("model image input must be decoded in memory")
    return item


def load_candidate(arm: CandidateSettings, snapshot: Path, torch: Any, device: Any) -> Encode:
    transformers = importlib.import_module("transformers")
    dtype = getattr(torch, arm.dtype)
    model, info = transformers.AutoModel.from_pretrained(
        str(snapshot),
        local_files_only=True,
        trust_remote_code=True,
        use_safetensors=True,
        dtype=dtype,
        output_loading_info=True,
    )
    if any(
        info.get(key)
        for key in ("missing_keys", "unexpected_keys", "mismatched_keys", "error_msgs")
    ):
        raise ComparisonError("candidate checkpoint did not match the reviewed model")
    if model.config.projection_dim != arm.dimensions:
        raise ComparisonError("candidate projection dimension differs from its profile")
    model = model.eval().to(device)
    tokenizer = transformers.AutoTokenizer.from_pretrained(
        str(snapshot), local_files_only=True, trust_remote_code=False
    )
    processor = transformers.AutoImageProcessor.from_pretrained(
        str(snapshot),
        local_files_only=True,
        trust_remote_code=True,
        size=arm.image_size,
        transform=arm.transform,
        use_cv2_resize=arm.use_cv2_resize,
    )
    if tokenizer.eos_token_id != model.config.eos_token_id or tokenizer.eos_token_id is None:
        raise ComparisonError("tokenizer and checkpoint EOS IDs differ")
    reserved = tuple(token for token in tokenizer.all_special_tokens if token)

    async def encode(role: Role, item: str | EmbeddingImage) -> Vector:
        with torch.inference_mode():
            if role == "image":
                image = require_decoded_image(item)
                pixels = processor(image.pixels)["pixel_values"]
                features = model.get_image_features(
                    [pixel.to(device=device, dtype=dtype) for pixel in pixels]
                    if isinstance(pixels, list)
                    else pixels.to(device=device, dtype=dtype)
                )
            else:
                if not isinstance(item, str) or any(token in item for token in reserved):
                    raise ComparisonError("candidate requires text without reserved special tokens")
                tokens = tokenizer(
                    item, truncation=False, add_special_tokens=True, return_tensors="pt"
                )
                validate_eos(
                    tokens.input_ids[0].tolist(),
                    eos=tokenizer.eos_token_id,
                    max_tokens=arm.max_text_tokens,
                )
                features = model.get_text_features(
                    tokens.input_ids.to(device), tokens.attention_mask.to(device)
                )
        return [float(value) for value in features[0].float().cpu().tolist()]

    return encode


def latency_summary(samples: Sequence[float], percentiles: Sequence[int]) -> dict[str, float]:
    return {f"p{p}": float(np.percentile(samples, p)) for p in percentiles}


async def run_worker(root: Path, profile: ComparisonProfile, label: str) -> dict[str, Any]:
    arm_worker_egress()
    assets, queries, confirm, texts = load_corpus(root, profile.corpus)
    blobs, rights_at = check_rights(root, profile.corpus, assets)
    runtime = profile.runtime
    arm = next((arm for arm in profile.candidates if arm.label == label), None)
    if arm is None and label != "baseline":
        raise ComparisonError("unknown comparison arm")

    settings = None
    if arm is None:
        from image_correction.resources import initialize_owned_torch_precision

        baseline = profile.baseline_profile
        resolved = load_runtime_settings(
            local_path(root, baseline.path, exists=True), root, encoded=pinned_bytes(root, baseline)
        )
        settings, _api = assemble_embedding_service_settings(resolved)
        if (
            settings.family != "qwen3_vl_embedding"
            or "image" not in settings.modalities
            or settings.allow_download
            or any(candidate.dimensions != settings.dimensions for candidate in profile.candidates)
        ):
            raise ComparisonError("baseline must be the pinned offline Qwen VL construction")
        settings = settings.model_copy(
            update={
                "cache_path": Path(os.environ["HF_HUB_CACHE"]),
                "temp_path": Path(os.environ["TMP"]),
            }
        )
        initialize_owned_torch_precision((settings.allow_tf32,), "embedding_server")
    candidate = None if arm is None else verify_candidate(root, arm)

    torch = importlib.import_module("torch")
    device = torch.device(f"cuda:{runtime.gpu_id}")
    free, total = torch.cuda.mem_get_info(device)
    if (
        free < runtime.minimum_free_vram_bytes
        or runtime.max_allocator_bytes > total
        or runtime.max_allocator_bytes > free
    ):
        raise ComparisonError("the selected GPU cannot meet the configured memory bounds")
    torch.cuda.set_per_process_memory_fraction(runtime.max_allocator_bytes / total, device)
    torch.cuda.reset_peak_memory_stats(device)
    started = time.perf_counter()
    close: Callable[[], Awaitable[None]] | None = None
    identity: dict[str, Any]
    if settings is not None:
        from image_correction.qwen3_vl_embedding_backend import (
            TransformersQwen3VLEmbeddingBackendFactory,
        )

        dimensions = settings.dimensions
        backend = await TransformersQwen3VLEmbeddingBackendFactory()(
            settings, device_id=f"CUDA{runtime.gpu_id}"
        )
        close = backend.aclose

        async def encode_qwen(role: Role, item: str | EmbeddingImage) -> Vector:
            if role == "image":
                require_decoded_image(item)
            return list((await backend.encode_role((item,), role=role)).vectors[0])

        encode: Encode = encode_qwen
        identity = {
            "repository": settings.model,
            "revision": settings.revision,
            "dtype": settings.dtype,
        }
    else:
        assert arm is not None and candidate is not None
        snapshot, manifest = candidate
        dimensions = arm.dimensions
        encode = load_candidate(arm, snapshot, torch, device)
        identity = {
            "repository": manifest.repository,
            "revision": manifest.revision,
            "dtype": arm.dtype,
            "manifest_sha256": REVIEWED_MANIFEST_SHA256,
            "image_preset": {
                "transform": arm.transform,
                "size": arm.image_size,
                "use_cv2_resize": arm.use_cv2_resize,
            },
        }

    def memory() -> dict[str, int]:
        return {
            "allocated_bytes": int(torch.cuda.max_memory_allocated(device)),
            "reserved_bytes": int(torch.cuda.max_memory_reserved(device)),
        }

    phases: tuple[tuple[Role, list[tuple[str, str | ReferenceAsset]]], ...] = (
        ("query", [(row.query_id, row.text) for row in queries]),
        ("document", list(texts.items())),
        ("image", [(asset.asset_id, asset) for asset in assets]),
    )
    vectors: dict[str, Matrix] = {}
    latency: dict[str, Any] = {}
    try:
        torch.cuda.synchronize(device)
        load_seconds = time.perf_counter() - started
        free_after_load, total_after_load = torch.cuda.mem_get_info(device)
        load_peak = memory()
        torch.cuda.reset_peak_memory_stats(device)
        for role, inputs in phases:

            async def one(value: str | ReferenceAsset, current_role: Role = role) -> Vector:
                item = (
                    decode_bound_image(root, blobs, value, runtime)
                    if current_role == "image"
                    else value
                )
                if isinstance(item, ReferenceAsset):
                    raise ComparisonError("text phase received an asset")
                return await encode(current_role, item)

            first_start = time.perf_counter()
            for i in range(runtime.warmup_items_per_role):
                await one(inputs[i % len(inputs)][1])
                torch.cuda.synchronize(device)
                if i == 0:
                    latency[role] = {"first_seconds": time.perf_counter() - first_start}
            role_vectors = []
            samples = {}
            for i, (key, value) in enumerate(inputs, start=1):
                torch.cuda.synchronize(device)
                tick = time.perf_counter()
                role_vectors.append(await one(value))
                torch.cuda.synchronize(device)
                samples[key] = time.perf_counter() - tick
                if i % runtime.cooldown_every_items == 0:
                    await asyncio.sleep(runtime.cooldown_seconds)
            latency[role].update(
                n=len(samples),
                warm_seconds=latency_summary(list(samples.values()), runtime.latency_percentiles),
                per_item_seconds=samples,
            )
            vectors[role] = normalized(role_vectors, dimensions)
        inference_peak = memory()
    finally:
        if close is not None:
            await close()

    return {
        "identity": identity,
        "dimensions": dimensions,
        "rights_checked_at": rights_at,
        "torch": torch.__version__,
        "device": torch.cuda.get_device_name(device),
        "load_seconds": load_seconds,
        "latency": latency,
        "vram": {
            "total_bytes": total,
            "free_before_load_bytes": free,
            "free_after_load_bytes": free_after_load,
            "device_used_after_load_bytes": total_after_load - free_after_load,
            "load_peak": load_peak,
            "inference_peak": inference_peak,
            "load_inclusive_peak": {
                key: max(value, inference_peak[key]) for key, value in load_peak.items()
            },
        },
        "metrics": measure_retrieval(
            vectors["query"],
            vectors["image"],
            vectors["document"],
            queries,
            assets,
            list(texts),
            confirm,
            profile.k,
        ),
    }


def run_workers(
    labels: Sequence[str],
    command: Callable[[str], list[str]],
    *,
    root: Path,
    environment: Mapping[str, str],
    timeout: float,
    run: Callable[..., Any] = subprocess.run,
) -> None:
    for label in labels:
        # subprocess.run waits for exit and reaps its owned child, including on timeout.
        run(command(label), cwd=root, env=environment, timeout=timeout, check=True)


def paired_deltas(arms: Mapping[str, Any]) -> dict[str, Any]:
    baseline = arms["baseline"]["metrics"]
    return {
        label: {
            direction: {
                split: {
                    metric: {
                        k: score - baseline[direction][split][metric][k]
                        for k, score in reports[split][metric].items()
                    }
                    for metric in ("hit_rate", "mean_relevant_fraction")
                }
                for split in ("all", "confirm")
            }
            for direction, reports in arm["metrics"].items()
        }
        for label, arm in arms.items()
        if label != "baseline"
    }


def run_comparison(root: Path, path: Path, profile: ComparisonProfile, profile_hash: str) -> Path:
    pinned_bytes(root, profile.baseline_profile)
    for arm in profile.candidates:
        verify_candidate(root, arm)
    settings = profile.runtime
    cache = local_path(root, settings.cache_directory, exists=False, file=False)
    temp = local_path(root, settings.temp_directory, exists=False, file=False)
    output_root = local_path(root, settings.output_directory, exists=False, file=False)
    lease = local_path(root, settings.lease_directory, exists=False, file=False)
    for parent in (cache, temp):
        parent.mkdir(parents=True, exist_ok=True)
    output_root.mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix="attempt-", dir=output_root))
    labels = ["baseline", *(arm.label for arm in profile.candidates)]
    manager = GpuLeaseManager(
        GpuLeasePolicy("host_lease", lease, settings.lease_timeout_seconds, EMBEDDING_LEASE_LABEL)
    )
    started = time.perf_counter()
    with (
        manager.acquire((settings.gpu_id,)),
        tempfile.TemporaryDirectory(dir=cache) as run_cache,
        tempfile.TemporaryDirectory(dir=temp) as run_temp,
    ):

        def command(label: str) -> list[str]:
            arm_cache = Path(run_cache) / label
            arm_temp = Path(run_temp) / label
            arm_cache.mkdir()
            arm_temp.mkdir()
            return [
                sys.executable,
                "-B",
                str(Path(__file__).resolve()),
                "--profile",
                path.relative_to(root).as_posix(),
                "--worker",
                label,
                "--profile-sha256",
                profile_hash,
                "--cache",
                str(arm_cache.relative_to(root)),
                "--temp",
                str(arm_temp.relative_to(root)),
                "--attempt",
                output.relative_to(root).as_posix(),
            ]

        run_workers(
            labels,
            command,
            root=root,
            environment=worker_environment(root, Path(run_cache), Path(run_temp)),
            timeout=settings.worker_timeout_seconds,
        )
        arms = {label: json.loads((output / f"{label}.json").read_bytes()) for label in labels}
    report = {
        "schema": "multimodal-embedding-comparison-v2",
        "profile_sha256": profile_hash,
        "freeze_sha256": profile.corpus.freeze.sha256,
        "arms": arms,
        "metric_delta_from_baseline": paired_deltas(arms),
        "wall_seconds": time.perf_counter() - started,
    }
    report_path = output / "comparison.json"
    report_path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return report_path


def main(argv: Sequence[str] | None = None) -> int:
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify-only", action="store_true")
    mode.add_argument("--worker", help=argparse.SUPPRESS)
    parser.add_argument("--profile-sha256", help=argparse.SUPPRESS)
    parser.add_argument("--cache", help=argparse.SUPPRESS)
    parser.add_argument("--temp", help=argparse.SUPPRESS)
    parser.add_argument("--attempt", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    path = local_path(root, args.profile, exists=True)
    raw = path.read_bytes()
    profile = parse_profile(raw)
    if args.verify_only:
        for arm in profile.candidates:
            _, manifest = verify_candidate(root, arm)
            print(f"{arm.label}: verified {len(manifest.files)} files at {manifest.revision}")
    elif args.worker is not None:
        if (
            args.profile_sha256 != digest(raw)
            or args.worker not in {"baseline", *(arm.label for arm in profile.candidates)}
            or not args.cache
            or not args.temp
            or not args.attempt
            or os.environ.get("HF_HUB_OFFLINE") != "1"
        ):
            raise ComparisonError("invalid offline worker invocation")
        cache = local_path(root, args.cache.replace("\\", "/"), exists=True, file=False)
        temp = local_path(root, args.temp.replace("\\", "/"), exists=True, file=False)
        output_root = local_path(root, profile.runtime.output_directory, exists=True, file=False)
        output = local_path(root, args.attempt, exists=True, file=False)
        if output.parent != output_root or not output.name.startswith("attempt-"):
            raise ComparisonError("invalid comparison attempt directory")
        os.environ.update(worker_environment(root, cache, temp))
        result = asyncio.run(run_worker(root, profile, args.worker))
        with (output / f"{args.worker}.json").open("x", encoding="utf-8") as stream:
            json.dump(result, stream, indent=2, allow_nan=False)
    else:
        print(run_comparison(root, path, profile, digest(raw)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
