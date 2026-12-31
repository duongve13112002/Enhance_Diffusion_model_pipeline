> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 attempt 3: independent delta review

Reviewed `8dc312c..9c4a19b` on `r3-a3-20261007`; HEAD `9c4a19b4624b34aef0f062236f723a2cab027a42`. No tracked files edited. This report and its embedded CPU probe are the only reviewer evidence to retain after scratch cleanup.

## Finding R3-SOL-F1: P1, incomplete authority invalidation across reference-consuming stages

**Location:** `src/image_correction/correction_pipeline.py:862` (new lease scope ends after the editor call), with the unguarded sibling at `:1048` and `:1050`. This is an incomplete fix of attempt-2 F1, not a new unrelated finding in unchanged code.

**Bug class/root cause:** authority invalidation and lifecycle exclusion are attached to selected call sites rather than every consumer of prepared reference bytes. The new guard encloses `_editor` only. The ordinary visual verifier also consumes `request.references`, after that guard exits. Its production path copies those references in `visual_composition.py:520`, builds actual image attachments in `visual_verifier.py:617`, and uploads them in `visual_composition.py:310`. Neither this call nor its drain owns automatic-reference authority. The later `finalize_auto_reference_result` guard cannot undo an already-dispatched upload or a purge that already claimed completion.

**Exact reproduction:** use the embedded probe, the real store/registry/preparation/support/pipeline, and labelled editor/technical/visual doubles. For ADD and REPLACE, prepare a valid stored bundle and pipeline input. Return a completed editor result. In the technical-verifier seam, revoke the job (or a matching record, rights policy or blob), observe durable purge state `completed`, then return a hash-bound passing technical report. The visual-verifier callback still receives the cached reference image bytes. In the active-visual sibling, revoke from inside the visual callback: purge completes without the expected `AutoReferencePurgeError`. Both variants reproduce the wrong behavior.

**Observed:** all 16 combinations fail the authority invariant: two operations x four revocation selectors x two visual timing positions. Before visual dispatch, the callback receives a reference whose purge is already completed. During visual use, purge completes while that consumer is still active (the HTTP endpoint therefore maps that successful purge to 204).

**Expected:** revocation before visual dispatch prevents that reference-consuming call. Revocation during visual use commits the tombstone but leaves purge incomplete/HTTP 409 until the use drains, and invalidates its returned evidence. Final candidate acceptance remains blocked.

**Minimal fix:** apply the registry-minted use guard, including its before/after checks and nonblocking lease, to the entire reference-consuming visual stage (ordinary and composite branches), or widen the existing pipeline use scope to encompass those consumers. Preserve explicit `auto_reference_authority_revoked` failure handling. Cover actual visual transport dispatch/drain, not just editor and dedicated identity callbacks; do not nest exclusive leases for the same job. Add both barrier regressions as tracked tests.

**Sibling sweep:** reproduced ADD/REPLACE with owner/record/policy/blob notices before and during visual use (16 failures). Source-traced the same pipeline in Gemini (`gemini_correction_route.py:381,442`) and OpenAI Images (`openai_images_correction_route.py:526,569`); both wire `PipelineVisualVerifier`. The composite visual branch at `correction_pipeline.py:1050` has the same missing guard (reasoned). The independently tested editor/dedicated-identity lease, second identity subcall, final store acceptance, and coordinator fail closed; those do not close this visual consumer. No live provider call was made.

## Coverage

| Dimension / criterion | Evidence and result |
|---|---|
| Prepared editor inputs / missing private authority | ADD/REPLACE preparation barriers, public reconstruction regression: pass |
| Owner/record/policy/blob revocation and exact bundle identity | selector/digest properties; stored material regressions; separate store/process lock: pass |
| In-flight editor and dedicated identity use | tracked barriers; post-use invalidation: pass |
| Identity subcalls and editor retries | independent second-subcall probe: pass; Gemini pre-dispatch validator runs for each adapter attempt; OpenAI Images SDK transport has `max_retries=0`, and coordinator refuses ambiguous retries |
| Ordinary/composite visual reference consumers | FAIL, R3-SOL-F1; ordinary stage reproduced in 16 combinations, composite and route propagation source-traced |
| HTTP revoke while a guarded call drains | independent ASGI probe: 409/incomplete with started tombstone and image retained, then 204/completed after lease exit: pass |
| Candidate persistence / final acceptance / coordinator | transactional store and coordinator regressions: pass |
| Cadence without references and startup refusal | absent-block lifecycle, 0.37 precedence, invalid-value cases: pass; null/off select the same independent cadence in the mapper |
| Synthesis flags / attempt-2 regression | both flags false in all ten profiles; all 12 unchanged base byte pins; scoped affected suites: pass |
| Research evidence | table present; project-owned adapter source traced; installed Pydantic 2.13.5 PrivateAttr source/signature verified; no new provider API/dependency claims |
| Configuration audit | all 13 delta rows inspected; cadence/precedence/failure/flags/digest/private authority/lease literals accounted for. The all-use revocation row is not satisfied because of R3-SOL-F1 |
| Security / paths / serialized authority | no secret inspection, installs, network, model or GPU calls; contained scratch and read-only canonical environment; private authority omitted from transport and durable authorization |
| Lifecycle / cleanup | test workers finish/are stopped; exact cleanup outcome appended below; inherited implementer scratch untouched |
| Documentation / frozen candidate | 25/25 author manifest hashes match HEAD files; AGENTS/CLAUDE byte-identical; delta diff check passed; intermediate docs follow deferred integration policy |
| Platforms / quality / performance | Windows CPU/store/contract evidence only; Linux live, GPU/cloud, image quality/performance and broad suite not_run |

## Commands and results

Canonical interpreter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`. Parent, workers in the new revocation module, subprocess regression and mutant child imports select the worktree/copied `src`. `pip` is from that same canonical environment. No dependency modification.

Environment: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3/src`, `CUDA_VISIBLE_DEVICES=-1`; TMP/TEMP/Hypothesis and pytest caches under `.tmp/sol-a3-review`. Forward-slash pytest pythonpath overrides are explicit. At most two workers.

Requested suites and source-origin check:

```powershell
python -m pytest tests/unit/test_b3_best_effort.py::test_source_origin tests/unit/test_auto_reference_revocation.py tests/unit/test_auto_reference_config.py tests/unit/test_auto_reference_off_golden.py -n 2 --hypothesis-profile=explore --basetemp=.tmp/sol-a3-review/main -o cache_dir=.tmp/sol-a3-review/pytest-cache -o pythonpath=$env:PYTHONPATH -q --tb=short
```

Result: **122 passed** (27.49 seconds). New properties select explore but the tracked decorators explicitly cap them at 18/20 examples.

Directly affected suites:

```powershell
python -m pytest tests/unit/test_auto_reference_execution.py tests/unit/test_auto_reference_artifacts.py tests/unit/test_correction_jobs.py tests/unit/test_correction_jobs_api.py tests/unit/test_candidate_coordinator.py tests/unit/test_correction_pipeline.py tests/unit/test_support_assembly.py tests/unit/test_reviewed_authorizations.py tests/unit/test_gemini_correction_route.py tests/unit/test_openai_images_correction_route.py -n 2 --basetemp=.tmp/sol-a3-review/affected -o cache_dir=.tmp/sol-a3-review/pytest-cache -o pythonpath=$env:PYTHONPATH -q --tb=short
```

Result: **487 passed, 1 skipped** (72.69 seconds); skip is the existing directory-link host limitation. Total tracked regression checks: **609 passed, 1 skipped**.

Independent probe command (recreate the embedded module in a new contained scratch directory):

```powershell
python -m pytest .tmp/sol-a3-review/test_review_probes.py -n 2 --basetemp=.tmp/sol-a3-review/visual-sweep -o cache_dir=.tmp/sol-a3-review/pytest-cache -o "pythonpath=$env:PYTHONPATH tests/unit" -q --tb=short
```

Independent HTTP-drain and split-identity probes: **2 passed**. Final visual sibling sweep: **16 failed**, all assertions of the same R3-SOL-F1 class (14.64 seconds). The initial two-case visual probe also failed for these two timing positions; it was expanded, not counted as additional findings. The split-identity fixture initially allowed a synthetic missing-target KeyError, then was tightened with its second target and passed requiring AutoReferenceRevokedError only.

Wider properties: a scratch copy changes only the two test decorators; production source remains unchanged. The optional 2000-example run was interrupted after approximately five minutes because selector examples create a complete SQLite/store fixture each; its partial result is not counted as a passing run. A bounded run uses 200 examples for each property and the explore profile:

```powershell
python -m pytest .tmp/sol-a3-review/wide/test_wide_revocation.py -p tests.conftest -k 'revocation_binding_property or cached_use_requires_exact_bundle_digest' --hypothesis-profile=explore -n 2 --basetemp=.tmp/sol-a3-review/wide-bounded -o cache_dir=.tmp/sol-a3-review/pytest-cache -o "pythonpath=$env:PYTHONPATH tests/unit" -q --tb=short
```

Final bounded result is appended below. Full process command-line census through CIM was denied by the host; no broad process kill was performed. The interrupted directory count stopped at 476; subsequent Python process start times all belonged to the replacement run.

Author mutant sample: M1, M3, M6 and M9 raw `.txt` reports show genuine assertion/refusal failures, not collection errors; all 25 candidate file hashes match the author manifest. No unchanged mutant was rerun.

Two own copied-source mutants: **2/2 killed**, focused tests, `-n 0`, explicit child import-origin assertion. S1 accepts a started revocation by changing use-check `!= "none"` to `== "completed"`; the in-flight editor test fails its FAILED assertion. S2 relaxes independent cadence `gt=0.0` to `ge=0.0`; the zero-value test fails `DID NOT RAISE ValueError`. These are actual runtime assertion kills, not setup failures. No third mutant was needed.

Ruff/mypy/broad suite were not rerun: author results reused under the single-pass review policy; no concrete static-check suspicion. No commit/push.

## Embedded independent CPU probe

The probe below is a temporary test, not production implementation. It can be copied into a fresh worktree-local .tmp file. No tracked change is required.

```python
"""Independent CPU probes; no provider calls and no real credentials."""
import hashlib
import os
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from image_correction.audit_plan import EditOperationKind
from image_correction.correction_jobs import (
    AutoReferencePurgeError, AutoReferenceRevokedError, CorrectionArtifactKind,
)
from image_correction.correction_jobs_api import create_correction_jobs_app
from image_correction.correction_pipeline import CorrectionPipeline
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import EditorResult, EditorResultStatus, RawCandidateProvenance
from image_correction.support_assembly import assemble_correction_pipeline_input
from tests.unit.auto_reference_doubles import NOW, ScriptedJudge
from tests.unit.test_auto_reference_artifacts import populate
from tests.unit.test_auto_reference_execution import Stored, _prepare, _resolved, _support
from tests.unit.test_auto_reference_revocation import finalize, revoke
from tests.unit.test_correction_jobs_api import api_limits, authorize
from tests.unit.test_correction_pipeline import technical_report
from tests.unit.test_correction_runtime import composed_runtime
from tests.unit.test_support_assembly import SamExecutor, _approved, _mask
from tests.unit.test_auto_references import _passed


@pytest.fixture(autouse=True)
def source_origin():
    import image_correction
    assert Path(image_correction.__file__).resolve().is_relative_to(Path(os.environ['PYTHONPATH']).resolve())


@pytest.mark.asyncio
async def test_http_409_until_call_drains(tmp_path):
    runtime_path = tmp_path / '.tmp' / 'tests' / 'runtime'
    runtime_path.mkdir(parents=True)
    runtime = composed_runtime(runtime_path)
    job, bundle, blob = populate(runtime.store)
    bundle_record = next(x for x in runtime.store.artifacts_for_job(job.job_id)
                         if x.kind is CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE)
    image_path = runtime.store.artifact_root / blob.relative_path
    app = create_correction_jobs_app(
        runtime=runtime, limits=api_limits(), planning_factory=lambda *_: None,
        review_resolver=lambda *_: None, review_importer=lambda *_: ('unused', False),
        authorize_request=authorize,
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
        url = f'/v1/correction/jobs/{job.job_id}/automatic-references/revoke'
        with pytest.raises(AutoReferenceRevokedError), runtime.store.auto_reference_use(
            job.job_id, bundle_artifact_sha256=bundle_record.sha256,
            expires_at=NOW + timedelta(days=2), now=lambda: NOW,
        ):
            response = await client.post(url, headers={'x-actor':job.actor_id}, json={'expected_etag':job.etag})
            assert response.status_code == 409, response.text
            assert 'auto_reference_revocation_incomplete' in response.text
            assert runtime.store.auto_reference_purge_state(job.job_id) == 'started'
            assert image_path.exists()
        response = await client.post(url, headers={'x-actor':job.actor_id}, json={'expected_etag':job.etag})
        assert response.status_code == 204, response.text
        assert runtime.store.auto_reference_purge_state(job.job_id) == 'completed'
        assert not image_path.exists()


def test_identity_second_subcall_is_not_dispatched_after_revoke(tmp_path):
    support = _support()
    stored = Stored(tmp_path, support)
    _, prepared = _prepare(stored, support, _resolved())
    item = prepared.identity_items[0]
    extra = replace(item, keyword_id='K2')
    target = prepared.overlay.identity_targets[0].model_copy(update={'keyword_id':'K2'})
    overlay = prepared.overlay.model_copy(update={'identity_targets':(*prepared.overlay.identity_targets, target)})
    prepared = replace(prepared, identity_items=(item, extra), overlay=overlay)
    support = replace(support, policy=support.policy.model_copy(update={'max_extra_vlm_calls':1}))
    judge = ScriptedJudge(default='match')
    def revoke_after_first(**kwargs):
        response = judge(**kwargs)
        with pytest.raises(AutoReferencePurgeError):
            revoke(stored)
        return response
    # Use a one-reference grouping so a second subcall would otherwise be eligible.
    from image_correction.auto_reference_execution import finalize_auto_reference_result
    with pytest.raises(AutoReferenceRevokedError):
        finalize_auto_reference_result(
            _passed(), prepared, registry=stored.registry, authorization=stored.authorization,
            resolved=_resolved(max_identity_reference_images=1), support=support,
            judge=revoke_after_first, owner_run_id='job-1.identity', deadline_monotonic=float('inf'),
        )
    assert len(judge.calls) == 1


@pytest.mark.parametrize('stage', ['before_visual', 'active_visual'])
@pytest.mark.parametrize('selector', ['owner', 'record_ids', 'rights_policy_ids', 'blob_ids'])
@pytest.mark.parametrize('operation', [EditOperationKind.ADD, EditOperationKind.REPLACE])
def test_visual_verification_keeps_revocation_authority(tmp_path, stage, selector, operation):
    sam = SamExecutor((_mask((1, 1, 5, 6)),))
    support = _support(operation)
    if operation is EditOperationKind.REPLACE:
        support = _approved(support, sam)
    stored = Stored(tmp_path, support, verdict='mismatch' if operation is EditOperationKind.REPLACE else 'absent')
    routed, _ = _prepare(stored, support, _resolved())
    work = assemble_correction_pipeline_input(routed, sam_executor=sam,
                                              preservation_strategy=NATIVE_ONLY_PRESERVATION)
    calls = []
    candidate = _passed().editor_result.candidate
    def editor(request, instruction):
        return EditorResult(
            request_id=request.request_id, capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.COMPLETED, candidate=candidate,
            provenance=RawCandidateProvenance(
                provenance_id='probe', request_id=request.request_id,
                capability_id=request.capabilities.capability_id,
                raw_candidate_image_id=candidate.descriptor.image_id,
                raw_candidate_sha256=candidate.descriptor.sha256,
                raw_candidate_byte_count=len(candidate.data), raw_candidate_retained=True,
            ),
        )
    def technical(request, result):
        if stage == 'before_visual':
            revoke(stored, selector)
            assert stored.store.auto_reference_purge_state('job-1') == 'completed'
        return technical_report().model_copy(update={
            'source_sha256':request.source.descriptor.sha256,
            'candidate_sha256':result.candidate.descriptor.sha256,
        })
    def visual(request, result, report):
        assert request.references
        calls.extend(ref.image.descriptor.sha256 for ref in request.references)
        if stage == 'active_visual':
            with pytest.raises(AutoReferencePurgeError):
                revoke(stored, selector)
        else:
            pytest.fail('visual verification received revoked automatic image bytes after completed purge')
        return None
    result = CorrectionPipeline(editor=editor, technical_verifier=technical,
                                visual_verifier=visual, preservation=NATIVE_ONLY_PRESERVATION).run(work)
    if stage == 'before_visual':
        assert calls == [], f'revoked references dispatched to visual verifier: {calls}; result={result.reason_codes}'
    else:
        assert stored.store.auto_reference_purge_state('job-1') == 'started', (
            'purge completed while visual verifier was still using automatic reference bytes')

```

Bounded exploration completed: 2 passed in 90.87 seconds, 200 examples per property. These repeated property cases are reported separately from the 609 distinct tracked regression checks.

## Final cleanup and handoff

Automatic approval review rejected the native PowerShell contained scratch deletion with **"blocked by policy"**, with no narrower reason. No deletion ran; **0 bytes reclaimed**. The verified no-link manifest is `.tmp/sol-a3-review-cleanup.json`: **190,939,189 bytes, 9,144 files, 3,890 directories**, under **270 target trees** (the reviewer scratch and 269 shared fixture trees created in this review's bounded fixture window). Baseline paths are excluded and were rechecked for zero overlap. The interrupted exploration, bounded exploration, focused suites and mutant subprocess tool sessions have all ended. A full CIM process census is not_run because access was denied; later-starting unrelated Python processes were left untouched. No owned server was started. Inherited author scratch/evidence, models, canonical environment, credentials and run evidence remain untouched.

**Current status:** review complete, blocked by the reproduced P1 class R3-SOL-F1; cleanup additionally blocked by host policy.

**What was already done:** delta and all audit rows reviewed; scoped regression suites, explore properties, independent HTTP/identity/visual probes and two targeted mutants completed; frozen candidate hashes and clean tracked Git status verified.

**What the next agent must do:** PM triages R3-SOL-F1 with the other review, fixes the visual consumer at class level, adds before/during visual regressions for both ordinary and composite paths, and removes the manifested reviewer scratch through an authorized operator path after checking it remains owned and idle.

**What must not be repeated:** broad/full-suite testing, unchanged author mutants, old evidence rebinding, secret inspection, unscoped process termination, or treating CPU doubles as live provider/quality evidence. Do not retry the rejected deletion through another tool as a workaround.

Final Git state: clean tracked working tree and index, branch `r3-a3-20261007`, HEAD `9c4a19b`; no commit/push.

VERDICT: FAIL
