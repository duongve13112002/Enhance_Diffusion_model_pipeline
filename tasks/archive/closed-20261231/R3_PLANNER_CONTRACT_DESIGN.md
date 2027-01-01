> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PLANNER-CONTRACT design (no product code)

Agent `sonnet-plancontract` (AI Engineer/BA, Claude Sonnet 5.5, effort high). Branch `r3-plancontract-20261011`. State: DESIGN COMPLETE, awaiting PM/user decisions (section 8). Requirements cited: R-206, R-236, R-244 as named in the brief, plus the coverage and semantics rules of CLAUDE.md section 10 (objects, attributes, counts, identity, relations, events, global context, negation; no vocabulary core; unverifiable results never pass). Decision 261 ("fix the model if possible, otherwise improve the contract") is answered in section 7.

Everything below was measured offline. No GPU, model, network or provider call. Prototype and corpus: `.tmp/plancontract/` (`proto.py`, `oracle.py`, `corpus.py`, `matrix.py`, outputs `matrix_output.txt`, `selfcheck_output.txt`). `proto.py` with default rules reproduces production `resolve_planner_payload` and the trust verdict on all 20 recorded replies (`selfcheck_output.txt`: `diffs 0`).

## 1. Research evidence

| Source (this worktree, branch HEAD) | Raw/summary | Finding | Class |
|---|---|---|---|
| `src/image_correction/requirement_ledger.py` `resolve_planner_payload` (l.639), binding re-check (l.735-754), `assess_coverage` (l.862-905), `validate_complete_graph` | raw | Binding: explicit `depends_on` must equal the entities strictly inside the excerpt when any exist. Verdict: gaps between all requirement spans (long ones too) are counted; `non_visual` is not an input; `min_blocking_uncovered_run_units=1` makes `max_uncovered_unit_fraction` unreachable. `coverage_verdict` is stored on the ledger, not recomputed on decode | code inspection |
| `src/image_correction/prompt_segments.py` `excerpt_is_ambiguous` (l.394), `locate_excerpt`, `excerpt_units` | raw | Ambiguity is substring based (`text.find` twice): `on` is ambiguous inside `afternoon`, `in` inside `single`. First occurrence wins elsewhere | code inspection |
| `src/image_correction/requirement_planner.py`: `PLANNER_PROMPT_REVISION=V11` (l.62), retry gate (l.656-668), `_PLANNER_SYSTEM_TEXT` (l.1007), `_PLANNER_REPAIR_TEXT`, `_feedback_text` (l.1052) | raw | Retry/repair only when the primary is QWEN. A Claude primary gets one NORMAL call. Prompt and repair feedback tell the model to cover words "or list them in non_visual" | code inspection |
| `src/image_correction/reviewed_ledger.py` l.303 | raw | "Reviewed omissions cannot be excused by a model's non-visual assertion" | code inspection |
| `runs/r3-planner-diag/20261011T082149Z/results.json`, `repair-probe.json` | raw | 5 Haiku NORMAL replies and 5 Haiku repair rows (e2e-001/006/022/027/033) | recorded experiment |
| `.tmp/worktrees/r3-plannerdiag/.tmp/plannerdiag/out/diag.json` | raw | 10 Qwen3.5-2B replies (5 normal, 5 repair) | recorded experiment |
| `tests/fixtures/planner_tuning_wp13.json`, `planner_heldout_wp13.json`, `docs/note/N044-wp13-phase-c-atomic-decomposition.md` | raw/summary | 17 gold decompositions (multilingual); gold relations list a participant outside the excerpt | recorded fixture |
| `contracts/REQUIREMENT_PLANNER.md`, `prompts/vlm/requirement-planner.md` | summary | Contract text; the `.md` prompt is documentation, runtime text is `_PLANNER_SYSTEM_TEXT` | code inspection |
| `.tmp/plancontract/*` replay of the above through production code and a prototype | raw | Sections 4-5 | offline replay (not live) |

Not read: `.secrets/` (never). The 60 registered prompts are not in this worktree.

## 2. Q1: what each rejecting rule protects, and was the rejection right

Recorded baseline (production code, 20 replies): 1 of 20 trusted. Haiku NORMAL 0/5, Haiku repair 0/5, 2B 1/10.

| Rule | Invariant | False pass without it | Observed | Verdict |
|---|---|---|---|---|
| `segment_not_atomic` (blocking) | Each segment has at least one excerpt of at most 4 units, so the verifier gets a checkable unit | A segment represented only by long prose | 9 of 10 recorded 2B rows (everything in long excerpts) | Reply defect. But the rule is **too weak**: one atomic excerpt satisfies it, so catch-alls pass (below) |
| `binding_inference_conflict` (blocking) | `depends_on` must agree with what the span contains, so a requirement cannot claim participants the text does not show | A relation or attribute attached to the wrong entity | 4 of 5 Haiku NORMAL rows (e2e-006/022/027/033); 8 of 10 evaluable gold fixtures | **Over-strict and unstated.** A relation whose excerpt holds one participant can never name its outside participant ("with a hanging timber signboard" depends on the building). Strict equality only accepts relations that span all participants or none. The prompt never states this. The project's own gold annotations break it |
| `binding_ambiguous` / `binding_unbound` (blocking) | A binding endpoint denotes exactly one span | A binding silently bound to another occurrence | Gold `ja-hat-lettering`; constructed one-word connectors (`on`, `in`, `of`) | Real defect for a bare connector, but under-specified: substring ambiguity makes short connectors unusable, and the prompt does not say so |
| `segment_uncovered` (blocking) | Every segment has some excerpt | An unplanned segment | 0 of 20 | Reply defect when it occurs |
| `binding_duplicate_conflict` (blocking) | One span+kind has one binding | Two meanings for one requirement | 0 of 20 | Reply defect when it occurs |
| `words_uncovered` (advisory) + trust verdict from `assess_coverage` | No source word is silently dropped (negation, count, quoted text) | "no animals" or "exactly three" dropped | All 5 Haiku repairs have **zero** resolver issues and are still `needs_review`: uncovered words are only articles and connectors (`A`, `with`, `resting on containing`, `with in`, `performing slam dunk of`) | **Contract defect, not reply defect.** The prompt and repair feedback say "or list them in non_visual", Haiku did, and the verdict ignores `non_visual` by design (reviewed_ledger.py:303). The Haiku diag claim that e2e-001 repair "would be trusted" is wrong (verdict `needs_review`) |
| Verdict counts long spans as coverage | none intended | **A catch-all sentence accounts for every word it spans** | The only trusted 2B ledger (e2e-027 repair): three `global` items, one atomic, `BAKERY`, signboard, attributes and relations absent. 16 oracle requirements missing | **False pass of the current contract.** Reproduced again on a non-registered prompt (section 5, B-bad) |
| `segment_invalid`, `excerpt_not_found` (advisory) | Ungrounded items never enter the ledger | An invented requirement | 0 of 20 | Correct: the item is dropped (code inspection); a `depends_on` pointing at it blocks via `binding_unbound` |

Config observation: with `min_blocking_uncovered_run_units: 1`, any gap blocks; `max_uncovered_unit_fraction: 0.34` has no effect. Document it or validate the pair at implementation.

## 3. Q2: contract changes that keep every invariant

Stale sets used below:
- **S-prompt**: `src/image_correction/requirement_planner.py` hash users: evidence modules `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification` (source-hash lists); scripts `wp9_gemini_diagnostic`, `wp10_vlm_live_requalification`, `wp13_qwen_live`; `tests/fixtures/r3_depth_inventory.json`; `tests/support/json_parser_inventory.py`; plus every recorded planner measurement bound to `REQUIREMENT_LEDGER_V11` (WP13 planner evidence, Haiku and 2B diag runs).
- **S-ledger**: the same set triggered by `requirement_ledger.py` (and `prompt_segments.py` if unit helpers change). Also the stored `coverage_verdict` is not recomputed on decode, so ledgers trusted under the old rule stay trusted unless `LEDGER_CONTRACT_VERSION` or a rule-version field changes. Not verified: whether any durable trusted ledger exists outside tests.

| Part | Change | Expected effect | False-pass risk | Stales |
|---|---|---|---|---|
| (a) prompt v12 | State the rules: (1) every word of a segment lies inside some excerpt of at most N words; `non_visual` is audit only; (2) relation/event excerpt = the connecting words plus the nearest participant, `depends_on` lists **all** participants including the outside one; (3) a phrase longer than N words is split at word boundaries into consecutive excerpts; (4) attach articles and coordinators to the neighbouring excerpt; (5) a connector that occurs elsewhere in the segment, or inside another word, is extended with neighbouring words; (6) negation, quantity words and quoted text always get their own `negative`, `count`, `identity` item. Two non-registered few-shot examples (section 5) | Lets a compliant model produce a trusted ledger: constructed compliant replies 5/5 trusted under the proposed rules (section 4). Live compliance is unmeasured | None added by text alone; prompt cannot loosen a rule | S-prompt; bump `PLANNER_PROMPT_REVISION` to V12, wire `requirement-planner-wire-v4` unchanged |
| (b1) binding | `explicit_superset`: explicit `depends_on` must contain every entity inside the span; extra outside targets allowed. Also fixes the durable re-check in `validate_complete_graph` | 8 of 10 evaluable gold fixtures stop conflicting (0 conflicts after). Haiku NORMAL style becomes legal | Extra wrong target on a relation that holds a participant is now accepted (ADV10). The same wrong binding is already accepted today when the excerpt holds no entity (ADV4, also trusted on a baseline-trusted reply). A missing contained participant still conflicts | S-ledger |
| (b2) coverage | Trust verdict counts only **atomic** (at most `max_atomic_excerpt_units`) excerpts; long spans give no coverage; `non_visual` still gives none; no vocabulary. Allowlist = {words inside an atomic excerpt}. Optional later: a config-owned `neutral_units` list (default empty, English example `a an the and`, casefolded whole-unit match only) | Closes the catch-all hole (ADV7, ADV8 rejected). Repeated words are each located by span, so a word is covered only by an excerpt that contains that occurrence; relation/event coverage requires the connecting words to be inside an atomic excerpt | Raises rejection of honest long-relation replies (Haiku style) until prompt/repair adapt. A residue variant (long relation counts if at most 3 words stay uncovered) was measured and **rejected**: ADV9 hides "not sitting on" and is trusted | S-ledger; stored verdict (see above) |
| (c) Claude repair | Config `claude.roles.planner_primary.repair_attempts` (0 or 1). With 1, a Claude primary gets one REPAIR call using the existing application feedback (it lists the exact uncovered words), subject to the role call budget and decision 236 labelling | All five recorded Haiku repair rows reach zero resolver issues (whether the probe used the production feedback text was not re-verified here). With (a)+(b), feedback now names connector words, which Haiku can wrap in a relation excerpt. Expected to turn 0/5 into some trusted; unmeasured | One more cloud call per failing request (cost); no new false-pass path because the repaired reply meets the same resolver | S-prompt (retry gate in `requirement_planner.py`), `claude_settings.py` and config examples/validation tests |
| (d) 2B aids | (d1) repair feedback text names the 4-word cap and the splitting rule (prompt text only). (d2) two-pass entities-then-relations for 2B: **not proposed now**, measure after (a)-(c). Rejected: a code-owned splitter (arbitrary fragments, replaces the model's semantics, cannot know negation scope; it is a vocabulary core in effect) | 2B currently emits long excerpts in 9 of 10 rows; (d1) targets exactly that. Effect unmeasured | None (same resolver) | S-prompt for (d1); (d2) would add stale local VLM profiles |

## 4. Q3: offline replay

Variants (prototype `proto.py`): P0 current; P1 superset binding; P2 atomic-only coverage; P3 atomic + lexicon `a an the and`, strict binding; **P4 superset + atomic-only + lexicon**; P5 = P4 + "attribute/count/identity must bind an entity"; P6 superset + residue coverage (rejected variant). Full tables: `.tmp/plancontract/matrix_output.txt`.

Recorded replies (20). "Trusted-missing" = trusted while the oracle (hand-written list of meaningful requirements per prompt, `oracle.py`) lists a missing one.

| Variant | Trusted | Trusted-missing |
|---|---|---|
| P0 current | 1/20 | **1** (2B e2e-027 repair, 16 missing) |
| P1 | 1/20 | 1 |
| P2, P3, P4, P5 | 0/20 | 0 |
| P6 residue | 4/20 (Haiku e2e-006 and e2e-027, normal and repair) | 0 on recorded, but ADV9 below |

Reading: no recorded reply is trusted under P4, which is expected, since all were written for the old contract. Every Haiku repair fails P4 only on connector words (`with`; `resting on containing`; `on with in scene`; `with in`; `performing slam dunk of`). This is the yield that prompt v12 plus repair must recover. It is not a measured gain.

Constructed compliant replies (hand-written, **not model output**; they show reachability): P0 2/5, P1 4/5, P2 2/5, P3 3/5, **P4 5/5**, P5 5/5, P6 5/5. Without any lexicon, P4 trusts 4/5, and 5/5 when "and" is attached to an attribute excerpt (`and a porcelain`), so the lexicon is optional.

Adversarial replies (15; bases are the constructed replies, which P4 trusts, so a rejection is meaningful):

| Id | Attack | P0 | P4 | P4 reason |
|---|---|---|---|---|
| ADV1a | negation item `no animals anywhere` removed | rejected | **rejected** | uncovered words |
| ADV1b | same, claimed `non_visual` | rejected | **rejected** | `non_visual` gives no coverage |
| ADV1c | negation flipped to entity `animals anywhere` | rejected | **rejected** | `no` uncovered |
| ADV2a | count `exactly three` removed | rejected | **rejected** | uncovered |
| ADV2b | same, claimed `non_visual` | rejected | **rejected** | uncovered |
| ADV3 | merged entities (pen, brass, "beside it" lost) | rejected | **rejected** | uncovered |
| ADV4 | relation bound to the wrong entity | rejected* | **trusted** | not detectable |
| ADV5a | identity `'BAKERY'` removed | rejected | **rejected** | uncovered |
| ADV5b | same, claimed `non_visual` | rejected | **rejected** | uncovered |
| ADV6a | invented attribute `red jersey` with `depends_on` | rejected | **rejected** | `binding_unbound` |
| ADV6b | invented `negative` on located word `indoor` | rejected* | **trusted** | kind invention not detectable |
| ADV7 | catch-all: three globals, one atomic (the recorded 2B false pass) | **trusted-missing (16)** | **rejected** | uncovered |
| ADV8 | whole prompt as one global + atomic fragment | **trusted-missing (8)** | **rejected** | uncovered |
| ADV9 | negation absorbed in a long relation (`cat not sitting on a blue mat`) | rejected* | **rejected** (P6 residue: trusted-missing) | `not sitting on` uncovered |
| ADV10 | right pair plus an extra wrong target | rejected* | **trusted** | not detectable |

*P0 rejects these only because its coverage rule also rejects the (compliant) base; on a baseline-trusted base (constructed e2e-006) a wrong participant binding is trusted under P0 and under P4 alike (probe ADV4').
Also: invented attribute without `depends_on` (ADV6c) is trusted but `excerpt_not_found` drops it, so no requirement enters the ledger (code inspection; run: trusted, issue `excerpt_not_found`).

Result: every attack that **drops** a meaningful requirement (negation, count, text, entity, merge, catch-all, absorbed negation) is rejected by P4, including the two P0 false passes. Three attacks that **mis-bind or mis-type** a present requirement (ADV4, ADV6b, ADV10) are accepted by P4. P0 accepts the same classes, so there is no regression, but no contract rule can catch them. They belong to verification of the generated image and to review (section 7).

## 5. Q4 check: examples for prompt v12 (non-registered prompts, verified trusted under P4)

- A: `A tall glass vase with three red tulips on a stone shelf, no water inside.` Items: entity `A tall glass vase`; attribute `tall`, `glass` on it; entity `three red tulips`; count `three`, attribute `red` on it; relation `with` on vase and tulips; entity `a stone shelf`; attribute `stone`; relation `on a stone shelf` on vase and shelf (outside participant listed); negative `no water inside` on the vase.
- B: `A chalkboard menu shows the word "SOUP" beside two potted ferns.` Items: entity `A chalkboard menu`; attribute `chalkboard`; entity `the word`; event `shows` on menu and word; identity `"SOUP"` on the word; entity `two potted ferns`; count `two`, attribute `potted`; relation `beside` on menu and ferns.
- Counter-example in the prompt: for B, one `global` of `shows the word "SOUP" beside two potted ferns` is **not** accepted. Under P0 it is trusted (hole reproduced on a non-registered prompt); under P4 it is rejected.

## 6. Recommendation (one combination): R-A

**(a) prompt v12 + (b1) superset binding + (b2) atomic-only coverage (no lexicon in v1) + (c) one configured repair for a Claude primary + (d1) feedback text.** Reasons: it is the smallest set that removes the measured false pass, removes the measured over-strict rule, and fixes the prompt/verdict inconsistency, while adding no vocabulary. The optional lexicon stays a documented later option because the offline replay shows it is not needed. Rejected: P6 residue (ADV9), code-owned splitter, 2B two-pass (premature).

Modules:
- `requirement_ledger.py`: binding rule in `resolve_planner_payload` and the mirrored check in `validate_complete_graph`; `assess_coverage` takes `max_atomic_excerpt_units` and ignores longer spans. Ledger contract version (or rule version) bump so old trusted ledgers are re-reviewed.
- `requirement_planner.py`: `_PLANNER_SYSTEM_TEXT` v12, revision V12, `_feedback_text`, retry gate generalised to `repair_attempts` of the primary.
- `claude_settings.py`: `roles.planner_primary.repair_attempts`. Docs: `contracts/REQUIREMENT_PLANNER.md`, `prompts/vlm/requirement-planner.md`, notes, `implementation-notes.md`.

Tests (tracked fixtures use new synthetic prompts such as A and B, not the e2e set):
- Unit: each rule; 5 adversarial classes; durable decode of old and new ledgers; Claude primary repair on/off; settings validation with a non-default override and an unknown-value refusal.
- Hypothesis (`ci` derandomized, reviewers use `--hypothesis-profile=explore`):
  1. trusted implies every alphanumeric unit lies in an atomic excerpt (or in the lexicon when set);
  2. adding long spans never changes the verdict;
  3. strict-valid implies superset-valid; a missing contained entity always conflicts;
  4. an empty lexicon equals atomic-only; lexicon match is whole-unit and casefolded (`a` never excuses a unit inside `cat`);
  5. `non_visual` content never changes the verdict;
  6. East Asian unit counting: every unit is accounted or reported, for generated Unicode text.
- Mutants (about 8, focused tests only, copied allowlist tree, at most 2 workers): `<=` to `<` in the atomic test; superset to subset; long spans counted again; `non_visual` counted; substring lexicon match; dropped `casefold`; repair gate always true; the `validate_complete_graph` re-check removed.

Live re-measure (needs the user's approval of call counts; not run):
- L1: 5 e2e prompts. Haiku primary: 5 NORMAL + at most 5 repair = at most 10 cloud calls. 2B: 5 prompts x at most 2 = at most 10 local calls.
- L2: 60 registered prompts. Haiku at most 120 cloud calls; 2B at most 120 local calls. Only after L1 passes.
- Gates: trusted rate per model; **trusted-missing must be 0** against a human-judged requirement list; report separately the rate of mis-bound relations, which no rule can catch.

## 7. Decision 261 and residual risks

- **Contract first, model second.** Of the two measured blockers, one is the contract (strict binding, `non_visual` advice that the verdict ignores, catch-all hole). Whether 2B can then comply is unmeasured. The offline replay cannot show it, so this design does not claim 2B will pass.
- Residual (all fail open today as well): wrong-participant binding, extra targets, wrong kind on a present word; coverage proves presence, not interpretation. A junk `global "not"` would account for a word while the verifier cannot judge it. Mitigation: the verifier must treat an unverifiable item as not passed.
- Stricter coverage lowers yield until prompt and repair adapt. Unknown how far.
- Stored verdicts survive a rule change unless a version bump is made.
- The oracle and the constructed replies are my reading of five prompts; they are not user-judged.
- The dead fraction threshold hides a config knob that does nothing.

## 8. Configuration impact (settings a later implementation would add or change)

| Setting | Values / default | Validation | Profile + tests | Literal class |
|---|---|---|---|---|
| `requirement_planner.binding_rule` | `explicit_superset` or `exact_containment`; profile value `explicit_superset` | enum, unknown value refused | `configs/dev.yaml`, `r3-gen-8gb.example.yaml`, H200 example; override test and refusal test | configurable |
| `claude.roles.planner_primary.repair_attempts` | 0 or 1; profiles choose; default 0 keeps today's behaviour | integer in {0, 1}; only with the role enabled | same files; override and budget-exhaustion tests | configurable |
| `requirement_planner.neutral_units` (optional, PM/user decision) | list, default empty | lowercase whole units, bounded length | example English profile only | configurable |
| Existing `max_atomic_excerpt_units` (4), `min_blocking_uncovered_run_units` (1), `max_uncovered_unit_fraction` (0.34) | unchanged; pair validated so a dead fraction is flagged | existing | existing | configurable |
| Atomic-only coverage accounting | no setting; code invariant (only tightens) | n/a | unit and property tests | safety-bound |
| Prompt text, `PLANNER_PROMPT_REVISION` V12, wire `requirement-planner-wire-v4` | constants | n/a | prompt contract test | protocol-bound |

Decisions needed from PM/user: (1) approve R-A; (2) lexicon in v1, yes or no (recommend no); (3) ledger version bump versus a rule-version field; (4) approval of the L1 and L2 call counts.

## 9. not_run

Live Haiku and 2B re-measure (L1, L2); the 60 registered prompts; pytest, Hypothesis, mutants, Ruff, mypy (no tracked code changed, prototype is untracked scratch); durable-ledger audit; any multi-GPU or CI run. No lint was run on the prototype.

## 10. Handoff labels

- **Current status:** design complete, offline measured, no product code, no git write. Untracked: this file. `tools/agent-workflow/TASK_WFTOOLS3.md` shows a line-ending-only diff that I did not make; left as found.
- **What was already done:** Q1-Q4 answered; prototype matches production on 20 recorded replies; 15 adversarial and 5 constructed replies; recommendation R-A with module, test, mutant, config and live-plan outlines.
- **What the next agent must do:** get decisions in section 8; implement R-A through the task template (Configuration impact and audit rows from section 8); run L1 only after approval; keep tracked fixtures on synthetic prompts; refresh the stale evidence sets listed in section 3 in one pass.
- **What must not be repeated:** do not trust the Haiku diag claim that e2e-001 repair is trusted; do not add a residue or connector lexicon to raise yield (ADV9); do not put e2e prompts in few-shot examples; do not read `.secrets/`.
