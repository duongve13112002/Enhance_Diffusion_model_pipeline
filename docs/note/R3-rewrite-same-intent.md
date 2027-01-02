# Rewrite intent and reader scope

R-261 and R-267, decisions 787 and 790. Named Claude generation evaluates a changed prose
rewrite with one text-only [same-intent verdict](../../contracts/PROMPT_REWRITE_SAME_INTENT.md).
The generation verifier continues to judge the original ledger. The verdict must come from the
configured model and a provider listed under `verification.attesting_providers`.

Add `vlm.enhancement.same_intent` to the rendered `demo706-gen-r6e.local.yaml`, with
`enabled: true`, `max_calls_per_job: 1`, `timeout_seconds: 30.0` and
`max_output_tokens: 1024` as in the
[c11-haiku-laptop-2 overlay](../../configs/overlays/c11-haiku-laptop-2-gen.example.yaml).
The rewrite and verdict share the existing `prompt_enhancement_primary` partition. At the
40-call partition, at most 20 changed rewrites can each receive both calls if no other work has
spent the partition. Each dispatch still reserves its own ledger row. The reusable
[direct-route overlay](../../configs/overlays/rewrite-same-intent.example.yaml) enables the
same protocol for the configured local or Gemini enhancer. The OpenAI `prompt_enhancement`
role takes the check from the commented block of the
[OpenAI example](../../configs/overlays/openai-vlm.example.yaml) (T46 slice B, off by default):
one rewrite and one judge call per job, each sent once whatever `max_retries` says, and the
rewrite is sent only when its ledger transaction can also hold a slot for the check
(`openai_check_holds`); otherwise nothing is sent and the plain prompt is used. Known limit
(second review, open): the hold expires by wall time, so a forward clock step during a job
can free it early and a restarted host waits for the wall expiry; no cap is exceeded, a job
may then pay a rewrite it cannot check. Offline evidence only. Those providers keep their existing
ledger proof on profiles with the switch disabled. Merged and caller-supplied candidates have
their own admission policies.

A rewrite reader failure keeps its first `reason` and `reason_detail`, drops the candidate
and lets the original reach the generator. The scoped read consumes the same reader allowance.
Image and reference reader failures still stop the job. The generate-then-edit flow uses this
generation stage before invoking correction. The merged edit path has its own rewrite proof.

Verification scope is CPU with synthetic replies, request binding and ledger state. Model
judgement quality, latency and GPU requalification require live measurements.
