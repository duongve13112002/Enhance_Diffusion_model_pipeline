"""Secondary exact call-site allowlists; the primary gate is the live store lease.

Attempt 7 adds the release-gate inventory: the private reader has exactly three callers
inside the access layer, every transport invocation that can carry automatic material
runs through ``release_to_transport`` or its async twin, wire recipes are built only by
the three qualified consumers, and the gate-consumer modules start threads or tasks only
through the admitted seams or on byte-free paths.

The attempt-7 fix (A7-SOL-N1) inventories every raw or encoded producer as references,
not only calls: a name load, an attribute, an import or an alias of ``_read``,
``_encode``, ``_transform``, ``_Release``, its ``_resolve`` and ``hand_off``, anywhere
in the package, is an exact ``(file, owner, name)`` row. The release object's private
buffers are reachable only from its own four methods. Reflection and private-state
forgery stay outside the declared boundary (ATK-BYP-05).
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction

EXPECTED = Counter(
    {
        ("auto_reference_access.py", "_read", "read_auto_reference_image"): 1,
        # Integration shares the same refusing reader with transaction-bound placement.
        ("correction_jobs.py", "_read_artifact", "_read_artifact_record"): 1,
        ("correction_jobs.py", "read_auto_reference_image", "_read_artifact_record"): 1,
        # Reads only records filtered to kind DELIVERABLE (a bounded JSON record, never
        # AUTO_REFERENCE_IMAGE or a derived kind); the image bytes go through
        # ``read_artifact`` (R3-ALWAYS-IMAGE B3a, 98fce996).
        ("correction_jobs.py", "current_deliverable", "_read_artifact_record"): 1,
        # Locked recovery checks the job's typed request JSON, source image, optional reference
        # bundle document and optional user mask against the submission digest. It returns only
        # a completeness result and never reads the automatic image kind.
        ("correction_jobs.py", "_submitted_inputs_complete", "_read_artifact_record"): 4,
        ("correction_jobs.py", "_read_artifact_record", "_read_stable_artifact"): 1,
        # Integrity reads compare content/digest and export metadata/counts only.
        # No-clobber publication verifies the winner through one shared integrity read.
        # The publish and read-back moved from ``add_artifact`` into ``_stage_artifact``
        # (R3-ALWAYS-IMAGE B3a, 98fce996) so deliverable staging shares it; the read-back
        # is only hashed and compared, never returned.
        ("correction_jobs.py", "_stage_artifact", "_read_stable_artifact"): 1,
        ("correction_jobs.py", "_drain_auto_reference_images", "_read_stable_artifact"): 1,
        (
            "reviewed_authorizations.py",
            "_dispatch_auto_reference_grant",
            "bound_auto_reference_lease",
        ): 1,
    }
)
DOORS = {row[2] for row in EXPECTED}

# The release gate inventory (A7): callers of the private reader, every transport
# invocation carrying automatic material, and every wire-recipe construction.
GATE_EXPECTED = Counter(
    {
        ("auto_reference_access.py", "verify_material", "_read"): 1,
        ("auto_reference_access.py", "_encode", "_read"): 1,
        ("auto_reference_access.py", "transformed_reference", "_read"): 2,
        # Name collision, not a reader: the concept-retrieval client's own ``_read`` (an HTTP
        # response -> bounded bytes); the module imports no reference access and its request
        # carries concept text only (R3-CONCEPT-WIRING).
        ("concept_retrieval_client.py", "retrieve", "_read"): 1,
        # Same collision, W1 pool client: ``_read`` bounds the response bytes and its JSON depth;
        # it imports no reference access (R3-ROUTE-A W1).
        ("concept_pool_client.py", "pool", "_read"): 1,
        # Lazy activation calls the owned HTTP member fetch, with digest and deadline checks.
        # It has no store lease or private access-layer producer.
        ("auto_reference_client.py", "__getitem__", "_read"): 1,
        # OCR passes one prepared request image to its provider callback after reserving
        # an OCR call. See test_cloud_factory_dispatches_verified_sdk_shape_and_persistent_budget.
        ("ocr_cloud_reader.py", "_read_batch", "_read"): 1,
        # TextMarkShadow reads the submitted editor source and final candidate for OCR only.
        # Its namesake reads use neither automatic-reference material nor a release grant.
        # ``enforce_record`` (aud009) is the job-record counterpart of ``_observe``: one OCR read
        # of the submitted candidate on the owner loop, bounded by the read budget.
        ("candidate_text.py", "start", "_read"): 1,
        ("candidate_text.py", "_observe", "_read"): 1,
        ("candidate_text.py", "enforce_record", "_read"): 1,
        ("openai_images_editor.py", "_invoke_transport", "release_to_transport_async"): 1,
        ("openai_images_editor.py", "_admitted_edit", "release_to_transport"): 1,
        ("gemini_editor.py", "_admitted_edit", "release_to_transport_async"): 1,
        ("qwen_client.py", "_admitted_inline_completion", "release_to_transport"): 1,
        ("qwen_client.py", "_admitted_inline_completion", "release_to_transport_async"): 1,
        ("openai_images_editor.py", "_multipart_file", "ReferenceWireValue"): 1,
        ("gemini_editor.py", "_image_block", "ReferenceWireValue"): 1,
        ("qwen_client.py", "_build_inline_messages", "ReferenceWireValue"): 1,
        # Decision 555 (1A): the Gemini reference judge hands the guarded bundle images to the
        # provider only inside the release gate (one release per judge call, in ``_call``).
        ("reference_judge_providers.py", "_call", "release_to_transport"): 1,
        ("reference_judge_providers.py", "_call", "ReferenceWireValue"): 1,
    }
)
GATE_NAMES = {row[2] for row in GATE_EXPECTED}

# Modules that hold automatic material between preparation and transport. They may start
# threads or tasks only through the admitted seams; the listed byte-free seams are the
# exceptions (an unadmitted task would inherit its creator's operation token).
GATE_CONSUMER_MODULES = (
    "auto_reference_access.py",
    "auto_reference_audit.py",
    "auto_reference_execution.py",
    "auto_references.py",
    "gemini_editor.py",
    "openai_images_editor.py",
    "qwen_client.py",
    "reference_judge_providers.py",
    "visual_composition.py",
    "visual_verifier.py",
)
THREAD_SEAMS = {
    "to_thread",
    "run_in_executor",
    "ThreadPoolExecutor",
    "Thread",
    "Timer",
    "create_task",
    "ensure_future",
    "gather",
    "run_coroutine_threadsafe",
}
EXPECTED_SEAMS = Counter(
    {
        # The managed pool enters and leaves its context off the loop; no bytes cross.
        ("qwen_client.py", "_release", "to_thread"): 1,
        ("qwen_client.py", "lease", "to_thread"): 1,
        ("qwen_client.py", "lease", "create_task"): 3,
        # Ledger settlement and transport close carry no automatic material.
        ("gemini_editor.py", "_admitted_edit", "create_task"): 1,
        ("openai_images_editor.py", "close", "create_task"): 1,
    }
)
ADMITTED_SEAMS = {
    "submit_ephemeral_cpu_work",
    "run_admitted_thread",
    "run_non_abandonable_thread",
    "admit_task",
}

# A7-SOL-N1: every producer of raw or encoded automatic material and of the resolved
# plan, inventoried by reference (name, attribute, import, alias), not only by call.
PRODUCERS = {"_read", "_encode", "_transform", "_Release", "_resolve", "hand_off"}
PRODUCER_EXPECTED = Counter(
    {
        ("auto_reference_access.py", "verify_material", "_read"): 1,
        ("auto_reference_access.py", "_encode", "_read"): 1,
        ("auto_reference_access.py", "transformed_reference", "_read"): 2,
        ("auto_reference_access.py", "_resolve", "_encode"): 1,
        ("auto_reference_access.py", "_read", "_transform"): 1,
        ("auto_reference_access.py", "transformed_reference", "_transform"): 1,
        # Scope/active-release annotations and owned gate constructors.
        ("auto_reference_access.py", "<module>", "_Release"): 2,
        ("auto_reference_access.py", "release_to_transport", "_Release"): 1,
        ("auto_reference_access.py", "release_to_transport_async", "_Release"): 1,
        ("auto_reference_access.py", "__init__", "_resolve"): 1,
        ("auto_reference_access.py", "_resolve", "_resolve"): 2,
        ("auto_reference_access.py", "release_to_transport", "hand_off"): 1,
        ("auto_reference_access.py", "release_to_transport_async", "hand_off"): 1,
        ("auto_reference_access.py", "_release_in_worker", "_Release"): 1,
        ("auto_reference_access.py", "prepare", "_Release"): 1,
        ("auto_reference_access.py", "prepare", "hand_off"): 1,
        # Name collision, not a reader: the generation pipeline's own ``_resolve``
        # method (submission -> ResolvedSubmission) shares the producer's name.
        # ``validate_submission`` (R3-REQUEST-V2, 7b029f23) screens a request through it too.
        ("generation_pipeline.py", "submit", "_resolve"): 1,
        ("generation_pipeline.py", "validate_submission", "_resolve"): 1,
        ("generation_pipeline.py", "_restore_submission", "_resolve"): 1,
        # Queue replay resolves its stored submission under the current generation profile.
        # This is the same request resolver and does not read automatic-reference image bytes.
        ("generation_pipeline.py", "_queued_request", "_resolve"): 1,
        # Name collision, not a reader: the method comparison's own ``_resolve``
        # (project-path containment -> Path); the module imports no reference access.
        ("method_comparison.py", "read_spec", "_resolve"): 1,
        ("method_comparison.py", "_labels", "_resolve"): 1,
        ("method_comparison.py", "load_run", "_resolve"): 2,
        # Name collision, not a reader: the loop variable ``_read`` that ``_read_ocr`` in
        # ``generation_acceptance.py`` uses to ignore the OCR reading while it scans the per-reader
        # outcomes for the first failure; the module imports only ``is_release_refusal`` and
        # ``AutomaticReferenceImage`` from the access module (RATCHET-1043).
        ("generation_acceptance.py", "_read_ocr", "_read"): 1,
        # Name collision, not a reader: the SAM count route's own ``_read`` (caller-supplied
        # source and candidate payloads -> counts, run in a worker thread); the module
        # imports no reference access (R3-COUNT-ROUTES, 37f84502).
        ("count_route_reading.py", "read", "_read"): 1,
        # Name collision, not a reader: the concept-retrieval client's own ``_read`` (HTTP
        # response status and body checks); the module imports no reference access
        # (R3-CONCEPT-WIRING).
        ("concept_retrieval_client.py", "retrieve", "_read"): 1,
        # Same collision, W1 pool client (HTTP response -> bounded bytes; no reference access).
        ("concept_pool_client.py", "pool", "_read"): 1,
        # The same HTTP callback is captured at construction and called once per fetched member.
        ("auto_reference_client.py", "__init__", "_read"): 1,
        ("auto_reference_client.py", "__getitem__", "_read"): 1,
        # Same OCR callback name collision as in GATE_EXPECTED.
        # The constructor stores the provider callback before the guarded use.
        ("ocr_cloud_reader.py", "__init__", "_read"): 1,
        ("ocr_cloud_reader.py", "_read_batch", "_read"): 1,
        # Same TextMarkShadow OCR call sites as in GATE_EXPECTED.
        ("candidate_text.py", "start", "_read"): 1,
        ("candidate_text.py", "_observe", "_read"): 1,
        ("candidate_text.py", "enforce_record", "_read"): 1,
        # The Mistral worker encodes its own batch into embedding vectors (decision 839).
        # It does not import the automatic-reference access layer.
        ("mistral_multimodal_embedding_backend.py", "_encode_with_oom_split", "_encode"): 1,
    }
)
RELEASE_METHODS = {"__init__", "_resolve", "hand_off", "clear", "retry_delays"}
RELEASE_BUFFERS = {"_resolved", "_owned"}
RELEASE_BUFFER_EXPECTED = Counter(
    {
        ("__init__", "_owned"): 1,
        ("__init__", "_resolved"): 2,
        ("_resolve", "_owned"): 2,
        ("hand_off", "_resolved"): 1,
        ("clear", "_resolved"): 1,
        ("clear", "_owned"): 2,
    }
)


def _owner_walk(trees):
    def walk(node, filename, owner="<module>"):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            owner = node.name
        yield node, filename, owner
        for child in ast.iter_child_nodes(node):
            yield from walk(child, filename, owner)

    for name, tree in trees.items():
        yield from walk(tree, name)


def _called_name(node):
    if isinstance(node, ast.Call):
        func = node.func
        return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
    return None


_FileSites = tuple[Mapping[tuple[str, ...], int], ...]


class _SiteCounts(NamedTuple):
    doors: Counter[tuple[str, ...]]
    gates: Counter[tuple[str, ...]]
    seams: Counter[tuple[str, ...]]
    producers: Counter[tuple[str, ...]]


def _module_sites(filename: str, tree: ast.Module) -> _FileSites:
    """Count all four package-wide allowlists in one owner-preserving walk."""
    sites = _SiteCounts(Counter(), Counter(), Counter(), Counter())
    for node, _filename, owner in _owner_walk({filename: tree}):
        if isinstance(node, ast.Attribute) and node.attr in DOORS:
            sites.doors[(filename, owner, node.attr)] += 1
        name = _called_name(node)
        if name in GATE_NAMES:
            sites.gates[(filename, owner, name)] += 1
        if filename in GATE_CONSUMER_MODULES and name in THREAD_SEAMS:
            sites.seams[(filename, owner, name)] += 1
        # Producer references include names, attributes and imports, including aliases.
        if isinstance(node, ast.Name):
            names = [node.id]
        elif isinstance(node, ast.Attribute):
            names = [node.attr]
        elif isinstance(node, ast.ImportFrom):
            names = [alias.name for alias in node.names]
        else:
            continue
        for name in names:
            if name in PRODUCERS:
                sites.producers[(filename, owner, name)] += 1
    # No reusable ASTs or writable counters are retained by the mutation-test snapshot.
    return tuple(MappingProxyType(counts) for counts in sites)


def _merge_file_sites(files: Iterable[_FileSites]) -> _SiteCounts:
    merged = _SiteCounts(Counter(), Counter(), Counter(), Counter())
    for file_sites in files:
        for total, rows in zip(merged, file_sites, strict=True):
            total.update(rows)
    return merged


def _release_class(trees):
    tree = trees["auto_reference_access.py"]
    return next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "_Release"
    )


def release_buffer_access(trees):
    """Inside the access module, the release's buffers are touched only by its methods.

    Other modules never hold a release (``_Release`` references are inventoried above
    and the gate functions return the transport's result), so an attribute of the
    same name elsewhere is unrelated; reaching a release through ``_Scope.releases``
    is private-state forgery, outside the declared boundary.
    """

    found: Counter[tuple[str, ...]] = Counter()
    inside: set[int] = set()
    for method in _release_class(trees).body:
        if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)):
            inside.update(id(node) for node in ast.walk(method))
    access = {"auto_reference_access.py": trees["auto_reference_access.py"]}
    for node, _filename, owner in _owner_walk(access):
        if isinstance(node, ast.Attribute) and node.attr in RELEASE_BUFFERS:
            key = owner if id(node) in inside else f"outside:{owner}"
            found[(key, node.attr)] += 1
    return found


def release_methods(trees):
    return {
        node.name
        for node in _release_class(trees).body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _inventory_with_release(sites: _SiteCounts, access_tree: ast.Module):
    access = {"auto_reference_access.py": access_tree}
    return (
        *sites,
        release_buffer_access(access),
        release_methods(access),
    )


def inventory(trees: Mapping[str, ast.Module]):
    """Fresh structural inventory, with no snapshot or cached test verdict."""
    sites = _merge_file_sites(_module_sites(name, tree) for name, tree in trees.items())
    return _inventory_with_release(sites, trees["auto_reference_access.py"])


@dataclass(frozen=True)
class _PackageAnalysis:
    sources: Mapping[str, str]
    file_sites: Mapping[str, _FileSites]
    _scan_file = staticmethod(_module_sites)

    @classmethod
    def from_sources(cls, sources: Mapping[str, str]) -> _PackageAnalysis:
        frozen_sources = MappingProxyType(dict(sources))
        file_sites = MappingProxyType(
            {
                name: cls._scan_file(name, ast.parse(source))
                for name, source in frozen_sources.items()
            }
        )
        return cls(frozen_sources, file_sites)

    def fresh_tree(self, filename: str) -> ast.Module:
        return ast.parse(self.sources[filename])

    def sites(self, changes: Mapping[str, ast.Module] | None = None) -> _SiteCounts:
        files = dict(self.file_sites)
        if changes is not None:
            # A changed file replaces its entire contribution, even if it contains no rows.
            files.update({name: self._scan_file(name, tree) for name, tree in changes.items()})
        return _merge_file_sites(files.values())

    def inventory(self, changes: Mapping[str, ast.Module] | None = None):
        access_tree = (
            changes["auto_reference_access.py"]
            if changes is not None and "auto_reference_access.py" in changes
            else self.fresh_tree("auto_reference_access.py")
        )
        return _inventory_with_release(self.sites(changes), access_tree)


INVENTORY_EXPECTED = (
    EXPECTED,
    GATE_EXPECTED,
    EXPECTED_SEAMS,
    PRODUCER_EXPECTED,
    RELEASE_BUFFER_EXPECTED,
    RELEASE_METHODS,
)


def package_sources() -> dict[str, str]:
    assert image_correction.__file__ is not None
    root = Path(image_correction.__file__).parent
    return {
        path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
        for path in root.rglob("*.py")
    }


def package_trees() -> dict[str, ast.Module]:
    return {name: ast.parse(source) for name, source in package_sources().items()}


@pytest.fixture(scope="module")
def package_analysis() -> _PackageAnalysis:
    return _PackageAnalysis.from_sources(package_sources())


def test_only_the_materializer_can_call_the_store_automatic_image_door(package_analysis):
    assert package_analysis.sites().doors == EXPECTED


def test_recovery_reader_binds_only_the_four_submission_artifact_kinds():
    path = Path(image_correction.__file__).with_name("correction_jobs.py")
    tree = ast.parse(path.read_text(encoding="utf-8"))
    kinds = next(
        node.value
        for node in tree.body
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "_REQUEST_INPUT_KINDS"
    )
    assert isinstance(kinds, ast.Tuple)
    assert {ast.unparse(kind) for kind in kinds.elts} == {
        "CorrectionArtifactKind.REQUEST",
        "CorrectionArtifactKind.SOURCE_IMAGE",
        "CorrectionArtifactKind.REFERENCE_BUNDLE",
        "CorrectionArtifactKind.USER_MASK",
    }
    store = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "CorrectionJobStore"
    )
    recovery = next(
        node
        for node in store.body
        if isinstance(node, ast.FunctionDef) and node.name == "_submitted_inputs_complete"
    )
    assert Counter(
        ast.unparse(node)
        for node in ast.walk(recovery)
        if isinstance(node, ast.Call) and _called_name(node) == "_read_artifact_record"
    ) == Counter(
        (
            "self._read_artifact_record(inputs[CorrectionArtifactKind.REQUEST][0])",
            "self._read_artifact_record(source)",
            "self._read_artifact_record(bundles[0])",
            "self._read_artifact_record(masks[0])",
        )
    )
    assignments = {ast.unparse(node) for node in ast.walk(recovery) if isinstance(node, ast.Assign)}
    required = ast.parse(
        "artifacts = self._artifacts_for_job(connection, job.job_id)\n"
        "inputs = {kind: tuple(item for item in artifacts if item.kind is kind) "
        "for kind in _REQUEST_INPUT_KINDS}\n"
        "source = inputs[CorrectionArtifactKind.SOURCE_IMAGE][0]\n"
        "bundles = inputs[CorrectionArtifactKind.REFERENCE_BUNDLE]\n"
        "masks = inputs[CorrectionArtifactKind.USER_MASK]\n"
    )
    assert {ast.unparse(node) for node in required.body} <= assignments


@pytest.mark.parametrize("door", sorted(DOORS))
def test_an_added_reader_or_alias_changes_the_exact_allowlist(door, package_analysis):
    changed = {"future_reader.py": ast.parse(f"def helper(store):\n    return store.{door}\n")}
    assert package_analysis.sites(changed).doors != EXPECTED


def test_removing_the_only_image_door_is_detected(package_analysis):
    changed = {"auto_reference_access.py": ast.parse("")}
    assert package_analysis.sites(changed).doors != EXPECTED


def test_every_byte_return_and_transport_path_goes_through_the_release_gate(package_analysis):
    sites = package_analysis.sites()
    assert sites.gates == GATE_EXPECTED
    assert sites.seams == EXPECTED_SEAMS


@pytest.mark.parametrize("name", sorted(GATE_NAMES | THREAD_SEAMS))
def test_an_added_gate_caller_or_thread_seam_changes_the_inventory(name, package_analysis):
    changed = {
        "qwen_client.py": ast.parse(
            f"def helper(value):\n    return {name}(value)\n"
            if name not in THREAD_SEAMS
            else f"import asyncio\nasync def helper(value):\n    return asyncio.{name}(value)\n"
        )
    }
    sites = package_analysis.sites(changed)
    assert sites.gates != GATE_EXPECTED or sites.seams != EXPECTED_SEAMS


def test_release_recipe_exposes_no_byte_returning_method():
    """ATK-BYP-02: the wire recipe has no resolver; only the gate's private encoder reads."""
    path = Path(image_correction.__file__).with_name("auto_reference_access.py")
    tree = ast.parse(path.read_text(encoding="utf-8"))
    classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}
    methods = {
        node.name
        for node in classes["ReferenceWireValue"].body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assert methods == {"__init__", "image", "encoding", "__setattr__", "__repr__", "__reduce_ex__"}
    carrier = {
        node.name
        for node in classes["AutomaticReferenceImage"].body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assert carrier == set()


def test_hand_off_computes_no_encoding_under_the_lock():
    """ATK-TOC-01 and A7-SOL-F3: the handoff only checks and commits under the lock.

    Encodings happen in the release constructor; the locked section calls nothing but
    ``_check_release`` and never invokes a transport.
    """
    path = Path(image_correction.__file__).with_name("auto_reference_access.py")
    release = _release_class({path.name: ast.parse(path.read_text(encoding="utf-8"))})
    section = next(
        node
        for node in release.body
        if isinstance(node, ast.FunctionDef) and node.name == "hand_off"
    )
    called = {_called_name(node) for node in ast.walk(section)} - {None}
    assert called == {
        "monotonic",
        "_check_release",
        "_handoff_reservation",
        "require_current",
        "AutoReferenceRevokedError",
    }
    locked = [node for node in ast.walk(section) if isinstance(node, ast.With)]
    assert len(locked) == 2
    leaf = next(node for node in locked if isinstance(node.items[0].context_expr, ast.Name))
    assert isinstance(leaf.items[0].context_expr, ast.Name)
    assert leaf.items[0].context_expr.id == "AUTHORITY_LOCK"
    assert {_called_name(node) for node in ast.walk(leaf)} - {None} == {
        "_check_release",
        "AutoReferenceRevokedError",
    }
    constructor = next(
        node
        for node in release.body
        if isinstance(node, ast.FunctionDef) and node.name == "__init__"
    )
    assert "_resolve" in {_called_name(node) for node in ast.walk(constructor)}


# A7-SOL-N1: the producer inventory and its negative controls.


def test_every_producer_reference_is_inventoried():
    assert inventory(package_trees()) == INVENTORY_EXPECTED


def test_custody_module_cannot_call_the_automatic_reference_encoder(package_analysis):
    mutated = _with_added_source(
        package_analysis,
        "qwen_process_custody.py",
        "from image_correction.auto_reference_access import _encode\n"
        "def release_recipe(recipe):\n    return _encode(recipe)\n",
    )
    after = package_analysis.sites(mutated).producers
    before = package_analysis.sites().producers
    assert after - before == Counter(
        {
            ("qwen_process_custody.py", "<module>", "_encode"): 1,
            ("qwen_process_custody.py", "release_recipe", "_encode"): 1,
        }
    )


def _with_added_source(analysis: _PackageAnalysis, filename: str, source: str):
    if filename in analysis.sources:
        module = analysis.fresh_tree(filename)
        module.body.extend(ast.parse(source).body)
    else:
        module = ast.parse(source)
    return {filename: module}


def _with_release_method(analysis: _PackageAnalysis, source: str):
    mutated = {"auto_reference_access.py": analysis.fresh_tree("auto_reference_access.py")}
    _release_class(mutated).body.extend(ast.parse(source).body)
    return mutated


def _with_redirected_transport(analysis: _PackageAnalysis):
    """The Images transport invoked directly, bypassing the gate inside the consumer."""

    module = analysis.fresh_tree("openai_images_editor.py")
    replacement = ast.parse(
        "async def _invoke_transport(self, **kwargs):\n"
        "    return await self._transport.edit_image(**kwargs)\n"
    ).body[0]
    replaced = 0
    for node in ast.walk(module):
        if isinstance(node, ast.ClassDef):
            for index, item in enumerate(node.body):
                if isinstance(item, ast.AsyncFunctionDef) and item.name == "_invoke_transport":
                    node.body[index] = replacement
                    replaced += 1
    assert replaced == 1
    return {"openai_images_editor.py": module}


NEGATIVE_CONTROLS = {
    # The reviewer's surviving mutant: a typed public helper exporting an encoding.
    "typed-public-helper": lambda trees: _with_added_source(
        trees,
        "auto_reference_access.py",
        "def unsafe_export(recipe: ReferenceWireValue) -> bytes | str:\n"
        "    return _encode(recipe)\n",
    ),
    "imported-alias": lambda trees: _with_added_source(
        trees,
        "new_consumer.py",
        "from image_correction.auto_reference_access import _encode as export\n"
        "def send(recipe, transport):\n    return transport(export(recipe))\n",
    ),
    "attribute-alias": lambda trees: _with_added_source(
        trees,
        "new_consumer.py",
        "import image_correction.auto_reference_access as access\n"
        "def send(recipe, transport):\n    return transport(access._encode(recipe))\n",
    ),
    "local-alias": lambda trees: _with_added_source(
        trees,
        "auto_reference_access.py",
        "def export(recipe):\n    encoder = _encode\n    return encoder(recipe)\n",
    ),
    "default-argument-alias": lambda trees: _with_added_source(
        trees,
        "auto_reference_access.py",
        "def export(recipe, encoder=_encode):\n    return encoder(recipe)\n",
    ),
    "reader-export": lambda trees: _with_added_source(
        trees,
        "auto_reference_access.py",
        "def export(image):\n    return _read(image)\n",
    ),
    "transform-export": lambda trees: _with_added_source(
        trees,
        "auto_reference_access.py",
        "def export(image):\n    return _transform(_read(image), algorithm='lanczos', width=1,"
        " height=1, max_decode_pixels=1, png_compress_level=0)\n",
    ),
    "release-accessor": lambda trees: _with_release_method(
        trees, "def resolved(self):\n    return self._resolved\n"
    ),
    "release-buffer-reach": lambda trees: _with_added_source(
        trees,
        "auto_reference_access.py",
        "def peek(release):\n    return list(release._owned)\n",
    ),
    "self-handoff-consumer": lambda trees: _with_added_source(
        trees,
        "new_consumer.py",
        "from image_correction.auto_reference_access import _Release\n"
        "def send(plan, transport):\n    return transport(_Release(plan).hand_off())\n",
    ),
    "unadmitted-task": lambda trees: _with_added_source(
        trees,
        "visual_composition.py",
        "import asyncio\nasync def detached(self, call):\n"
        "    return asyncio.create_task(self._execute_async(call))\n",
    ),
    "redirected-transport": _with_redirected_transport,
}


@pytest.mark.parametrize("control", sorted(NEGATIVE_CONTROLS))
def test_an_added_producer_reference_or_redirected_transport_changes_the_inventory(
    control, package_analysis
):
    mutated = NEGATIVE_CONTROLS[control](package_analysis)
    assert package_analysis.inventory(mutated) != INVENTORY_EXPECTED, control
    # The controls never touch shared source or facts in place.
    assert package_analysis.inventory() == INVENTORY_EXPECTED


def _synthetic_sources() -> dict[str, str]:
    return {
        "auto_reference_access.py": (
            "class _Release:\n    def hand_off(self):\n        return self._resolved\n"
        ),
        "qwen_client.py": "def work(value):\n    return _encode(value)\n",
    }


def _source_statements():
    return st.lists(
        st.sampled_from(
            (
                "from access import _encode as export",
                "_encode = callback",
                "alias = access._read",
                "store._read_artifact_record",
                "release_to_transport(value)",
                "asyncio.create_task(value)",
                "def outer():\n    def inner():\n        return _encode(_read())",
                "async def inner():\n    return await service._read(value)",
            )
        ),
        max_size=6,
    )


@given(
    st.sampled_from(("qwen_client.py", "new_consumer.py")),
    _source_statements(),
    _source_statements(),
)
def test_snapshot_replacements_equal_fresh_inventory(filename, original, replacement):
    sources = _synthetic_sources()
    sources["qwen_client.py"] = "\n".join(original)
    trees = {name: ast.parse(text) for name, text in sources.items()}
    analysis = _PackageAnalysis.from_sources(sources)
    baseline = inventory(trees)
    assert analysis.inventory() == baseline

    # Repeat a replacement after an empty replacement under the same key. A stale file-key cache,
    # additive overlay or mutated baseline would disagree with a fresh inventory.
    changed = {filename: ast.parse("\n".join(replacement))}
    empty = {filename: ast.parse("")}
    for edits in (changed, empty, changed):
        assert analysis.inventory(edits) == inventory(trees | edits)
    assert analysis.inventory() == baseline


def test_combined_scan_retains_reference_multiplicity_and_nested_owners():
    filename = "qwen_client.py"
    tree = ast.parse(
        "from access import _encode as export\n"
        "def outer():\n"
        "    def inner():\n"
        "        return (access._encode(_encode(value)), store._read_artifact_record,\n"
        "                asyncio.create_task(_read(value)))\n"
    )
    sites = _merge_file_sites([_module_sites(filename, tree)])
    assert sites.doors == Counter({(filename, "inner", "_read_artifact_record"): 1})
    assert sites.gates == Counter({(filename, "inner", "_read"): 1})
    assert sites.seams == Counter({(filename, "inner", "create_task"): 1})
    assert sites.producers == Counter(
        {
            (filename, "<module>", "_encode"): 1,
            (filename, "inner", "_encode"): 2,
            (filename, "inner", "_read"): 1,
        }
    )


def test_snapshot_scans_only_replaced_files_and_has_no_shared_ast():
    sources = _synthetic_sources()
    calls = []

    class RecordingAnalysis(_PackageAnalysis):
        @staticmethod
        def _scan_file(filename: str, tree: ast.Module) -> _FileSites:
            calls.append(filename)
            return _module_sites(filename, tree)

    analysis = RecordingAnalysis.from_sources(sources)
    assert calls == list(sources)
    baseline = analysis.sites()
    filename = "qwen_client.py"

    changed = analysis.fresh_tree(filename)
    changed.body.clear()
    assert analysis.sites({filename: changed}).producers != baseline.producers
    assert ast.dump(analysis.fresh_tree(filename)) == ast.dump(ast.parse(sources[filename]))
    assert analysis.sites({filename: analysis.fresh_tree(filename)}) == baseline
    assert analysis.sites() == baseline
    assert calls == [*sources, filename, filename]


def test_access_overlays_recompute_release_specific_facts_in_either_order():
    sources = _synthetic_sources()
    trees = {name: ast.parse(text) for name, text in sources.items()}
    analysis = _PackageAnalysis.from_sources(sources)
    baseline = inventory(trees)
    accessor = _with_release_method(analysis, "def owned(self):\n    return self._owned\n")
    outside = _with_added_source(
        analysis, "auto_reference_access.py", "def peek(release):\n    return release._resolved\n"
    )
    for edits in (accessor, outside, outside, accessor):
        expected = inventory(trees | edits)
        assert expected != baseline
        assert analysis.inventory(edits) == expected
        assert analysis.inventory() == baseline


def test_fresh_package_inventory_detects_disk_changes(tmp_path, monkeypatch):
    for name, source in _synthetic_sources().items():
        (tmp_path / name).write_text(source, encoding="utf-8", newline="\n")
    monkeypatch.setattr(image_correction, "__file__", str(tmp_path / "__init__.py"))
    analysis = _PackageAnalysis.from_sources(package_sources())
    baseline = analysis.inventory()
    assert inventory(package_trees()) == baseline

    added = tmp_path / "new_consumer.py"
    added.write_text("from access import _encode\n", encoding="utf-8", newline="\n")
    assert inventory(package_trees()) != baseline
    added.unlink()
    assert inventory(package_trees()) == baseline
    (tmp_path / "qwen_client.py").write_text("", encoding="utf-8", newline="\n")
    assert inventory(package_trees()) != baseline
    assert analysis.inventory() == baseline
