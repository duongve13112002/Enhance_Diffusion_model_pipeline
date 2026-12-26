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
