> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 attempt 5 independent Sol review

Reviewed `efbf135..6045672` on branch `r3-a3-20261007`, starting HEAD `6045672`, on Windows CPU. Assignment: fresh independent GPT-6.1 Sol, high effort; this reviewer did not implement the change. One exhaustive pass, starting with the independently supplied consuming store, issuer membership/fresh evidence, exceptional outcomes, and purge retry/discovery. No runtime, tracked test, configuration or prior evidence edits; no commit or push. During final cleanup another actor advanced HEAD to `0c03502`, adding only `tasks/R3_A3_REVIEW_A5_GEMINI.md`; the reviewed source/test bytes are unchanged. That other review was not read to preserve independent findings.

**Result: FAIL.** The old attempt 4 reproductions are repaired, but four blocking bug classes remain. Token identity membership works; it does not establish that the underlying execution authorization is registered/current or that the carried bytes belong to the grant. Three own copied-source mutants were used: S1 and S2 killed, S3 survived.

## Findings

### R3-A5-SOL-F1 — P1 — a registry-minted token is not bound to a registered current authorization and exact consumed material

**Locations:** `src/image_correction/reviewed_authorizations.py:636`, `:647`, `:666`; `src/image_correction/correction_jobs.py:3226`; `src/image_correction/correction_pipeline.py:630`. **Bug class:** wrong authorization / incomplete admission and material binding. **Reproduced**, three probes. New attempt 5 mint/grant/subject code; the older lack of manifest resolution is a P1 authorization review miss as well.

1. Use the real `prepared_at` fixture, its store/review/bundle, and a fresh `ReviewedExecutionRegistry` on that same store. Construct a typed `ReviewedExecutionAuthorization` with the actual job/request/review/support/visual context, `authorization_id="never-registered"`, and `expires_at=NOW - timedelta(seconds=1)`. Confirm `registry.resolve("never-registered", actor_id="reviewer") is None`. Call `auto_reference_material`, `auto_reference_use`, then `use.dispatch` with a labelled consumer. Repeat with the new registry's `config_sha256="f" * 64` while the manifest keeps the genuine configuration digest.
2. **Observed:** both variants invoke the consumer: `['unregistered expired authorization accepted']`. Neither mint nor recheck resolves the execution authorization, checks its expiry/configuration, or verifies its exact registry payload. **Expected:** refuse before mint/consumer. A planning review plus a caller-built manifest must not become execution authority. The fixture's real artifacts remain intact; no private registry membership table was modified.
3. Independently obtain an ordinary ADD attempt. Replace its first reference's image with `png(999, width, height)`, build a matching validated `ImageDescriptor` and `ImagePayload`, a validated `EditorReferenceBinding` and `EditRequest`, and preserve IDs/assignments. Use public `work.model_copy(update={"edit_request": new_request})`, preserving the genuine token, and run `validate_frozen_input_shape()`. Run a pipeline with the correct independent store and a labelled editor that returns UNSUPPORTED.
4. **Observed:** the editor receives the replacement image, digest `ff651a7eda71175ed62a9f388b005be4b01ab40038f96be2a2b893df9ff9affc`; outcome `unsupported`. **Expected:** zero editor calls and `auto_reference_authority_revoked` for bytes outside the approved grant. The supplied token and store/job are genuine; only the carried material changed. This uses public model construction/copy APIs, without rewriting the registry or a stored artifact.

**Why it matters:** the new membership check proves who created the token object, but a public mint can admit an unregistered/expired manifest, and subject admission checks only job/store while consumers use independently replaceable payloads. Re-reading the stored bundle proves that bundle remains valid, not that it is the material the consumer receives. This is an in-process API authorization defect, not a remote-object-injection claim.

**Minimal fix:** require exact fresh execution-authorization resolution at mint and grant recheck, including index/payload/configuration/expiry/route bindings. Bind the grant to the approved reference material and validate the carrying request/prepared allocation against it before byte consumers. Preserve explicit route-cap/downscale/composite transformations through validated provenance; comparing transformed bytes directly with original blobs would reject legitimate processing.

**Sibling sweep:** constructor, fake reducer/copy, subclass, dead issuer, foreign store/job and scalar restart controls pass. Expired bundle metadata also refuses. Same-store fresh issuer with a stale configuration and unregistered expired typed manifest fails as above. Same-subject replacement bytes reach a real pipeline editor double. Finalization shares the job/store-only admission and a replaceable `PreparedAutoReferences`; its analogous material-binding gap is source-reasoned, not separately executed. Arbitrary mutation of private registry internals was not tested or required.

### R3-A5-SOL-F2 — P2 — container serialization and variadic parameters escape the reader/taint gate

**Locations:** `tests/unit/test_auto_reference_reader_inventory.py:54`, `:62`, `:72`; `tests/unit/test_auto_reference_use_guard.py:271`, `:300`, `:309`. **Bug class:** incomplete reader discovery / taint propagation. **Reproduced**, surviving own mutant S3 plus independent AST/property probes. New attempt 5 structural code.

In a copied `src`, add only `image_correction/review_added_reader.py`:

```python
def _review_indirect_reader(opaque_carrier):
    return opaque_carrier.model_dump(mode="python")["references"][0]["image"]["data"]
```

Run the seven original structural assertions in `test_auto_reference_use_guard.py` and the new package inventory assertion, using the copied source and asserted import origin. All eight pass. In the same copy, obtain a real ADD attempt, revoke/purge its job, call this helper directly with its cached edit request, and compare the result with its original reference bytes. The runtime proof passes: **revoked bytes are returned by an unregistered, unguarded reader**. The helper uses ordinary Pydantic serialization, not private token mutation or a fabricated endpoint.

**Expected:** an added byte reader anywhere under the package fails registration until classified. **Observed:** `.model_dump` and string-key `Subscript` reads do not seed `reads`; the incoming graph consequently never registers this new module/site. Hashing the AST of already discovered sites cannot protect an undiscovered site.

Container siblings also fail: `vars(carrier)[key]` is missed for all generated keys `references`, `reference_images`, `identity_items`, `blobs`, `images`, `data`. The `explore` property minimizes to `key='references'`; a full-package nested `vars` reader with an `opaque_carrier` parameter also leaves inventory unchanged. The current special-case checks string constants *inside* arguments to `vars`, although the key is actually on the enclosing subscript. The initial parameter name `request` incidentally triggered incoming-name registration; using a non-colliding name exposes the structural omission.

Add AST-only helpers `review_identity(*values) -> bytes: return values[0]` and `review_return(request: EditRequest) -> bytes: return review_identity(request.references[0].image.data)`. The fixed point leaves `parameter_taint['review_identity']` empty and never taints its return. Positional extra arguments, `**kwargs` and keyword-unpacking are absent from its mapping. The `*values` case is reproduced; kwargs siblings are reasoned from the same mapper. Existing direct `.data` reads can still trip other checks, so this taint probe alone is not claimed to bypass the complete gate.

**Why it matters:** the mandatory future-reader gate still gives a false pass for an ordinary extraction/serialization helper. **Minimal fix:** propagate carrier taint through serialization, mapping subscripts, aliases, variadic parameters and unpacking; perform discovery/guard classification across the package rather than seeding only a short attribute vocabulary. Add S3 and the container/variadic cases as self-tests; do not regenerate the manifest to bless the bypass.

**Sibling sweep:** attempt 4 S1 now fails both pipeline taint and package inventory; S2 fails package inventory and exact route-site enumeration. Existing imported-alias, new direct helper module, added caller and guard-removal self-tests pass. S3 survives all eight release assertions. Three own mutants total; no author mutant replay.

### R3-A5-SOL-F3 — P2 — transaction-entry failure bypasses refusal cleanup and leaves revoked orphan bytes undiscoverable

**Locations:** `src/image_correction/correction_jobs.py:1362`, `:1367`, `:1580`, `:2771`. **Bug class:** incomplete exceptional publication cleanup / purge-discovery gap. **Reproduced** with the real SQLite busy timeout. The new derived-artifact cleanup depends on entering the metadata transaction.

1. Prepare a real store and cached authority; open a second SQLite connection to its database. Interpose only the publication timing with an `os.replace` hook that first performs the real replace.
2. When a `raw_candidate-*.blob` target is published, revoke/purge through the real owner path, then take `BEGIN IMMEDIATE` on the second connection. This is the permitted file-publication/metadata-registration interleaving plus ordinary database contention.
3. Attempt `store.add_artifact('job-1', RAW_CANDIDATE, 'image/png', b'revoked-derived')`. Its metadata transaction times out with `sqlite3.OperationalError: database is locked`. Release the second connection in `finally`.
4. **Observed:** purge state is `completed`, no RAW_CANDIDATE metadata exists, `auto_reference_purge_targets(include_retained_outputs=True) == ()`, but `raw_candidate-3a1e73c33f9680d824a8038dfa157f0174a11596063e951e3af7b55ae6ebfead.blob` remains. **Expected:** remove the owned refused target or durably retain a discoverable incomplete cleanup obligation. No process crash or filesystem corruption is involved.

**Why it matters:** the tombstone branch's unlink never runs when transaction admission fails. A completed purge cannot discover a payload with no artifact row, so the revoked file remains after refusal and future sweeps exclude the job. This is outside the handoff's named machine-crash limitation.

**Minimal fix:** enclose publication and all registration exits in owned-target cleanup, with explicit committed/retained state; ensure failed cleanup stays discoverable and cannot coexist with a truthful completed drain. Preserve immutable metadata and do not delete another publisher's target.

**Sibling sweep:** ordinary/composite late-revocation windows, successful tombstone admission cleanup, and all six registered derived kinds pass tracked tests. The reproduced raw orphan and the five other kinds share this registration path; those siblings are source-reasoned. Transaction-body/commit exceptions and post-replace validation failures similarly lack general target cleanup; these were inspected, not injected as more mutants. No crash-recovery acceptance claim is made.

### R3-A5-SOL-F4 — P2 — expiry or expiry-triggered exceptional failure is downgraded to normal job cleanup

**Locations:** `src/image_correction/correction_jobs.py:1594`, `:1714`, `:1726`; `src/image_correction/auto_reference_artifacts.py:262`, `:270`. **Bug class:** incomplete rights-drain lifecycle / discovery and reason precedence. **Reproduced**, normal-completion and three exceptional-output cases. The derived-output expansion and reason-aware target filtering are new attempt 5 behavior; the inherited terminal-first sweep becomes insufficient for that expanded contract.

1. Prepare a store, add a raw candidate, and complete `purge_auto_reference_images('job-1', reason='job_ended')`. Advance the retention clock past the bundle expiry and sweep. **Observed:** the candidate remains readable; the completed job-ended marker excludes the job from normal discovery. **Expected:** a rights-expired drain covers the retained derived outputs while normal completion before expiry retains legitimate output.
2. Separately, add a RAW_CANDIDATE, COMPOSITE_CANDIDATE or FINAL_REPORT. In an admitted consumer, advance the registry clock past bundle expiry and raise `asyncio.CancelledError`. The new recheck correctly propagates cancellation and durably records FAILED / `auto_reference_authority_revoked`.
3. Run retention at that expired clock. **Observed for all three kinds:** output is still readable. `record_auto_reference_revocation` writes terminal state directly without a rights-purge marker; the sweep chooses `job_ended` before checking bundle expiry, so it removes only automatic images. Its completed normal marker then removes the job from later periodic discovery. **Expected:** durable revoked outcome plus a rights drain/read refusal for its derived outputs.

**Why it matters:** a job explicitly recorded as authority-revoked retains derived output indefinitely without an additional external notice. T3's negative outcome and T4's no-retained-revoked-output guarantee disagree. Existing explicit revocation notices correctly find normally completed jobs; expiry has no equivalent path.

**Minimal fix:** persist the appropriate irreversible rights invalidation/cleanup obligation when fresh evidence expires, including exceptional exits. Discover normally completed jobs until expiry obligations have been checked, and prioritize expired/unverifiable/revoked rights over image-only terminal cleanup. Keep lease draining, interrupt precedence and normal pre-expiry output retention.

**Sibling sweep:** owner/record/policy/blob notices after normal cleanup, busy-lease retries, `rights_unverifiable` recovery of earlier `rights_revoked`, bounded pagination and all six directly purged kinds pass. Normal completed expiry and cancellation-after-expiry fail. Ordinary exception/KeyboardInterrupt/SystemExit after expiry use the same recheck/record path; source-reasoned siblings. Remaining derived kinds use the same rights read/drain rule. This is a lifecycle gap, not evidence that cancellation type preservation failed.

### R3-A5-SOL-R1 — P3 residual — a successful consumer's exit-time expiry does not itself record a durable outcome

**Location:** `src/image_correction/correction_jobs.py:1719`. **Bug class:** success/exception finalization asymmetry. **Reproduced:** a genuine use runs a consumer that advances the registry clock past bundle expiry and returns. Dispatch raises `AutoReferenceRevokedError`, but the fixture job's `reason_code` remains `None`; the new durable recorder exists only in the exceptional branch. Expected, if the low-level accessor owns the durable negative outcome on every exit, the same revoked reason. Both locks release and the result refuses.

The normal pipeline/coordinator can record its refused result, and the successful-exit check already existed before attempt 5. This is a fail-closed, pre-existing residual, not an independent attempt blocker. Clarify outcome ownership or unify the exit finalizer when addressing F4. Exceptional cancellation/interrupt precedence itself passes.

## Coverage and acceptance

| Dimension | Result and practical limit |
|---|---|
| T1 exact token identity/type, weak issuer lifetime, copy/pickle/scalar restart | Pass tracked and adapted old probes; constructor refuses, public model copies preserve genuine identity |
| T1 trusted consuming store and job | Missing/foreign store and cross-job rejection pass in both pipeline/control tests; both routes supply registry.store through composer |
| T1 actual registered/current execution grant and consumed material | FAIL F1: unregistered expired manifest, foreign configuration issuer and same-job replacement payload |
| T1 fresh stored review/bundle hash/ledger/expiry | Source-traced and focused tests pass those comparisons; these do not cover the execution registry payload or carried material |
| T2 direct helper parameters/returns/aliases and reader manifest | S1/S2 fixed; baseline inventory and self-tests pass; FAIL F2 for serialized containers and variadic propagation |
| T3 BaseException matrix and precedence | Six types with/without revocation pass; CancelledError/KeyboardInterrupt/SystemExit retain identity/type, ordinary errors chain revocation; descriptor-release failure does not swallow interrupt |
| T3 durable exceptional outcome / coordinator | Revocation reason and terminal recognition pass; expiry-driven payload cleanup fails F4; normal exit recorder asymmetry is residual R1 |
| T4 successful refusal cleanup, ordinary and composite | Before persistence, after raw write, before registration, after commit, and successful file/metadata race pass |
| T4 registered output drain and read/late-write refusal | Six derived kinds pass; FAIL F3 for unregistered output on transaction failure, F4 for expiry lifecycle |
| T5 missing-authority exception type | Pass: exact AutoReferenceRevokedError at identity/pipeline/accessor admission |
| Per-consumer and split identity dispatch | Focused deterministic interleavings and explore invocation pass preflight, sent planning, cap, compiler, editor, technical, visual and identity paths; doubles only |
| Leases, busy/nested/cross-store/cross-process use | Focused tests pass nonwaiting refusal and release; no owned server started |
| Purge retry/discovery boundaries | Notice and pending rights retry pass; normal-completion/exceptional expiry fail F4; invisible publication orphan fails F3 |
| Off-mode compatibility and profiles | 12 pinned byte digests pass in 11 tests, including unchanged sglang-profile refusal; all ten profiles remain off with both synthesis switches false |
| Configuration, literals and external APIs | No deployment/schema/profile change. Author's six-row research table and twelve-row audit reviewed. Python 3.12.10/pip 25.0.1 verified locally; all 14 evidence source hashes match. Configuration rows audited individually below |
| Docs, evidence and Git | Task/evidence/attempt 4 report read; scope tests and diff whitespace pass. Evidence JSON head efbf135 describes the implementer's uncommitted base; reviewed candidate is committed 6045672. No prior evidence rebound |
| Security/platform/performance | Windows CPU, synthetic images, real local stores/locks and in-process ASGI. No secrets inspection, installs, GPU/model/provider/socket-network calls; canonical venv read-only. No quality/performance acceptance |

### Configuration audit of the twelve attempt 5 rows

| Author row / literal class | Reviewed validation and test evidence | Verdict |
|---|---|---|
| Mint key / exact type / weak membership — safety-bound | Constructor/copy/subclass/dead-issuer/restart pass; actual registered-current grant admission fails F1 | FAIL |
| Bundle digest and expiry — artifact-bound | Fresh stored review/bundle checks and expired-bundle refusal pass; manifest expiry is absent under F1 | Scoped pass |
| Independent consuming job/store — safety-bound | Both routes/composer/pipeline wiring read; missing/foreign store/job tests pass; payload membership is missing F1 | Scoped pass |
| Active lock and descriptor lease — safety-bound | Nested/busy/cross-process and exception matrix pass | Pass |
| Recheck/interrupt/negative outcome — safety-bound | BaseException types and precedence pass; rights cleanup after expired exceptional outcome fails F4 | FAIL |
| Revoked reason/error strings / missing authority — protocol-bound | Exact-type T5 and result-reason assertions pass | Pass |
| Derived-kind set/refusal cleanup — safety-bound | Six-kind matrix passes, real transaction-entry failure leaves orphan F3 | FAIL |
| Job-ended versus rights drain / markers — protocol-bound | Pending rights retry and explicit notices pass; expiry is downgraded under F4 | FAIL |
| Retention page bound — configurable | Existing max_recovery_jobs=1 pagination regression passes; no limit changed | Pass |
| Notice selection include_retained_outputs — safety-bound | All four post-cleanup notice selectors pass; periodic expiry selection fails F4 | Scoped pass |
| Reader inventory/taint/two metadata-copy classifications — test-only | AST hashes and existing self-tests pass, container/variadic gate fails F2 | FAIL |
| Synthetic data/property bounds/child timeout — test-only | Labelled fixtures and child-origin controls inspected; no material runtime defaults introduced | Pass |

Reviewer configuration impact: none; only this report is delivered. No new runtime value, literal, model/provider, device/dtype/resource, timeout, worker/concurrency, inference, directory or lifecycle setting was added by the reviewer. The presence of the author's audit does not prove its failing behavioral rows.

## Commands and evidence

`W = D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3`; `P = D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; `S = W/.tmp/review-a5-sol`. Commands use `P -B`, PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, PYTHONPATH=<selected src>, CUDA_VISIBLE_DEVICES=-1. TEMP/TMP/TMPDIR, caches, Hypothesis home and every basetemp are below S. Source imports are asserted in parent, workers and restart children. The review plugin relocates the legacy `project_tmp` fixture to `S/.tmp/tests/<uuid>` so its parents[2] root and approved .tmp child remain valid. Nothing is installed or written to the canonical environment.

Common pytest suffix: `-o pythonpath=<selected src with forward slashes> -p no:cacheprovider -p review_origin --basetemp=S/<run>`. Standard runs use `-q -n 2`; copied-source runs use `-n 1`. Every run was sequential after the preceding run completed except for a short initial overlap between a finishing serial authority run and the focused run; no run requested more than two xdist workers.

| Run / exact selection | Result |
|---|---|
| Initial `test_auto_reference_authority.py`, n=0 | 44 passed; included in later unique count |
| Focused modules: test_auto_reference_authority, test_auto_reference_use_guard, test_auto_reference_reader_inventory, test_auto_reference_revocation, test_auto_reference_artifacts, test_auto_reference_execution, test_correction_jobs, test_candidate_coordinator, test_correction_pipeline, test_composite_pipeline, test_reviewed_authorizations, test_support_assembly, test_gemini_correction_route, test_openai_images_correction_route | 651 passed, 1 Windows directory-link skip, 1 reviewer fixture-layout failure; 223.34 s. That fixture failure is excluded as product evidence |
| Independent appendix probes plus corrected ASGI fixture and `test_only_minted_same_job_same_store_sources_dispatch`, `test_revocation_binding_property`, `--hypothesis-profile=explore` | 7 failed assertion probes, 3 passed controls, 21.47 s; ASGI fixture passes after correction |
| Adapted attempt 4 main/persistence/restart probes from preserved .tmp/sol-a3-a4-review-evidence.json | 12 passed, 11.34 s. Constructor/subclass/restart expectations updated for construction refusal; cancellation expectation updated to mandated interrupt precedence; foreign-store pipeline receives its independent victim store |
| New typed-manifest and expiry-exception probes, plus `test_revocation_interleavings_never_dispatch_revoked_bytes`, `test_auto_reference_atk_table.py`, profile-off selector and `test_evidence_hash_scopes.py`; explore profile | 5 failed assertion probes, 100 passed, 68.71 s |
| `test_auto_reference_off_golden.py` | 11 passed, 2.77 s; all 12 byte pins retained |
| S1 exact attempt 4 pipeline byte-return mutant | Killed by pipeline taint and package inventory; original route guards also pass |
| S2 exact attempt 4 appended OpenAI route byte reader | Killed by package inventory and original route-site enumeration |
| S3 added model_dump container reader | All eight release assertions pass; runtime revoked-byte read proof passes. SURVIVED |
| Git diff whitespace and 14 source hashes in author evidence | Pass; author's static results reused, not rerun |

**Unique tracked regressions:** 762 passed, 1 skipped, after correcting the reviewer-owned fixture layout. Repeated authority/property checks are not added to this count. Independent defect/residual probes: 12 failing assertions; adapted prior probes: 12 passing. Mutant failures are separate from product tests. No fourth mutant or author mutant was used.

The explore switch was supplied on the changed-authority/interleaving properties. Their explicit decorators retain author bounds of 20, 18 and 24 examples despite the wider profile; the reviewer container property has no explicit bound and fails on its minimized reference-key input. Do not report those capped runs as 2,000-example authority sweeps.

Initial non-evidence runs: one invocation used a nonexistent composite test filename and collected no tests; the first independent transaction probe expected a wrapped store error whereas actual SQLite lock admission raises OperationalError, so it was corrected to reach its retained-file assertion. Reviewer fixture layout was corrected as above. None is a product regression. No broad rerun followed these fixes.

## not_run

Full suite, lint/format/flake8, mypy, author mutants, Linux, GPU/model/provider/external-network calls, downloads/installs, live route qualification, image quality/performance, integration/release acceptance and historical evidence requalification: not_run. Static results reused only after verifying the supplied source hashes. No secret file or directory was touched. P3 residual R1 is fail-closed; F1-F4 require PM triage and cannot be accepted as quality evidence.

## Handoff

- **Current status:** REVIEW COMPLETE / FAIL. Four blocking classes and one fail-closed residual; independent Windows CPU/source/store evidence only.
- **What was already done:** read the attempt 5 brief/handoff/research/audit, attempt 4 review and preserved probes, candidate delta/callers/tests; verified evidence hashes; focused regressions, explore probes, prior reproduction replay and three copied-source mutants; report completed.
- **What the next agent must do:** PM deduplicates with Gemini's review and triages F1-F4 before any implementation. Close registered execution/material binding, complete container/variadic discovery, protect all publication exits, and preserve rights cleanup across expiry and exceptional terminalization. Integration documentation and source-bound qualification remain PM-owned.
- **What must not be repeated:** author lint/mypy/mutants or full suite without a new concrete reason; unchanged research, secret inspection, external calls, GPU/provider work, evidence rebinding, automatic commit/push, or treating these labelled doubles as live inference. Do not bless S3 by regenerating the manifest.

## Reproduction source

The following reviewer-owned probe source is embedded to preserve exact inputs/assertions after scratch deletion. Run it with the common environment and worktree source, loading repository tests/conftest.py through a tracked selector such as the profile-off test. The S3 module shown under F2 is created only in a copied src; its eight structural selectors are the seven named original guards (`test_every_reference_read_in_the_pipeline_goes_through_the_accessor`, `test_constructor_dependencies_are_classified`, `test_every_imported_reader_of_a_reference_carrier_is_classified`, `test_identity_bytes_reach_the_judge_only_through_the_accessor`, `test_automatic_references_enter_only_through_the_registered_calls`, `test_route_level_reference_reads_are_enumerated`, `test_route_consumers_are_handed_only_to_the_pipeline`) plus `test_package_readers_and_every_transitive_incoming_edge_are_registered`.

```python
import ast
import hashlib
import os
import sqlite3
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from hypothesis import given, strategies as st
from image_correction.audit_plan import EditOperationKind
from image_correction.auto_reference_artifacts import sweep_auto_reference_retention
from image_correction.correction_jobs import AutoReferenceRevokedError, CorrectionJobStoreError
from image_correction.correction_jobs import CorrectionArtifactKind as Kind
from image_correction.correction_pipeline import CorrectionPipeline, PipelineStatus
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import EditorResult, EditorResultStatus, ImagePayload, EditRequest
from tests.unit.auto_reference_doubles import NOW, png
from tests.unit.test_auto_reference_authority import prepared_at
from tests.unit.test_auto_reference_reader_inventory import inventory, package_trees
from tests.unit.test_auto_reference_revocation import revoke
from tests.unit.test_auto_reference_use_guard import attempt_for


def test_different_bytes_cannot_ride_a_genuine_same_subject_grant(tmp_path):
    attempt = attempt_for(tmp_path, EditOperationKind.ADD, composite=False)
    original = attempt.work.edit_request
    ref = original.references[0]
    data = png(999, ref.image.descriptor.size.width, ref.image.descriptor.size.height)
    descriptor = type(ref.image.descriptor)(**{
        **ref.image.descriptor.model_dump(), 'sha256': hashlib.sha256(data).hexdigest(),
        'byte_count': len(data),
    })
    image = ImagePayload(descriptor=descriptor, data=data)
    new_ref = type(ref)(**{**{name: getattr(ref, name) for name in type(ref).model_fields}, 'image': image})
    new_request = EditRequest(**{
        **{name: getattr(original, name) for name in type(original).model_fields},
        'references': (new_ref, *original.references[1:]),
    })
    changed = attempt.work.model_copy(update={'edit_request': new_request})
    changed.validate_frozen_input_shape()
    calls = []

    def editor(request, instruction):
        calls.append(request.references[0].image.data)
        return EditorResult(request_id=request.request_id, capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.UNSUPPORTED, reason_codes=('labelled_double',))

    def unused(*args, **kwargs):
        pytest.fail('unsupported editor stops before verification')

    result = CorrectionPipeline(auto_reference_store=attempt.stored.store, editor=editor,
        technical_verifier=unused, visual_verifier=unused,
        preservation=NATIVE_ONLY_PRESERVATION).run(changed)
    assert not calls, f'unapproved digest {hashlib.sha256(calls[0]).hexdigest()} reached editor; {result.status}'
    assert result.status is PipelineStatus.FAILED


def test_refused_metadata_transaction_leaves_no_revoked_orphan(tmp_path, monkeypatch):
    stored, _, _ = prepared_at(tmp_path)
    store = stored.store
    original_replace = os.replace
    blocker = sqlite3.connect(store.database_path)

    def publish_then_revoke_and_lock(source, destination):
        original_replace(source, destination)
        if Path(destination).name.startswith('raw_candidate-'):
            revoke(stored)
            blocker.execute('BEGIN IMMEDIATE')

    try:
        with monkeypatch.context() as patch:
            patch.setattr(os, 'replace', publish_then_revoke_and_lock)
            with pytest.raises((CorrectionJobStoreError, sqlite3.OperationalError)):
                store.add_artifact('job-1', Kind.RAW_CANDIDATE, 'image/png', b'revoked-derived')
    finally:
        blocker.rollback()
        blocker.close()
    assert store.auto_reference_purge_state('job-1') == 'completed'
    assert not [a for a in store.artifacts_for_job('job-1') if a.kind is Kind.RAW_CANDIDATE]
    assert store.auto_reference_purge_targets(include_retained_outputs=True) == ()
    assert not list((store.artifact_root / 'job-1').glob('raw_candidate-*.blob'))


def test_return_without_exception_records_expiry_outcome(tmp_path):
    stored, _, prepared = prepared_at(tmp_path)
    def expires_while_successful():
        stored.registry._now = lambda: stored.built.bundle.expires_at + timedelta(seconds=1)
        return 'labelled result'
    with pytest.raises(AutoReferenceRevokedError):
        prepared.use.dispatch(expires_while_successful)
    assert stored.store.get_job('job-1').reason_code == 'auto_reference_authority_revoked'


def test_inventory_discovers_dict_backed_reader():
    trees = package_trees()
    baseline = inventory(trees)
    trees['review_added_reader.py'] = ast.parse(
        'def unregistered_reader(opaque_carrier):\n'
        '    return vars(vars(vars(opaque_carrier)["references"][0])["image"])["data"]\n'
    )
    assert inventory(trees) != baseline


def test_taint_in_varargs_helper():
    from tests.unit.test_auto_reference_use_guard import TaintScan, _pipeline_tree
    tree = _pipeline_tree()
    tree.body.extend(ast.parse(
        'def review_identity(*values) -> bytes:\n'
        '    return values[0]\n'
        'def review_return(request: EditRequest) -> bytes:\n'
        '    return review_identity(request.references[0].image.data)\n'
    ).body)
    scan = TaintScan(tree)
    assert 'values' in scan.parameter_taint.get('review_identity', set())
    assert 'review_identity' in scan.return_taint


def test_retention_expiry_after_normal_cleanup(tmp_path):
    stored, _, _ = prepared_at(tmp_path)
    store = stored.store
    record, _ = store.add_artifact('job-1', Kind.RAW_CANDIDATE, 'image/png', b'derived')
    store.purge_auto_reference_images('job-1', reason='job_ended')
    sweep_auto_reference_retention(store, now=stored.built.bundle.expires_at + timedelta(seconds=1))
    with pytest.raises(AutoReferenceRevokedError):
        store.read_artifact(record.artifact_id)


@given(st.sampled_from(['references', 'reference_images', 'identity_items', 'blobs', 'images', 'data']))
def test_inventory_dict_carrier_property(key):
    trees = {'fresh.py': ast.parse(f'def reader(carrier):\n    return vars(carrier)[{key!r}]\n')}
    assert 'fresh.py:reader' in inventory(trees)


@pytest.mark.parametrize('foreign_config', [False, True])
def test_mint_requires_registered_current_authorization(tmp_path, foreign_config):
    from image_correction.reviewed_authorizations import ReviewedExecutionRegistry, ReviewedExecutionAuthorization
    from image_correction.visual_composition import ReviewedVisualContext
    stored, support, prepared = prepared_at(tmp_path)
    registry = ReviewedExecutionRegistry(stored.store,
        config_sha256='f' * 64 if foreign_config else support.reviewed_plan.provenance.config_sha256,
        now=lambda: NOW)
    authority = stored.registry.resolve_review_bundle('job-1', actor_id='reviewer',
        expected_bundle_sha256=stored.authorization.review_bundle_sha256,
        audit_context=stored.authorization.audit_context)
    authorization = ReviewedExecutionAuthorization(
        authorization_id='never-registered', actor_id='reviewer', job_id='job-1',
        request_sha256=stored.store.get_job('job-1').request_sha256,
        review_bundle_sha256=stored.authorization.review_bundle_sha256,
        config_sha256=support.reviewed_plan.provenance.config_sha256,
        service_id='route-local', capability_id=support.capabilities.capability_id,
        expires_at=NOW - timedelta(seconds=1), support_request=support,
        visual_context=ReviewedVisualContext.from_reviewed_plan(support.reviewed_plan,
            authority=authority, original_prompt=stored.authorization.audit_context.original_prompt),
        audit_context=stored.authorization.audit_context, created_at=NOW - timedelta(seconds=2))
    assert registry.resolve('never-registered', actor_id='reviewer') is None
    material = registry.auto_reference_material(authorization)
    calls = []
    try:
        use = registry.auto_reference_use(authorization, material)
        use.dispatch(lambda: calls.append('unregistered expired authorization accepted'))
    except AutoReferenceRevokedError:
        pass
    assert calls == []


@pytest.mark.parametrize('kind', [Kind.RAW_CANDIDATE, Kind.COMPOSITE_CANDIDATE, Kind.FINAL_REPORT])
def test_expired_exception_has_a_rights_drain_not_only_a_terminal_state(tmp_path, kind):
    import asyncio
    stored, _, prepared = prepared_at(tmp_path)
    store = stored.store
    artifact, _ = store.add_artifact('job-1', kind, 'application/octet-stream', b'derived')
    def expired_interrupt():
        stored.registry._now = lambda: stored.built.bundle.expires_at + timedelta(seconds=1)
        raise asyncio.CancelledError('labelled cancellation after expiry')
    with pytest.raises(asyncio.CancelledError):
        prepared.use.dispatch(expired_interrupt)
    assert store.get_job('job-1').reason_code == 'auto_reference_authority_revoked'
    sweep_auto_reference_retention(store, now=stored.registry._now())
    with pytest.raises(AutoReferenceRevokedError):
        store.read_artifact(artifact.artifact_id)

```

S3 runtime proof, in the copied source with import origin asserted:

```python
from image_correction.audit_plan import EditOperationKind
from image_correction.review_added_reader import _review_indirect_reader
from tests.unit.test_auto_reference_use_guard import attempt_for
from tests.unit.test_auto_reference_revocation import revoke

def test_unregistered_reader_really_reads_revoked_bytes(tmp_path):
    attempt = attempt_for(tmp_path, EditOperationKind.ADD, composite=False)
    original = attempt.work.edit_request.references[0].image.data
    revoke(attempt.stored)
    assert _review_indirect_reader(attempt.work.edit_request) == original

```

## Cleanup and final state

Removed only the verified worktree-owned `.tmp/review-a5-sol` tree: **113,605,172 bytes / 5,161 files / 2,060 directories reclaimed**; 0 link entries removed without following them. No owned scratch remains. The relocated fixture trees were all inside this root; inherited `.tmp` evidence/trees were left untouched. All invoked workers and restart children completed; no server was started. Only `tasks/R3_A3_REVIEW_A5_SOL.md` is added to Git status. Actual branch/HEAD: `r3-a3-20261007` / `0c03502` (another actor's documentation-only Gemini review commit); reviewed candidate remains `6045672`. This reviewer made no commit or push.

VERDICT: FAIL
