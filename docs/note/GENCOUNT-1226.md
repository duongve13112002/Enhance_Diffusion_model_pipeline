# Generation count qualification (R-261, R-256, R-073)

The model infers `main_subject` or `whole_scene` from the original instruction. A checked affirmative reading carries the choice into the blind noun label and requirement digest. GEN V06 applies to scoped count calls. Unresolved or missing scope has no count authority. Edit and historical generation calls retain their protocols.

## Register and measure

The lead reviews the intended scope, true total, language and unique noun quote on each candidate. Include distractors of the same kind. Place one candidate per digest under `data/` or `runs/`. The example needs the file's real SHA-256.

```json
{
  "schema_version": "generation-count-set/1",
  "flow": "generation",
  "set_id": "scope",
  "cases": [
    {
      "case_id": "cups",
      "origin": "lead",
      "image": "runs/labels/cups.png",
      "scope": "main_subject",
      "language": "en",
      "true_total": 2,
      "sha256": "1111111111111111111111111111111111111111111111111111111111111111",
      "claims": [
        {
          "text": "1 cups",
          "kind": "total",
          "expected_total": 1,
          "noun_quote": "cups"
        },
        {
          "text": "2 cups",
          "kind": "total",
          "expected_total": 2,
          "noun_quote": "cups"
        },
        {
          "text": "3 cups",
          "kind": "total",
          "expected_total": 3,
          "noun_quote": "cups"
        }
      ]
    }
  ]
}
```

Register each truth and its valid positive neighbours once. Each probe presents the reader with a candidate, an entity and one dependent count. References are absent. The noun and scope stay constant across claims. Repeated trials on one picture are correlated. This measures the reader under supplied labels. Planner accuracy needs its own evaluation.

Use the project interpreter and `scripts/count_verifier_qualification.py`. Supply the absolute project root and project-relative inputs.

1. Run `generation-digest --project-root ROOT --set runs/labels/set.json`. Review the trial count and pin the digest in the [profile](../../configs/README.md).
2. Use a dedicated share inside the authorized named reader window with the same role, model and generation route. Preflight checks share, reader window and verification role. Every reservation goes through the named reader's existing ledger.
3. Lead-only dispatch uses `generation --project-root ROOT --config configs/qualification.local.yaml --set runs/labels/set.json --output runs/labels/qualification.json --concurrency 1 --confirm-live`. A dispatch failure, reused reservation or changed input aborts the run. Reconcile the ledger before retrying.
Run one `generation` command per registered set at a time. A partial or raced run writes no report and its paid calls are lost. Once any trial of the set holds a ledger reservation, a restart is refused before any call, so it needs a reviewed run plan.

4. Review the rows, true-case hits, negative false attestations and summary. The confidence bound is descriptive. Bind a passing report by path and digest. Keep all candidate files in place. At load and composition the application re-renders the calls and checks the report against the policy, registered labels, images, model, planner and prompt fingerprints.

Only successfully measured scope, language and positive total combinations on the measured shape can attest. A measured mismatch needs both totals covered. Relative claims, references and other ledger shapes stay outside this authority. The laptop exception awaits review. Live accuracy and latency remain unmeasured.

## OpenAI generation route (T55b.2, R-256, R-261, R-267)

Select `count_verification.generation.route: openai` and bind the existing `generation_verifier` role to the reviewed OpenAI vision backend. Use standalone planning with `language_fields.mode: required` and list `openai` in the effective verifier's `attesting_providers`. Both `responses` and `chat_completions` use the same production V06 renderer and its strict structured-output codec. The candidate and the blind, scoped observation are the only visual inputs. Application comparison uses the checked total after receipt. An ordinary job has the same verifier call and original digest as before.

1. Register each trial in the reviewed OpenAI manifest as `mode: generate`, with only role `generation_verifier`, `parent: null`, and one exact position-0 `CANDIDATE` receipt. In set order, enumerate the claims starting at zero across all cases. The job ID is `gen-count-<set_sha256>-<index>`. The original is `OpenAI generation count qualification <job_id>` followed by LF and the exact claim text (`trial_original_prompt` in `openai_generation_count.py`). Use `generation_prompt_sha256` of this original as the manifest key. The existing `transfer_receipt(0, ProviderImage("CANDIDATE", media_type, image_bytes))` produces the receipt. The original and the labels stay off the wire.
2. With `use: qualify_only`, run the same `generation` command above under the authorized OpenAI window. Preflight rebuilds every request and checks the exact grants and aggregate attempt and dollar capacity before dispatch. A failed or retried trial aborts qualification. Reconcile the ledger before rerunning a partial set.
3. Review the `openai-generation-count-qualification/1` report and bind its path and digest under `use: attest`. Keep the reviewed manifest and candidate files available. The report freezes the model, planner, mode, stage, wire, SDK, source contract, labelled rows, and the request, reply and reservation receipts. Loading and composing revalidate the report against the configured variant, exact grants, rebuilt wire bindings, verified images and scores. Keep the manifest and wire settings fixed between measurement and consumption. Adding fresh approvals or changing the wire requires matching evidence. Claude and edit COUNT reports have their own schemas and authority.

The production reading must come from a granted, owned candidate and a settled initial attempt in the measured variant. `qualify_only` and uncovered readings leave COUNT unverified. The opt-in [example](../../configs/overlays/openai-vlm-vision.example.yaml) has no live qualification. Windows CPU tests use labelled HTTP doubles, the installed SDK and the real spend ledger. Paid calls, model quality and latency remain unmeasured.

## Optional COUNT projection for rich jobs

When `count_verification.generation` is a mapping, both `projection` and `inline_qualification` are required. Use `projection: null` to disable the extra reading and `inline_qualification: null` when there is no separate ordinary report. To measure an opt-in profile, set `projection: {enabled: true, provider_id: local, max_calls_per_job: 1}` with route `vlm` and the existing local generation verifier. Select `claude` or `openai` as both provider and route for the corresponding named verifier. A projection mapping takes `max_calls_per_job: 0` when disabled and `1` when enabled. The protocol gives each job one COUNT request ID and one projection slot.

Keep standalone planning, required language fields, automatic selection, a qualified COUNT gate and verification time for both calls. The provider's existing model, endpoint, media bounds and concurrency apply.

- OpenAI also needs `vlm_role_backends.generation_count` and a window role allowance. Register the qualification originals with the `generation_count` role and an exact candidate receipt. Approve that role and its candidate transfer separately for each eligible production original. The ordinary OpenAI generation verifier currently refuses reference-bearing jobs.
- Claude uses the named evaluation verification window with capacity for the extra call, candidate-only transfer authority and one transport attempt. The reader measures and sends the original candidate bytes.
- Local uses the configured generation verifier and its pinned vision connection to measure and read the candidate-only request. It refuses a candidate that the inline client would resize or re-encode.

After measurement, bind the passing projection report under `qualification` with `use: attest`. With an active Claude projection, `inline_qualification` can bind a separate ordinary Claude report. Use distinct registered set IDs for the two measurements. OpenAI requires `inline_qualification: null` because the ordinary and projection profiles have different bound roles and reviewed variants.

The application checks that the original ledger contains one checked exact total and its ID-linked entity, the rich report agrees, and both required and observed totals belong to measured scope and language cells. It records the projected reading beside the rich report. Unknown, conflicting or unqualified readings do not attest. No additional call is made for a satisfied job, another blocking obligation, insufficient time or a stale candidate. A resumed job skips the optional call.
