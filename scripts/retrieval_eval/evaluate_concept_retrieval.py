"""Concept-retrieval evaluation CLI (R3-CONCEPT-RETRIEVAL; R-258, R-261).

Subcommands:

- ``import-base`` / ``import-queries``: convert the Gemini output into a bound store set.
- ``split``: a seeded cluster split into ``fit`` and ``confirm`` (N059 step 4).
- ``embed``: run under the embedding family's own interpreter (``.venv`` for Qwen3,
  ``.venv-embedding-gemma2`` for EmbeddingGemma 2) through the family backend factory the
  managed embedding service wraps; it writes the vector cache and nothing else.
- ``evaluate``: run in ``.venv``; vectors come only from the cache, the snapshot and the
  scorer are the production ``reference_retrieval`` code, and acceptance is the
  ``knowledge_auto_bundles.resolve_keyword`` rule without its rights gates (top-1 of the
  pool whose raw cosine reaches ``auto_bundle.min_dense_cosine``).
- ``evaluate-windows``: the same inputs scored per ``word_windows`` mention window, with
  the dense, lexical and RRF-fused stages of ``window_stage`` and its provisional
  acceptance (no reranker yet) at the per-stage floors of an ``acceptance`` profile bound
  to the query score identity. Windows are scored in bulk by ``window_scoring`` and
  every ``--production-check-every``-th unique text is compared with the production
  scorer. ``embed`` with the window arguments fills those vectors.
- ``fit-floors``: ``acceptance.fit_floor`` per stage on the fit side of one
  ``evaluate-windows`` run; writes ``acceptance/<id>/acceptance.yaml`` bound to the run.
- ``leak-check``: word n-grams shared by a reference text file and generated rows.
- ``rerank-pool``: the reranker over one stage's candidate pool of an ``evaluate-windows``
  run, in-process under the host GPU lease (``rerank_pool``), with the (d) entailment pass.
- ``fit-entailment-floor``: the (d) floor fitted on a fit-side ``rerank-pool`` run, with
  acceptance, false concepts and abstention at it (``entailment_fit``).
- ``restore-prompts``: diacritics restoration of the unaccented prompts of one side, in
  process under the host GPU lease (``restore_prompts``); ``embed`` and
  ``evaluate-windows`` read it with ``--restorations``.

Every path is resolved and must stay inside the project root; every written file lives
under ``runs/retrieval-eval/``, and an existing output directory is never overwritten.
Nothing here opens a ``sealed`` set unless the operator passes its path.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import hashlib
import json
import platform
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from image_correction.concept_window_stage import (
    STAGES,
    WindowBest,
    WindowSettings,
    accept,
    check_channel_weights,
    fused_group_top,
    lexical_texts,
    plan_windows,
    stage_rankings,
    whole_prompt_ranking,
    window_texts,
)

from .acceptance import (
    ACCEPTANCE_SCHEMA,
    AcceptanceProfile,
    FitSettings,
    fit_floor,
    fit_items,
    fit_record,
    load_acceptance_profile,
    profile_text,
)
from .metrics import (
    clopper_pearson_upper,
    concept_clusters,
    folded_words,
    jaccard,
    latency_summary,
    leak_matches,
    nearest_rank,
    rank_metrics,
    rate_with_bounds,
    split_by_cluster,
)
from .store import (
    CONCEPTS_NAME,
    ID_PATTERN,
    QUERIES_NAME,
    Concept,
    Query,
    convert_gemini_base,
    convert_gemini_queries,
    duplicate_text_groups,
    inside,
    load_base,
    load_queries,
    load_real_concepts,
    parse_jsonl,
    resolve_root,
    screen_mock_base,
    screen_queries,
    sha256_bytes,
    store_root,
    validate_base,
    validate_queries,
    write_bound,
)

if TYPE_CHECKING:
    from image_correction.concept_window_scoring import ProductionCheck, WindowScorer
    from image_correction.diacritics_restoration import RestorerIdentity

SPLIT_NAME = "split.json"
REPORT_NAME = "report.json"
PER_QUERY_NAME = "per_query.jsonl"
SNAPSHOT_NAME = "snapshot.sqlite3"
ACCEPTANCE_NAME = "acceptance.yaml"
SIDES = ("fit", "confirm")
# Protocol-bound outcome labels of one query under single top-1 acceptance.
CORRECT = "correct"
WRONG = "wrong"
OPTIONAL = "optional"
FORBID_HIT = "forbid_hit"
NO_CONCEPT = "no_concept"
ABSTAINED = "abstained"
FALSE_ACCEPT = "false_accept"
# Protocol-bound slice name of decision 370: negation prompts in the scripts listed by
# --uncovered-script-languages, reported apart from every gated aggregate.
UNCOVERED_SCRIPT = "uncovered_script"


class EvaluationError(RuntimeError):
    """The evaluation refused its inputs."""


def _identifier(value: str) -> str:
    if not ID_PATTERN.fullmatch(value):
        raise argparse.ArgumentTypeError(
            "ids are 1-128 ASCII letters, digits, '_', '.' or '-', starting alphanumeric"
        )
    return value


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return parsed


def _open_unit_float(value: str) -> float:
    parsed = float(value)
    if not 0.0 < parsed < 1.0:
        raise argparse.ArgumentTypeError("must be a number strictly between 0 and 1")
    return parsed


def _unit_float(value: str) -> float:
    parsed = float(value)
    if not 0.0 <= parsed <= 1.0:
        raise argparse.ArgumentTypeError("must be a number from 0 to 1")
    return parsed


def _positive_float(value: str) -> float:
    parsed = float(value)
    if not parsed > 0.0 or parsed == float("inf"):
        raise argparse.ArgumentTypeError("must be a finite positive number")
    return parsed


def _non_negative_float(value: str) -> float:
    parsed = float(value)
    if not parsed >= 0.0 or parsed == float("inf"):
        raise argparse.ArgumentTypeError("must be a finite number >= 0")
    return parsed


def _boolean(value: str) -> bool:
    if value not in ("true", "false"):
        raise argparse.ArgumentTypeError("must be true or false")
    return value == "true"


def _window_settings(arguments: argparse.Namespace) -> WindowSettings | None:
    """A model-quote count limit; linguistic window controls are retired."""
    if any(
        getattr(arguments, key, None) is not None
        for key in (
            "window_max_words",
            "window_max_unspaced_characters",
            "include_whole_prompt",
            "lexical_input",
        )
    ):
        raise EvaluationError("raw keyword-window options are retired; supply --model-mentions")
    limit = arguments.max_windows_per_prompt
    if limit is None:
        if getattr(arguments, "model_mentions", None) is not None:
            raise EvaluationError("--model-mentions needs --max-windows-per-prompt")
        return None
    if getattr(arguments, "model_mentions", None) is None:
        raise EvaluationError("model reading is missing: --model-mentions is required")
    return WindowSettings(max_windows=limit)


@dataclass(frozen=True)
class RecordedMentions:
    path: Path
    sha256: str
    quotes: Mapping[str, tuple[str, ...]]


def _recorded_mentions(arguments: argparse.Namespace, root: Path) -> RecordedMentions:
    """Snapshot the recorded model input once; its hash binds the actual consumed bytes."""
    source = getattr(arguments, "model_mentions", None)
    if source is None:
        raise EvaluationError("model reading is missing: --model-mentions is required")
    path = inside(root, source)
    cached = getattr(arguments, "_recorded_mentions", None)
    if cached is not None:
        if not isinstance(cached, RecordedMentions) or cached.path != path:
            raise EvaluationError("model mention source changed within the command")
        return cached
    raw = path.read_bytes()
    rows = parse_jsonl(raw, "model mentions")
    readings: dict[str, tuple[str, ...]] = {}
    for row in rows:
        if set(row) != {"prompt_sha256", "quotes"}:
            raise EvaluationError("model mention row has invalid fields")
        digest, quotes = row["prompt_sha256"], row["quotes"]
        if (
            not isinstance(digest, str)
            or len(digest) != 64
            or any(char not in "0123456789abcdef" for char in digest)
            or digest in readings
            or not isinstance(quotes, list)
            or any(not isinstance(quote, str) for quote in quotes)
        ):
            raise EvaluationError("model mention row has invalid binding or quotes")
        readings[digest] = tuple(quotes)
    result = RecordedMentions(path, sha256_bytes(raw), MappingProxyType(readings))
    arguments._recorded_mentions = result
    return result


def _recorded_quotes(arguments: argparse.Namespace, root: Path, text: str) -> tuple[str, ...]:
    """Read only the explicitly supplied model quotes for this exact input digest."""
    readings = _recorded_mentions(arguments, root).quotes
    wanted = sha256_bytes(text.encode("utf-8"))
    if wanted not in readings:
        raise EvaluationError("model reading is missing for this prompt digest")
    return readings[wanted]


def _file_sha256(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _write_new_json(directory: Path, name: str, payload: Mapping[str, Any]) -> Path:
    directory.mkdir(parents=True, exist_ok=False)
    target = directory / name
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    return target


def _base_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument(
        "--real-database",
        type=Path,
        required=True,
        help="the keyword-folder database read through the kb-import infor.txt parser",
    )
    parser.add_argument("--infor-max-bytes", type=_positive_int, required=True)
    parser.add_argument("--infor-max-description-characters", type=_positive_int, required=True)


def _load_base(
    arguments: argparse.Namespace, root: Path
) -> tuple[tuple[Concept, ...], dict[str, Any]]:
    return load_base(
        root,
        arguments.base,
        arguments.real_database,
        max_bytes=arguments.infor_max_bytes,
        max_description_characters=arguments.infor_max_description_characters,
    )


def command_import_base(arguments: argparse.Namespace) -> dict[str, Any]:
    root = resolve_root(arguments.project_root)
    gemini_out = inside(root, arguments.gemini_out)
    real = load_real_concepts(
        inside(root, arguments.real_database),
        max_bytes=arguments.infor_max_bytes,
        max_description_characters=arguments.infor_max_description_characters,
    )
    screened = screen_mock_base(
        convert_gemini_base(gemini_out, author=arguments.author),
        (concept.concept_id for concept in real),
    )
    concepts = validate_base(screened.rows, real)
    target = inside(root, store_root(root) / "base" / arguments.base_id, base=store_root(root))
    sources = {path.name: _file_sha256(path) for path in sorted(gemini_out.glob("*.jsonl"))}
    manifest = write_bound(
        target,
        CONCEPTS_NAME,
        screened.rows,
        {
            "base_id": arguments.base_id,
            "author": arguments.author,
            "source_sha256": sources,
            "excluded": screened.excluded,
            "id_resolution": screened.resolved,
        },
    )
    return {
        "base": str(target),
        "mock_concepts": len(screened.rows),
        "all_concepts": len(concepts),
        "excluded": screened.excluded,
        "id_resolution": screened.resolved,
        "sha256": manifest["sha256"],
    }


def command_import_queries(arguments: argparse.Namespace) -> dict[str, Any]:
    root = resolve_root(arguments.project_root)
    concepts, base_manifest = _load_base(arguments, root)
    gemini_out = inside(root, arguments.gemini_out)
    screened = screen_queries(
        convert_gemini_queries(gemini_out), (concept.concept_id for concept in concepts)
    )
    queries = validate_queries(screened.rows, concepts)
    target = inside(root, store_root(root) / "queries" / arguments.set_id, base=store_root(root))
    sources = {path.name: _file_sha256(path) for path in sorted(gemini_out.glob("*.jsonl"))}
    manifest = write_bound(
        target,
        QUERIES_NAME,
        screened.rows,
        {
            "set_id": arguments.set_id,
            "base_sha256": base_manifest["sha256"],
            "source_sha256": sources,
            "excluded": screened.excluded,
            "id_resolution": screened.resolved,
        },
    )
    return {
        "queries": str(target),
        "count": len(queries),
        "excluded": screened.excluded,
        "id_resolution": screened.resolved,
        "sha256": manifest["sha256"],
    }


def command_split(arguments: argparse.Namespace) -> dict[str, Any]:
    root = resolve_root(arguments.project_root)
    concepts, base_manifest = _load_base(arguments, root)
    queries, query_manifest = load_queries(root, arguments.queries, concepts)
    split = split_by_cluster(
        concepts, queries, seed=arguments.seed, fit_fraction=arguments.fit_fraction
    )
    target = inside(root, store_root(root) / "splits" / arguments.split_id, base=store_root(root))
    payload = {
        "split_id": arguments.split_id,
        "seed": arguments.seed,
        "fit_fraction": arguments.fit_fraction,
        "base_sha256": base_manifest["sha256"],
        "queries_sha256": query_manifest["sha256"],
        **asdict(split),
    }
    _write_new_json(target, SPLIT_NAME, payload)
    sides = [split.query_side[query.query_id] for query in queries]
    return {
        "split": str(target / SPLIT_NAME),
        "clusters": split.clusters,
        "largest_cluster": split.largest_cluster,
        "fit_concepts": split.fit_concepts,
        "confirm_concepts": split.confirm_concepts,
        "fit_queries": sides.count("fit"),
        "confirm_queries": sides.count("confirm"),
    }


def _knowledge_settings(root: Path, profile: Path) -> Any:
    from image_correction.config import load_runtime_settings
    from image_correction.knowledge_runtime import assemble_knowledge_runtime_settings

    knowledge = assemble_knowledge_runtime_settings(load_runtime_settings(profile, root))
    if knowledge.managed_embedding is None:
        raise EvaluationError("the profile must configure a managed_local embedding")
    return knowledge


def _embedding_gpu_sharing(root: Path, profile: Path) -> Any:
    """The lease view of the profile's embedding binding (the runtime settings drop it).

    A service profile carries it under ``embedding.engine``, a knowledge profile under
    ``knowledge.embedding`` (both from ``resources.share`` and ``gpu_lease``); the managed
    embedding server picks the binding the same way (``leased_embedding_backend_factory``).
    """

    from image_correction.config import load_runtime_settings

    settings = load_runtime_settings(profile, root).settings
    if settings.embedding is not None:
        return settings.embedding.engine.gpu_sharing
    return None if settings.knowledge is None else settings.knowledge.embedding.gpu_sharing


def _texts_to_embed(
    arguments: argparse.Namespace, root: Path, text_projection: str
) -> tuple[list[str], list[str]]:
    from .vectors import concept_text

    concepts, base_manifest = _load_base(arguments, root)
    documents = sorted({concept_text(concept, text_projection) for concept in concepts})
    windows = _window_settings(arguments)
    if arguments.restorations is not None and (windows is None or len(arguments.queries) != 1):
        raise EvaluationError("--restorations needs the window arguments and one --queries set")
    restorer = _consumer_restorer(arguments, root)
    queries: set[str] = set()
    for directory in arguments.queries:
        loaded, query_manifest = load_queries(root, directory, concepts)
        queries |= {query.text for query in loaded}
        # Window texts are queries too: same instruction, same score identity.
        if windows is not None:
            texts = [query.text for query in loaded]
            queries |= window_texts(
                texts,
                windows,
                model_quotes={text: _recorded_quotes(arguments, root, text) for text in texts},
            )
        if restorer is not None and windows is not None:
            texts = list(
                _restored_texts(
                    root, arguments.restorations, base_manifest, query_manifest, loaded, restorer
                )
            )
            queries |= window_texts(
                texts,
                windows,
                model_quotes={text: _recorded_quotes(arguments, root, text) for text in texts},
            )
    return sorted(queries), documents


def _consumer_restorer(arguments: argparse.Namespace, root: Path) -> RestorerIdentity | None:
    """The restorer identity a restorations run must carry: the consumer's own profile
    (None without ``--restorations``; a profile without a run is refused, never ignored)."""

    from image_correction.diacritics_restoration import load_restorer_profile

    if arguments.restorations is None:
        if arguments.restorer_profile is not None:
            raise EvaluationError("--restorer-profile needs --restorations")
        return None
    if arguments.restorer_profile is None:
        raise EvaluationError("--restorations needs --restorer-profile")
    return load_restorer_profile(root, arguments.restorer_profile).identity


def _restored_texts(
    root: Path,
    run_id: str,
    base_manifest: Mapping[str, Any],
    query_manifest: Mapping[str, Any],
    queries: Sequence[Query],
    restorer: RestorerIdentity,
) -> list[str]:
    from .restore_prompts import load_restorations

    _, _, rows = load_restorations(
        root,
        run_id,
        base_manifest["sha256"],
        query_manifest["sha256"],
        {query.query_id: query.text for query in queries},
        restorer=restorer,
    )
    return sorted(row["restored_text"] for row in rows.values() if row["status"] == "restored")


@dataclass(frozen=True)
class EmbedPacing:
    """Decision 383: GPU embedding runs in chunks of texts with a cool-down between them."""

    chunk_texts: int
    cool_down_seconds: float


def _embed_pacing(arguments: argparse.Namespace) -> EmbedPacing | None:
    values = (arguments.chunk_texts, arguments.cool_down_seconds)
    if all(value is None for value in values):
        return None
    if any(value is None for value in values):
        raise EvaluationError("--chunk-texts and --cool-down-seconds go together")
    return EmbedPacing(arguments.chunk_texts, arguments.cool_down_seconds)


async def _embed(arguments: argparse.Namespace) -> dict[str, Any]:
    root = resolve_root(arguments.project_root)
    profile = inside(root, arguments.profile)
    knowledge = _knowledge_settings(root, profile)
    pacing = _embed_pacing(arguments)
    query_texts, document_texts = _texts_to_embed(
        arguments, root, knowledge.retrieval.text_projection
    )
    return await embed_texts(
        knowledge,
        inside(root, arguments.vectors_root, base=store_root(root)),
        query_texts,
        document_texts,
        project_root=root,
        gpu_sharing=_embedding_gpu_sharing(root, profile),
        pacing=pacing,
    )


async def embed_texts(
    knowledge: Any,
    vectors_root: Path,
    query_texts: list[str],
    document_texts: list[str],
    *,
    project_root: Path,
    gpu_sharing: Any | None,
    pacing: EmbedPacing | None,
    sleep: Callable[[float], Any] = asyncio.sleep,
) -> dict[str, Any]:
    """Embed the texts the cache lacks with the profile's family backend (one device).

    On a GPU the backend loads under ``gpu_sharing`` (the profile's
    ``knowledge.embedding.gpu_sharing`` host lease) and ``pacing`` is required.
    """

    from image_correction.embedding_families import EMBEDDINGGEMMA2_FAMILY, QWEN3_EMBEDDING_FAMILY
    from image_correction.gpu_lease import (
        EMBEDDING_LEASE_LABEL,
        LeasedBackendFactory,
        gpu_lease_manager_from_settings,
    )
    from image_correction.managed_embeddings import ManagedEmbeddingBackendResult
    from image_correction.paths import ProjectPaths
    from image_correction.resources import initialize_owned_torch_precision

    from .vectors import (
        VectorCacheError,
        bind_identity,
        read_vector,
        score_identities,
        single_device,
        write_vector,
    )

    settings = knowledge.managed_embedding
    query_identity, document_identity = score_identities(
        settings, knowledge.retrieval.text_projection
    )
    device_id, device_kind = single_device(settings)
    if device_kind != "cpu" and (pacing is None or gpu_sharing is None):
        raise EvaluationError("a GPU embed needs the host lease and --chunk-texts pacing")

    def missing(identity: Any, texts: list[str]) -> list[str]:
        result = []
        for text in texts:
            try:
                read_vector(vectors_root, identity, text)
            except VectorCacheError:
                result.append(text)
        return result

    work = [
        (query_identity, "query", missing(query_identity, query_texts)),
        (document_identity, "document", missing(document_identity, document_texts)),
    ]
    summary: dict[str, Any] = {
        "query_identity": bind_identity(vectors_root, query_identity).name,
        "document_identity": bind_identity(vectors_root, document_identity).name,
        "query_texts": len(query_texts),
        "document_texts": len(document_texts),
        "embedded": {"query": len(work[0][2]), "document": len(work[1][2])},
        "device_id": device_id,
    }
    if not work[0][2] and not work[1][2]:
        summary["seconds"] = {"query": 0.0, "document": 0.0}
        return summary
    # The precision baseline must be set before anything imports Torch.
    initialize_owned_torch_precision((settings.allow_tf32,), "embedding_server")
    factory: Any
    if settings.family == QWEN3_EMBEDDING_FAMILY:
        from image_correction.qwen_embedding_backend import TransformersQwenEmbeddingBackendFactory

        factory = TransformersQwenEmbeddingBackendFactory()
    elif settings.family == EMBEDDINGGEMMA2_FAMILY:
        from image_correction.embedding_gemma2_backend import (
            TransformersEmbeddingGemma2BackendFactory,
        )

        factory = TransformersEmbeddingGemma2BackendFactory()
    else:
        raise EvaluationError(f"embedding family {settings.family!r} is not supported")
    if device_kind != "cpu":
        # Checked above: a GPU embed always has its host lease.
        manager = gpu_lease_manager_from_settings(
            ProjectPaths(project_root), gpu_sharing, label=EMBEDDING_LEASE_LABEL
        )
        if manager is not None:
            factory = LeasedBackendFactory(factory, manager)
    started = time.perf_counter()
    backend: Any = await factory(settings, device_id=device_id)
    summary["load_seconds"] = time.perf_counter() - started
    seconds: dict[str, float] = {}
    since_pause = 0
    try:
        for identity, kind, texts in work:
            started = time.perf_counter()
            for offset in range(0, len(texts), settings.max_batch_inputs):
                if pacing is not None and since_pause >= pacing.chunk_texts:
                    await sleep(pacing.cool_down_seconds)
                    since_pause = 0
                chunk = tuple(texts[offset : offset + settings.max_batch_inputs])
                if settings.family == QWEN3_EMBEDDING_FAMILY:
                    result = await backend.encode(
                        chunk, instruction=settings.instruction if kind == "query" else None
                    )
                else:
                    result = await backend.encode_role(chunk, role=kind)
                vectors = (
                    result.vectors if isinstance(result, ManagedEmbeddingBackendResult) else result
                )
                if len(vectors) != len(chunk):
                    raise EvaluationError("the backend returned another number of vectors")
                for text, vector in zip(chunk, vectors, strict=True):
                    write_vector(vectors_root, identity, text, tuple(float(v) for v in vector))
                since_pause += len(chunk)
            seconds[kind] = time.perf_counter() - started
        peak = getattr(backend, "peak_vram_bytes", None)
        summary["peak_vram_reserved_bytes"] = peak() if callable(peak) else None
    finally:
        await backend.aclose()
    summary["seconds"] = seconds
    summary["pacing"] = None if pacing is None else asdict(pacing)
    return summary


def command_embed(arguments: argparse.Namespace) -> dict[str, Any]:
    return asyncio.run(_embed(arguments))


def _outcome(query: Query, accepted: str | None) -> str:
    if query.gold:
        if accepted is None:
            return NO_CONCEPT
        if accepted in query.gold:
            return CORRECT
    elif accepted is None:
        return ABSTAINED
    if accepted in query.optional:
        return OPTIONAL
    if accepted in query.forbid:
        return FORBID_HIT
    return WRONG if query.gold else FALSE_ACCEPT


def _evaluation_records(
    concepts: Sequence[Concept],
    text_projection: str,
    vectors_root: Path,
    identity: Any,
) -> tuple[Any, ...]:
    """Deny-all records: the evaluation store grants no rights and gates nothing."""

    from image_correction.reference_retrieval import RetrievalRecord
    from image_correction.references import (
        ApplicabilityGate,
        BindingStrength,
        GateName,
        GateState,
        ReferenceBindingCandidate,
        ReferenceRole,
        RightsAction,
        RightsPolicy,
    )

    from .vectors import concept_text, read_vector

    records = []
    for concept in concepts:
        text = concept_text(concept, text_projection)
        document = json.dumps(
            {
                "concept_id": concept.concept_id,
                "category": concept.category,
                "synthetic_test_data": concept.synthetic_test_data,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        policy = RightsPolicy(
            policy_id=f"eval-deny-{concept.concept_id}",
            version_id=f"eval-deny-{concept.concept_id}-v1",
            permissions={},
        )
        candidate = ReferenceBindingCandidate(
            binding_id=f"eval-{concept.concept_id}",
            requirement_id="eval-query",
            target_entity_id="eval-target",
            reference_asset_id=f"eval-{concept.concept_id}",
            reference_version_id=f"eval-{concept.concept_id}-v1",
            reference_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            rights_policy_id=policy.policy_id,
            reference_role=ReferenceRole.COMPONENT_EVIDENCE,
            binding_strength=BindingStrength.VERIFY_ONLY,
            applicability_gates=tuple(
                ApplicabilityGate(name=name, state=GateState.UNKNOWN) for name in GateName
            ),
            required_rights_actions=frozenset({RightsAction.INDEX_TEXT}),
        )
        records.append(
            RetrievalRecord(
                record_id=concept.concept_id,
                searchable_text=text,
                evidence_document=document,
                vector=read_vector(vectors_root, identity, text),
                candidate=candidate,
                rights_policy=policy,
            )
        )
    return tuple(records)


def _aggregate(
    rows: Sequence[Mapping[str, Any]], ks: Sequence[int], confidence: float, rate_target: float
) -> dict[str, Any]:
    positives = [row for row in rows if row["gold"]]
    negatives = [row for row in rows if not row["gold"]]

    def count(items: Iterable[Mapping[str, Any]], *outcomes: str) -> int:
        return sum(1 for item in items if item["outcome"] in outcomes)

    minimum = _minimum_trials(rate_target, confidence)
    result: dict[str, Any] = {
        "queries": len(rows),
        "positives": len(positives),
        "negatives": len(negatives),
    }
    if positives:
        result["recall_at"] = {
            str(k): sum(row["recall_at"][str(k)] for row in positives) / len(positives) for k in ks
        }
        result["mrr"] = sum(row["reciprocal_rank"] for row in positives) / len(positives)
    result["correct_top1"] = rate_with_bounds(count(positives, CORRECT), len(positives), confidence)
    result["no_concept_on_positive"] = rate_with_bounds(
        count(positives, NO_CONCEPT), len(positives), confidence
    )
    result["wrong_accept_on_positive"] = rate_with_bounds(
        count(positives, WRONG, FORBID_HIT), len(positives), confidence
    )
    result["false_accept_on_negative"] = rate_with_bounds(
        count(negatives, FALSE_ACCEPT, FORBID_HIT), len(negatives), confidence
    )
    with_forbid = [row for row in rows if row["forbid"]]
    result["forbid_hit"] = rate_with_bounds(
        count(with_forbid, FORBID_HIT), len(with_forbid), confidence
    )
    result["under_powered"] = {
        "false_accept_on_negative": len(negatives) < minimum,
        "wrong_accept_on_positive": len(positives) < minimum,
    }
    result["latency_seconds"] = latency_summary([row["latency_seconds"] for row in rows])
    return result


def _minimum_trials(rate_target: float, confidence: float) -> int:
    """The smallest n whose upper bound after zero events reaches ``rate_target``."""

    trials = 1
    while clopper_pearson_upper(0, trials, confidence) > rate_target:
        trials += 1
    return trials


def _grouped(
    rows: Sequence[Mapping[str, Any]],
    key: Callable[[Mapping[str, Any]], str | None],
    summarize: Callable[[Sequence[Mapping[str, Any]]], dict[str, Any]],
) -> dict[str, Any]:
    groups: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        name = key(row)
        if name is not None:
            groups.setdefault(name, []).append(row)
    return {name: summarize(groups[name]) for name in sorted(groups)}


def _uncovered_summary(rows: Sequence[Mapping[str, Any]], confidence: float) -> dict[str, Any]:
    """Decision 370: an uncovered-script query is met when it abstains or accepts no concept
    it negates; never a gate and never a tuning input."""

    negated = sorted(
        row["query_id"]
        for row in rows
        if row["accepted"] is not None and row["accepted"] in row["forbid"]
    )
    languages: dict[str, int] = {}
    for row in rows:
        languages[row["language"]] = languages.get(row["language"], 0) + 1
    return {
        "queries": len(rows),
        "by_language": dict(sorted(languages.items())),
        "met": rate_with_bounds(len(rows) - len(negated), len(rows), confidence),
        "no_concept": sum(1 for row in rows if row["accepted"] is None),
        "negated_concept_accepted": rate_with_bounds(len(negated), len(rows), confidence),
        "negated_concept_accepted_ids": negated,
    }


def _load_split(root: Path, path: Path, base_sha: str, query_sha: str) -> dict[str, Any]:
    split_path = inside(root, path, base=store_root(root) / "splits")
    # Hash the bytes that were parsed, so the report binds exactly the split it used.
    data = split_path.read_bytes()
    payload = json.loads(data.decode("utf-8"))
    if not isinstance(payload, dict):
        raise EvaluationError("the split file is not a JSON object")
    if payload.get("base_sha256") != base_sha or payload.get("queries_sha256") != query_sha:
        raise EvaluationError("the split was made for another base or query set")
    payload["file_sha256"] = hashlib.sha256(data).hexdigest()
    return payload


async def _score(
    retriever: Any,
    queries: Sequence[Query],
    vectors: Mapping[str, tuple[float, ...]],
    deadline_seconds: float,
) -> list[tuple[Query, Any, float]]:
    scored = []
    for query in queries:
        started = time.perf_counter()
        result = await retriever.score_records_async(
            query.text,
            vectors[query.query_id],
            deadline_monotonic=time.monotonic() + deadline_seconds,
        )
        scored.append((query, result, time.perf_counter() - started))
    return scored


@dataclass
class _Scoring:
    """What both evaluate commands load and bind before any vector is read."""

    root: Path
    profile: Path
    knowledge: Any
    ks: list[int]
    concepts: tuple[Concept, ...]
    base_manifest: dict[str, Any]
    queries: tuple[Query, ...]
    query_manifest: dict[str, Any]
    split: dict[str, Any] | None
    vectors_root: Path
    report_dir: Path
    index_dir: Path
    query_identity: Any
    document_identity: Any
    floor: float
    clusters: Mapping[str, Any]
    descriptions: Mapping[str, str]
    uncovered_languages: frozenset[str]


def _prepare(arguments: argparse.Namespace) -> _Scoring:
    from .vectors import score_identities

    root = resolve_root(arguments.project_root)
    profile = inside(root, arguments.profile)
    knowledge = _knowledge_settings(root, profile)
    concepts, base_manifest = _load_base(arguments, root)
    queries, query_manifest = load_queries(root, arguments.queries, concepts)
    split = None
    if arguments.split is not None:
        split = _load_split(
            root, arguments.split, base_manifest["sha256"], query_manifest["sha256"]
        )
    vectors_root = inside(root, arguments.vectors_root, base=store_root(root))
    report_dir = inside(
        root, store_root(root) / "reports" / arguments.run_id, base=store_root(root)
    )
    index_dir = inside(root, store_root(root) / "index" / arguments.run_id, base=store_root(root))
    if report_dir.exists() or index_dir.exists():
        raise EvaluationError(f"run {arguments.run_id} already exists")
    query_identity, document_identity = score_identities(
        knowledge.managed_embedding, knowledge.retrieval.text_projection
    )
    return _Scoring(
        root=root,
        profile=profile,
        knowledge=knowledge,
        ks=sorted(set(arguments.k)),
        concepts=concepts,
        base_manifest=base_manifest,
        queries=queries,
        query_manifest=query_manifest,
        split=split,
        vectors_root=vectors_root,
        report_dir=report_dir,
        index_dir=index_dir,
        query_identity=query_identity,
        document_identity=document_identity,
        floor=knowledge.auto_bundle.min_dense_cosine,
        clusters=concept_clusters(concepts, queries),
        descriptions={concept.concept_id: concept.description for concept in concepts},
        uncovered_languages=frozenset(arguments.uncovered_script_languages),
    )


def _activate(scoring: _Scoring) -> tuple[Any, Any, Any]:
    """The production snapshot and scorer over deny-all records of the base."""

    from image_correction.reference_retrieval import (
        HybridReferenceRetriever,
        HybridRetrievalSettings,
        build_retrieval_snapshot,
    )

    retrieval_settings = scoring.knowledge.retrieval
    records = _evaluation_records(
        scoring.concepts,
        retrieval_settings.text_projection,
        scoring.vectors_root,
        scoring.document_identity,
    )
    retrieval = HybridRetrievalSettings.model_validate(
        {
            **retrieval_settings.model_dump(mode="python"),
            "snapshot_path": scoring.index_dir / SNAPSHOT_NAME,
        }
    )
    snapshot = build_retrieval_snapshot(retrieval, records)
    retriever = HybridReferenceRetriever(retrieval)
    retriever.activate(snapshot)
    return retrieval, snapshot, retriever


def _query_row(
    scoring: _Scoring,
    arguments: argparse.Namespace,
    query: Query,
    order: Sequence[str],
    accepted: str | None,
    accepted_cosine: float | None,
) -> dict[str, Any]:
    """The per-query fields both commands share; a gold outside ``order`` has rank None."""

    uncovered = (
        query.slice == arguments.uncovered_script_source_slice
        and query.language in scoring.uncovered_languages
    )
    row: dict[str, Any] = {
        "query_id": query.query_id,
        "slice": UNCOVERED_SCRIPT if uncovered else query.slice,
        "source_slice": query.slice,
        "uncovered_script": uncovered,
        "language": query.language,
        "style": query.style,
        "mode": query.mode,
        "gold": list(query.gold),
        "optional": list(query.optional),
        "forbid": list(query.forbid),
        "side": None if scoring.split is None else scoring.split["query_side"][query.query_id],
        "cluster": scoring.clusters[min(query.gold)] if query.gold else None,
        "accepted": accepted,
        "accepted_raw_cosine": accepted_cosine,
        "outcome": _outcome(query, accepted),
        "gold_ranks": {
            gold: order.index(gold) + 1 if gold in order else None for gold in query.gold
        },
    }
    if query.gold:
        row.update(rank_metrics(order, query.gold, query.optional, scoring.ks))
        words = folded_words(query.text)
        row["description_overlap"] = max(
            jaccard(words, folded_words(scoring.descriptions[gold])) for gold in query.gold
        )
    return row


def _sections(
    rows: Sequence[Mapping[str, Any]], ks: Sequence[int], arguments: argparse.Namespace
) -> dict[str, Any]:
    """Every aggregate of one set of rows (decision 370: uncovered-script rows apart)."""

    def summarize(group: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        return _aggregate(group, ks, arguments.confidence, arguments.rate_target)

    gated = [row for row in rows if not row["uncovered_script"]]
    return {
        "all": summarize(gated),
        "by_side": _grouped(gated, lambda row: row["side"], summarize),
        "by_slice": _grouped(gated, lambda row: row["slice"], summarize),
        "by_language": _grouped(gated, lambda row: row["language"], summarize),
        "by_mode": _grouped(gated, lambda row: row["mode"], summarize),
        UNCOVERED_SCRIPT: _uncovered_summary(
            [row for row in rows if row["uncovered_script"]], arguments.confidence
        ),
        "by_cluster": _grouped(
            gated,
            lambda row: row["cluster"],
            lambda group: {
                "queries": len(group),
                "correct": sum(1 for row in group if row["outcome"] == CORRECT),
                "recall_at_1": sum(row["recall_at"]["1"] for row in group) / len(group)
                if 1 in ks
                else None,
            },
        ),
    }


def _report_head(
    scoring: _Scoring, arguments: argparse.Namespace, retrieval: Any, snapshot: Any
) -> dict[str, Any]:
    """Run identity, bound inputs and the settings both commands share."""

    return {
        "run_id": arguments.run_id,
        "created_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "inputs": {
            "profile": scoring.profile.relative_to(scoring.root).as_posix(),
            "profile_sha256": _file_sha256(scoring.profile),
            "base_sha256": scoring.base_manifest["sha256"],
            "queries_sha256": scoring.query_manifest["sha256"],
            "split_sha256": None if scoring.split is None else scoring.split["file_sha256"],
            "snapshot_id": snapshot.descriptor.snapshot_id,
            "records_sha256": snapshot.descriptor.records_sha256,
            "query_identity": asdict(scoring.query_identity),
            "document_identity": asdict(scoring.document_identity),
        },
        "settings": {
            "text_projection": retrieval.text_projection,
            "lexical_form": retrieval.lexical_form,
            "lexical_column_weights": dict(retrieval.lexical_column_weights),
            "lexical_weight": retrieval.lexical_weight,
            "dense_weight": retrieval.dense_weight,
            "min_dense_cosine": scoring.floor,
            "ks": scoring.ks,
            "confidence": arguments.confidence,
            "rate_target": arguments.rate_target,
            "minimum_trials_for_rate_target": _minimum_trials(
                arguments.rate_target, arguments.confidence
            ),
            "overlap_jaccard": arguments.overlap_jaccard,
            "query_deadline_seconds": arguments.query_deadline_seconds,
            "uncovered_script_languages": sorted(scoring.uncovered_languages),
            "uncovered_script_source_slice": arguments.uncovered_script_source_slice,
        },
        "concepts": {
            "all": len(scoring.concepts),
            "synthetic": sum(1 for concept in scoring.concepts if concept.synthetic_test_data),
        },
        "duplicate_text_groups": duplicate_text_groups(scoring.queries),
    }


def _overlap_flagged(rows: Iterable[Mapping[str, Any]], threshold: float) -> list[str]:
    return sorted(
        {row["query_id"] for row in rows if row.get("description_overlap", 0.0) >= threshold}
    )


def _per_query_text(rows: Iterable[Any]) -> str:
    return "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows)


def _write_report(report_dir: Path, report: Mapping[str, Any], rows: Iterable[Any]) -> None:
    _write_new_json(report_dir, REPORT_NAME, report)
    # Bytes, not text mode: a digest of the rows must not depend on the platform's newline.
    (report_dir / PER_QUERY_NAME).write_bytes(_per_query_text(rows).encode("utf-8"))


def command_evaluate(arguments: argparse.Namespace) -> dict[str, Any]:
    from image_correction.knowledge_auto_bundles import rank_scored_records

    from .vectors import read_vector

    scoring = _prepare(arguments)
    # Every query vector is read before the snapshot exists, so a cache gap writes nothing.
    query_vectors = {
        query.query_id: read_vector(scoring.vectors_root, scoring.query_identity, query.text)
        for query in scoring.queries
    }
    retrieval, snapshot, retriever = _activate(scoring)
    scored = asyncio.run(
        _score(retriever, scoring.queries, query_vectors, arguments.query_deadline_seconds)
    )
    rows: list[dict[str, Any]] = []
    for query, result, latency in scored:
        ranked = rank_scored_records(result.records)
        order = [item.record.record_id for item in ranked]
        pool = [item for item in ranked if item.raw_cosine >= scoring.floor]
        accepted = pool[0].record.record_id if pool else None
        row = _query_row(
            scoring, arguments, query, order, accepted, pool[0].raw_cosine if pool else None
        )
        row["top"] = [
            {
                "concept_id": item.record.record_id,
                "fusion": item.fusion_score,
                "raw_cosine": item.raw_cosine,
                "lexical": item.lexical_score,
            }
            for item in ranked[: max(scoring.ks)]
        ]
        row["latency_seconds"] = latency
        rows.append(row)
    report = _report_head(scoring, arguments, retrieval, snapshot)
    report["settings"]["acceptance"] = "resolve_keyword_top1_without_rights_gates"
    report.update(_sections(rows, scoring.ks, arguments))
    report["description_overlap_flagged"] = _overlap_flagged(rows, arguments.overlap_jaccard)
    _write_report(scoring.report_dir, report, rows)
    return {"report": str(scoring.report_dir / REPORT_NAME), "all": report["all"]}


async def _score_windows(
    retriever: Any,
    scorer: WindowScorer,
    check: ProductionCheck,
    scoring: _Scoring,
    plans: Mapping[str, Any],
    deadline_seconds: float,
    restored_plans: Mapping[str, Any],
) -> list[tuple[Query, WindowBest, WindowBest | None, dict[str, float], float]]:
    """Bulk scores per query: plain and restored-prompt windows apart, plus the whole
    prompt's cosines; each sampled text is also scored by production and compared."""

    from .vectors import read_vector

    sampled = check.sample(
        [w.text for plan in plans.values() for w in plan.windows]
        + [w.text for plan in restored_plans.values() for w in plan.windows]
    )

    async def best_of(
        texts: Sequence[str], lexical_inputs: Sequence[str]
    ) -> tuple[WindowBest, float]:
        """The best scores over ``texts`` and the time spent on production comparisons."""

        if not texts:
            return WindowBest.empty(), 0.0
        vectors = [read_vector(scoring.vectors_root, scoring.query_identity, t) for t in texts]
        cosines = scorer.cosines(vectors)
        checking = 0.0
        for index, text in enumerate(texts):
            if text in sampled:
                sampled.discard(text)
                check_started = time.perf_counter()
                result = await retriever.score_records_async(
                    text, vectors[index], deadline_monotonic=time.monotonic() + deadline_seconds
                )
                check.compare(
                    scorer.record_ids, cosines[index].tolist(), scorer.lexical(text), result.records
                )
                checking += time.perf_counter() - check_started
        return scorer.window_best(cosines, lexical_inputs), checking

    scored = []
    for query in scoring.queries:
        started = time.perf_counter()
        plan = plans[query.query_id]
        best, checking = await best_of(
            [window.text for window in plan.windows], lexical_texts(plan)
        )
        restored: WindowBest | None = None
        restored_checking = 0.0
        restored_plan = restored_plans.get(query.query_id)
        if restored_plan is not None:
            restored, restored_checking = await best_of(
                [window.text for window in restored_plan.windows],
                lexical_texts(restored_plan),
            )
        whole_vector = read_vector(scoring.vectors_root, scoring.query_identity, query.text)
        whole = scorer.whole_cosines(whole_vector)
        # The latency covers the bulk scoring only, not the production comparison.
        latency = time.perf_counter() - started - checking - restored_checking
        scored.append((query, best, restored, whole, latency))
    if sampled:
        raise EvaluationError("some sampled window texts were never checked against production")
    return scored


def command_evaluate_windows(arguments: argparse.Namespace) -> dict[str, Any]:
    """Batch 2 window stages (``window_stage``) with provisional cosine-floor acceptance."""

    from image_correction.concept_window_scoring import (
        WINDOW_SCORING,
        ProductionCheck,
        WindowScorer,
    )

    from .vectors import read_vector

    windows = _window_settings(arguments)
    if windows is None:
        raise EvaluationError("the window arguments are required")
    weights = {"dense": arguments.rrf_dense_weight, "lexical": arguments.rrf_lexical_weight}
    check_channel_weights(weights)
    scoring = _prepare(arguments)
    profile_path = inside(scoring.root, arguments.acceptance_profile)
    acceptance = load_acceptance_profile(profile_path)
    if acceptance.query_identity != asdict(scoring.query_identity):
        raise EvaluationError("the acceptance profile was fitted with another query identity")
    floors = acceptance.floors.model_dump()
    plans = {
        query.query_id: plan_windows(
            query.text, windows, model_quotes=_recorded_quotes(arguments, scoring.root, query.text)
        )
        for query in scoring.queries
    }
    if any(plan.refusal is not None for plan in plans.values()):
        raise EvaluationError("model mention plan refused")
    restorations: dict[str, dict[str, Any]] = {}
    restorations_report_sha: str | None = None
    restorer = _consumer_restorer(arguments, scoring.root)
    if restorer is not None:
        from .restore_prompts import load_restorations

        _, restorations_report_sha, restorations = load_restorations(
            scoring.root,
            arguments.restorations,
            scoring.base_manifest["sha256"],
            scoring.query_manifest["sha256"],
            {query.query_id: query.text for query in scoring.queries},
            restorer=restorer,
        )
    # Lever (c): a restored prompt is planned like a prompt; only its plain windows are read.
    restored_plans = {
        query_id: plan_windows(
            row["restored_text"],
            windows,
            model_quotes=_recorded_quotes(arguments, scoring.root, row["restored_text"]),
        )
        for query_id, row in restorations.items()
        if row["status"] == "restored"
    }
    all_texts = {window.text for plan in plans.values() for window in plan.windows}
    all_texts |= {window.text for plan in restored_plans.values() for window in plan.windows}
    all_texts |= {query.text for query in scoring.queries}
    # Every vector must be cached before the snapshot exists (the read is discarded).
    for text in sorted(all_texts):
        read_vector(scoring.vectors_root, scoring.query_identity, text)
    retrieval, snapshot, retriever = _activate(scoring)
    check = ProductionCheck(arguments.production_check_every)
    with WindowScorer(snapshot, retrieval) as scorer:
        scored = asyncio.run(
            _score_windows(
                retriever,
                scorer,
                check,
                scoring,
                plans,
                arguments.query_deadline_seconds,
                restored_plans,
            )
        )
    stage_rows: dict[str, list[dict[str, Any]]] = {stage: [] for stage in STAGES}
    keep = max(scoring.ks)

    def added_top(extra: WindowBest) -> list[dict[str, Any]]:
        # Lever (c): candidates of windows kept apart, never merged into the plain stages.
        return fused_group_top(
            extra,
            per_channel_limit=arguments.per_channel_limit,
            rrf_k=arguments.rrf_k,
            channel_weights=weights,
            keep=keep,
        )

    for query, best, restored, whole, latency in scored:
        plan = plans[query.query_id]
        rankings = stage_rankings(
            best,
            per_channel_limit=arguments.per_channel_limit,
            rrf_k=arguments.rrf_k,
            channel_weights=weights,
        )
        restored_top = [] if restored is None else added_top(restored)
        whole_top = [
            {"concept_id": concept, "whole_cosine": whole[concept]}
            for concept in whole_prompt_ranking(whole)[:keep]
        ]
        restoration = restorations.get(query.query_id)
        for stage in STAGES:
            order = rankings[stage]
            accepted = accept(order, best.cosine, floors[stage])
            row = _query_row(
                scoring,
                arguments,
                query,
                order,
                accepted,
                None if accepted is None else best.cosine[accepted],
            )
            row["stage"] = stage
            row["floor"] = floors[stage]
            # The fit scores of ``acceptance.fit_floor``: only a ranked concept can be
            # accepted, so a gold the stage does not rank scores None (a miss at any floor).
            row["max_order_cosine"] = max((best.cosine[c] for c in order), default=None)
            row["gold_cosine"] = max(
                (best.cosine[g] for g in query.gold if g in order), default=None
            )
            row["top"] = [
                {
                    "concept_id": concept,
                    "best_window_cosine": best.cosine[concept],
                    "best_window_lexical": best.lexical.get(concept, 0.0),
                }
                for concept in order[: max(scoring.ks)]
            ]
            row["windows"] = len(plan.windows)
            row["mention_refusal"] = plan.refusal
            row["whole_top"] = whole_top
            # None: the restorations run did not select this query (or none was given).
            row["restoration"] = None if restoration is None else restoration["status"]
            row["restored_top"] = restored_top
            row["latency_seconds"] = latency
            stage_rows[stage].append(row)
    counts = [float(len(plan.windows)) for plan in plans.values()]
    report = _report_head(scoring, arguments, retrieval, snapshot)
    # Window stages accept by the profile's per-stage floors, not ``auto_bundle``.
    del report["settings"]["min_dense_cosine"]
    report["inputs"]["acceptance_profile"] = profile_path.relative_to(scoring.root).as_posix()
    report["inputs"]["acceptance_profile_sha256"] = _file_sha256(profile_path)
    mentions = _recorded_mentions(arguments, scoring.root)
    report["inputs"]["model_mentions"] = mentions.path.relative_to(scoring.root).as_posix()
    report["inputs"]["model_mentions_sha256"] = mentions.sha256
    report["inputs"]["restorations_run_id"] = arguments.restorations
    report["inputs"]["restorations_report_sha256"] = restorations_report_sha
    # The identity the restorations were read under; rerank-pool reads them under it again.
    report["inputs"]["restorer_identity"] = (
        None if restorer is None else restorer.model_dump(mode="json")
    )
    report["settings"].update(
        {
            "acceptance": "provisional_best_window_cosine_floor_top1",
            "acceptance_floors": floors,
            "mention_route": "model_quotes_v1",
            "window_scoring": WINDOW_SCORING,
            # Per query: bulk scoring only; not a production latency.
            "latency_scope": "evaluation_bulk_scoring",
            "max_windows_per_prompt": windows.max_windows,
            "per_channel_limit": arguments.per_channel_limit,
            "fusion_algorithm": "rrf_v1",
            "rrf_k": arguments.rrf_k,
            "rrf_channel_weights": weights,
            "whole_prompt_ranking": "dense_whole_prompt_cosine_v1",
        }
    )
    report["stages"] = {
        stage: _sections(stage_rows[stage], scoring.ks, arguments) for stage in STAGES
    }
    report["production_check"] = check.summary()
    report["windows"] = {
        "per_query": {
            "p50": nearest_rank(counts, 0.5),
            "p95": nearest_rank(counts, 0.95),
            "max": max(counts, default=None),
        },
        "unique_texts": len({w.text for plan in plans.values() for w in plan.windows}),
        "mention_refusals": dict(
            sorted(Counter(plan.refusal for plan in plans.values() if plan.refusal).items())
        ),
    }
    report["description_overlap_flagged"] = _overlap_flagged(
        stage_rows[STAGES[0]], arguments.overlap_jaccard
    )
    _write_report(
        scoring.report_dir, report, (row for stage in STAGES for row in stage_rows[stage])
    )
    return {
        "report": str(scoring.report_dir / REPORT_NAME),
        "all": {stage: report["stages"][stage]["all"] for stage in STAGES},
    }


def command_fit_floors(arguments: argparse.Namespace) -> dict[str, Any]:
    """Fit one floor per window stage on the fit side of an ``evaluate-windows`` run."""

    root = resolve_root(arguments.project_root)
    run_dir = inside(root, store_root(root) / "reports" / arguments.run_id, base=store_root(root))
    target = inside(
        root, store_root(root) / "acceptance" / arguments.acceptance_id, base=store_root(root)
    )
    if target.exists():
        raise EvaluationError(f"acceptance profile {arguments.acceptance_id} already exists")
    settings = FitSettings(
        gap_minimum=arguments.gap_minimum,
        placement=arguments.placement,
        far_upper_bound=arguments.far_upper_bound,
        confidence=arguments.fit_confidence,
        min_recall=arguments.min_recall,
        bootstrap_samples=arguments.bootstrap_samples,
        bootstrap_seed=arguments.bootstrap_seed,
        max_bootstrap_sd=arguments.max_bootstrap_sd,
    )
    report_bytes = (run_dir / REPORT_NAME).read_bytes()
    rows_bytes = (run_dir / PER_QUERY_NAME).read_bytes()
    report = json.loads(report_bytes)
    if not isinstance(report, dict) or "stages" not in report:
        raise EvaluationError(f"run {arguments.run_id} is not an evaluate-windows run")
    if report["inputs"]["split_sha256"] is None:
        raise EvaluationError(f"run {arguments.run_id} has no fit split")
    rows = parse_jsonl(rows_bytes, str(run_dir / PER_QUERY_NAME))
    stats = {stage: fit_floor(fit_items(rows, stage), settings) for stage in STAGES}
    profile = AcceptanceProfile.model_validate(
        {
            "schema_id": ACCEPTANCE_SCHEMA,
            "query_identity": report["inputs"]["query_identity"],
            "floors": {stage: stats[stage]["floor"] for stage in STAGES},
            "fit": {
                **fit_record(settings),
                "run_id": arguments.run_id,
                "report_sha256": sha256_bytes(report_bytes),
                "per_query_sha256": sha256_bytes(rows_bytes),
                "split_sha256": report["inputs"]["split_sha256"],
                "stages": stats,
            },
        }
    )
    target.mkdir(parents=True, exist_ok=False)
    (target / ACCEPTANCE_NAME).write_text(profile_text(profile), encoding="utf-8")
    return {
        "acceptance_profile": str(target / ACCEPTANCE_NAME),
        "stages": {
            stage: {
                key: stats[stage][key]
                for key in ("floor", "rule", "recall_at_floor", "false_accepts_at_floor")
            }
            | {"not_useful": stats[stage]["not_useful"]}
            | {"stable": stats[stage]["bootstrap"]["stable"]}
            for stage in STAGES
        },
    }


def command_leak_check(arguments: argparse.Namespace) -> dict[str, Any]:
    root = resolve_root(arguments.project_root)
    reference_path = inside(root, arguments.reference_file)
    generated_path = inside(root, arguments.generated)
    reference_rows = parse_jsonl(reference_path.read_bytes(), str(reference_path))
    references = []
    for number, row in enumerate(reference_rows, start=1):
        text = row.get(arguments.reference_text_key)
        if not isinstance(text, str):
            raise EvaluationError(
                f"reference line {number} has no string {arguments.reference_text_key!r}"
            )
        references.append(text)
    generated: dict[str, list[str]] = {}
    for number, row in enumerate(parse_jsonl(generated_path.read_bytes(), str(generated_path)), 1):
        identifier = row.get(arguments.generated_id_key)
        if not isinstance(identifier, str):
            raise EvaluationError(f"generated line {number} has no string id")
        for key in arguments.generated_text_key:
            value = row.get(key)
            if not isinstance(value, str):
                raise EvaluationError(f"generated line {number} has no string {key!r}")
            generated.setdefault(f"{identifier}:{key}", []).append(value)
    matches = leak_matches(references, generated, arguments.leak_ngram_words)
    target = inside(
        root, store_root(root) / "leak-checks" / arguments.run_id, base=store_root(root)
    )
    payload = {
        "run_id": arguments.run_id,
        "reference_sha256": _file_sha256(reference_path),
        "generated_sha256": _file_sha256(generated_path),
        "ngram_words": arguments.leak_ngram_words,
        "matches": matches,
    }
    _write_new_json(target, "leak.json", payload)
    return {"leak_check": str(target / "leak.json"), "matches": len(matches)}


def _window_arguments(parser: argparse.ArgumentParser, *, required: bool) -> None:
    # Retained only to give old commands an explicit migration error, never ignored.
    parser.add_argument("--window-max-words", type=_positive_int)
    parser.add_argument("--window-max-unspaced-characters", type=_positive_int)
    parser.add_argument("--max-windows-per-prompt", type=_positive_int, required=required)
    parser.add_argument("--include-whole-prompt", type=_boolean)
    parser.add_argument("--model-mentions", type=Path, required=required)


def _scoring_arguments(parser: argparse.ArgumentParser) -> None:
    _base_arguments(parser)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--queries", type=Path, required=True)
    parser.add_argument("--vectors-root", type=Path, required=True)
    parser.add_argument("--run-id", type=_identifier, required=True)
    sides = parser.add_mutually_exclusive_group(required=True)
    sides.add_argument("--split", type=Path)
    sides.add_argument("--no-split", action="store_true")
    parser.add_argument("--k", type=_positive_int, action="append", required=True)
    parser.add_argument("--confidence", type=_open_unit_float, required=True)
    parser.add_argument("--rate-target", type=_open_unit_float, required=True)
    parser.add_argument("--overlap-jaccard", type=_unit_float, required=True)
    # Per retrieval call: the whole prompt, or one window.
    parser.add_argument("--query-deadline-seconds", type=_positive_float, required=True)
    # Decision 370 (zh ja ko th today); an explicit empty list reports no such slice.
    parser.add_argument("--uncovered-script-languages", type=_identifier, nargs="*", required=True)
    parser.add_argument("--uncovered-script-source-slice", type=_identifier, required=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)

    base = commands.add_parser("import-base", help="convert the Gemini mock base")
    _base_arguments(base)
    base.add_argument("--gemini-out", type=Path, required=True)
    base.add_argument("--author", required=True)
    base.add_argument("--base-id", type=_identifier, required=True)
    base.set_defaults(handler=command_import_base)

    queries = commands.add_parser("import-queries", help="convert the Gemini tune queries")
    _base_arguments(queries)
    queries.add_argument("--base", type=Path, required=True)
    queries.add_argument("--gemini-out", type=Path, required=True)
    queries.add_argument("--set-id", type=_identifier, required=True)
    queries.set_defaults(handler=command_import_queries)

    split = commands.add_parser("split", help="seeded cluster split into fit and confirm")
    _base_arguments(split)
    split.add_argument("--base", type=Path, required=True)
    split.add_argument("--queries", type=Path, required=True)
    split.add_argument("--seed", type=int, required=True)
    split.add_argument("--fit-fraction", type=_open_unit_float, required=True)
    split.add_argument("--split-id", type=_identifier, required=True)
    split.set_defaults(handler=command_split)

    embed = commands.add_parser("embed", help="fill the vector cache (family interpreter)")
    _base_arguments(embed)
    embed.add_argument("--profile", type=Path, required=True)
    embed.add_argument("--base", type=Path, required=True)
    # Optional: a base can be embedded before its queries exist; the cache fills only gaps.
    embed.add_argument("--queries", type=Path, action="append", default=[])
    embed.add_argument("--vectors-root", type=Path, required=True)
    # Optional as a group: with them, every window text of the queries is embedded too.
    _window_arguments(embed, required=False)
    # With the window arguments: the windows of a restorations run's restored texts too.
    embed.add_argument("--restorations", type=_identifier)
    # Required with --restorations: the restorer profile the run must have been made under.
    embed.add_argument("--restorer-profile", type=Path)
    # Required together on a GPU (decision 383): a cool-down after every chunk of texts.
    embed.add_argument("--chunk-texts", type=_positive_int)
    embed.add_argument("--cool-down-seconds", type=_non_negative_float)
    embed.set_defaults(handler=command_embed)

    evaluate = commands.add_parser("evaluate", help="score whole prompts from the cache")
    _scoring_arguments(evaluate)
    evaluate.set_defaults(handler=command_evaluate)

    windows = commands.add_parser(
        "evaluate-windows", help="score word windows from the cache (dense, lexical, fused)"
    )
    _scoring_arguments(windows)
    _window_arguments(windows, required=True)
    windows.add_argument("--per-channel-limit", type=_positive_int, required=True)
    windows.add_argument("--rrf-k", type=_positive_int, required=True)
    # A weight of 0 switches its channel off; at least one must be positive.
    windows.add_argument("--rrf-dense-weight", type=_non_negative_float, required=True)
    windows.add_argument("--rrf-lexical-weight", type=_non_negative_float, required=True)
    windows.add_argument("--lexical-input")  # Explicitly refused by _window_settings.
    windows.add_argument("--acceptance-profile", type=Path, required=True)
    # Every N-th unique window text (sorted) is also scored by production and compared.
    windows.add_argument("--production-check-every", type=_positive_int, required=True)
    # Lever (c): the restorations run whose restored prompts add ``restored_top`` candidates.
    windows.add_argument("--restorations", type=_identifier)
    # Required with --restorations: the restorer profile the run must have been made under.
    windows.add_argument("--restorer-profile", type=Path)
    windows.set_defaults(handler=command_evaluate_windows)

    fit = commands.add_parser(
        "fit-floors", help="fit per-stage floors on the fit side of an evaluate-windows run"
    )
    fit.add_argument("--project-root", type=Path, required=True)
    fit.add_argument("--run-id", type=_identifier, required=True)
    fit.add_argument("--acceptance-id", type=_identifier, required=True)
    # The N059 section 8 constants (``acceptance.FitSettings`` validates them).
    fit.add_argument("--gap-minimum", type=float, required=True)
    fit.add_argument("--placement", type=float, required=True)
    fit.add_argument("--far-upper-bound", type=float, required=True)
    fit.add_argument("--fit-confidence", type=float, required=True)
    fit.add_argument("--min-recall", type=float, required=True)
    fit.add_argument("--bootstrap-samples", type=_positive_int, required=True)
    fit.add_argument("--bootstrap-seed", type=int, required=True)
    fit.add_argument("--max-bootstrap-sd", type=float, required=True)
    fit.set_defaults(handler=command_fit_floors)

    leak = commands.add_parser("leak-check", help="shared word n-grams with a reference file")
    leak.add_argument("--project-root", type=Path, required=True)
    leak.add_argument("--reference-file", type=Path, required=True)
    leak.add_argument("--reference-text-key", required=True)
    leak.add_argument("--generated", type=Path, required=True)
    leak.add_argument("--generated-id-key", required=True)
    leak.add_argument("--generated-text-key", action="append", required=True)
    leak.add_argument("--leak-ngram-words", type=_positive_int, required=True)
    leak.add_argument("--run-id", type=_identifier, required=True)
    leak.set_defaults(handler=command_leak_check)

    # Imported here: ``rerank_pool`` imports this module's helpers.
    from .rerank_pool import SIDE_CHOICES, command_rerank_pool

    rerank = commands.add_parser(
        "rerank-pool", help="rerank one stage's candidate pool of an evaluate-windows run"
    )
    _base_arguments(rerank)
    # Committed configs and the artifact manifest; data, runs and models stay under
    # --project-root. Defaults to the project root.
    rerank.add_argument("--code-root", type=Path)
    rerank.add_argument("--profile", type=Path, required=True)
    rerank.add_argument("--base", type=Path, required=True)
    rerank.add_argument("--queries", type=Path, required=True)
    rerank.add_argument("--pool-run-id", type=_identifier, required=True)
    rerank.add_argument("--run-id", type=_identifier, required=True)
    rerank.add_argument("--side", choices=SIDE_CHOICES, required=True)
    rerank.add_argument("--k", type=_positive_int, action="append", required=True)
    rerank.set_defaults(handler=command_rerank_pool)

    from .entailment_fit import command_fit_entailment_floor

    entail = commands.add_parser(
        "fit-entailment-floor", help="fit the (d) floor on a fit-side rerank-pool run"
    )
    entail.add_argument("--project-root", type=Path, required=True)
    entail.add_argument("--rerank-run-id", type=_identifier, required=True)
    entail.add_argument("--run-id", type=_identifier, required=True)
    entail.set_defaults(handler=command_fit_entailment_floor)

    from .restore_prompts import SIDE_CHOICES as RESTORE_SIDES
    from .restore_prompts import command_restore_prompts

    restore = commands.add_parser(
        "restore-prompts", help="diacritics restoration of one side of a query set"
    )
    _base_arguments(restore)
    restore.add_argument("--code-root", type=Path)
    restore.add_argument("--restorer-profile", type=Path, required=True)
    restore.add_argument("--base", type=Path, required=True)
    restore.add_argument("--queries", type=Path, required=True)
    restore.add_argument("--split", type=Path, required=True)
    restore.add_argument("--side", choices=RESTORE_SIDES, required=True)
    restore.add_argument("--run-id", type=_identifier, required=True)
    # Decision 383: GPU model work runs in chunks with a cool-down between them.
    restore.add_argument("--chunk-size", type=_positive_int, required=True)
    restore.add_argument("--cool-down-seconds", type=_non_negative_float, required=True)
    restore.set_defaults(handler=command_restore_prompts)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        summary = arguments.handler(arguments)
    # StoreError and the vector-cache error are ValueErrors; EvaluationError and the
    # retrieval errors are RuntimeErrors.
    except (ValueError, RuntimeError, OSError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=False, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
