"""Reviewed tables for the ignored-setting detector (decision 337(1), R-255).

Each table row is justified and re-verified by ``tests/unit/test_config_key_effect.py`` (a row for
something that no longer exists, or that is no longer needed, fails the test):

* ``PARAMETER_HINTS``: parameter name -> class, for ``object``/``Any`` parameters that call-site
  inference cannot type.
* ``DERIVATIONS``: ``config.py`` or own-class functions that derive a runtime value from keys.
  A key read only inside one counts when runtime code calls the function and uses its output.
  Validators and normalisers never belong here (validation is not an effect).
* ``CONSUMER_MAPPINGS``: a key consumed through a chain the tracker cannot follow (deeper than
  one hop, or an untypable receiver); names the consuming function, which the test re-checks.
* ``EXTRA_ROOTS`` and ``SKIPPED_ROOTS``: loader roots beyond ``RuntimeSettings``, and every
  validated class that is deliberately not scanned, each with its reason. A validated class in
  neither fails the discovery test (F3).
* ``REVIEWED_UNREACHABLE``: modules that no entry point imports. Only modules reachable from an
  entry point count as runtime; a tool-named module (smoke, probe, qualification, parity,
  comparison) never does, and a module whose name contains ``evidence`` classes every read as
  evidence (F1).
* ``RESOLVED_ENTRIES``: keys that ``resolve_runtime_settings`` stores in a component field that
  runtime reads; each names the field. There is no blanket derivation for that function (F2).
* ``EXEMPTIONS``: keys that are validated yet intentionally have no runtime read, or are known
  defects awaiting a fix (the ratchet baseline).
* ``PINS``: keys that are effective but pinned by a single-value ``Literal`` (decision 315 forbids
  pinning a user or deployment choice); an ignored pin is covered by its ``EXEMPTIONS`` row.
* ``DEFERRALS``: effective keys whose required behaviour is partly deferred to a named step; the
  row names the site that still holds the deferred behaviour.

Exemption categories (``Exemption.category``):

``evidence-identity`` (artifact-bound identity), ``documented-unused-with-decision`` (evidence:
the decision number in ``tasks/DECISIONS_INDEX.md``), ``consumed-by-tool:<path>`` (a script, or a
tool module in ``src`` that production never reaches, reads it), ``schema-pinned`` (a
single-value ``Literal`` kept as a schema-bound presence or protocol marker; evidence
``decisions|file|target``: decision numbers found in the index, and the function that uses the
marker), ``validation-gate`` (the config validator refuses a configuration that would otherwise
load, a safety effect; evidence ``file|validator|test``: the validator that reads the key and the
test that proves the refusal) and ``known-defect:<task-id>`` (the key is ignored today, or a
pinned choice; the findings note lists it with file:line; the entry is removed when the fix
lands). A single-value ``Literal`` that is not ``schema-pinned`` or artifact-bound is a
``known-defect`` (decision 315).
"""

from __future__ import annotations

from dataclasses import dataclass

SCHEMA_PINNED = "schema-pinned"
VALIDATION_GATE = "validation-gate"
EVIDENCE_IDENTITY = "evidence-identity"
TEST_ONLY_CATEGORIES = (
    SCHEMA_PINNED,
    VALIDATION_GATE,
    EVIDENCE_IDENTITY,
    "documented-unused-with-decision",
)
TOOL_PREFIX = "consumed-by-tool:"
DEFECT_PREFIX = "known-defect:"
DEFAULT_DEFECT_TASK = "R3-CONFIG-EFFECT-FOLLOWUP"
DEFAULT_DEFECT = DEFECT_PREFIX + DEFAULT_DEFECT_TASK

# Project convention (87 signatures): ``resolved: object`` parameters of config-derived helpers,
# narrowed inside by ``isinstance(resolved, ResolvedRuntimeSettings)`` or attribute access under
# ``# type: ignore[attr-defined]``. Every such parameter receives the resolved settings.
PARAMETER_HINTS: dict[str, tuple[str, str]] = {
    "resolved": (
        "image_correction.config.ResolvedRuntimeSettings",
        "project convention: helpers take the resolved runtime settings as ``object`` to avoid "
        "an import cycle with config.py",
    ),
}


# Loader roots beyond ``RuntimeSettings``: (label, module, class). Every root that a profile loader
# validates and that holds operational settings is scanned with the same rules.
EXTRA_ROOTS: tuple[tuple[str, str, str], ...] = (
    ("generation_http", "image_correction.generation_http_client", "GenerationHttpClientSettings"),
    ("host_service_set", "image_correction.resource_admission", "HostResourceProfile"),
    ("gpu_preflight", "image_correction.gpu_preflight_profile", "PreflightProfile"),
    ("label_round", "image_correction.preservation_label_kit", "LabelRoundConfig"),
    ("launcher", "image_correction.b3_cluster_smoke", "LauncherSettings"),
    ("sam_count_sweep", "image_correction.sam_count_sweep_profile", "SweepProfile"),
    ("wp8_evaluation", "image_correction.wp8_contracts", "WP8Settings"),
    ("reranker", "image_correction.reranker", "RerankerProfile"),
    ("diacritics_restorer", "image_correction.diacritics_restoration", "RestorerSettings"),
    ("sam3_parity", "image_correction.sam3_parity", "ParityFixturePlan"),
    (
        "gemini_reference_options",
        "image_correction.gemini_reference_smoke",
        "GeminiReferenceOptions",
    ),
)

# Roots that were evaluated and are not scanned (F3). ``discover_validated_classes`` finds every
# project class that ``src`` validates from data (``<Class>.model_validate*`` receivers and the
# return class of ``load_*``, ``parse_*``, ``read_*`` functions); a pydantic class outside the
# scanned trees needs a row here, by ``module.Class``; a whole-module row is allowed only for a
# non-runtime module (tool or unreachable, R2-1), so a new runtime record is reviewed by name.
# Loaders that return ``ResolvedRuntimeSettings`` share the ``RuntimeSettings`` tree.
_RECORD_TOOL_MODULES = (
    "b3_cluster_smoke",
    "editor_concurrency_smoke",
    "editor_smoke",
    "flux2_service_concurrency_smoke",
    "flux2_smoke",
    "gemini_reference_smoke",
    "gemini_smoke",
    "preservation_label_kit",
    "qwen21_qualification",
    "vlm_diagnostic",
    "wp8_evaluation",
    "wp8_grounding",
    "wp8_report",
)
_RECORD_CLASSES = (
    "audit_receipt.AuditExecutionReceiptV2",
    "audit_service.QwenAuditExecutionReceipt",
    "automatic_placement.AutomaticPlacementRecord",
    "contracts.CorrectionRequest",
    "contracts.CorrectionRequestV06",
    "contracts.PromptEvidenceIdentity",
    "correction_api.ReviewedCorrectionExecutionEnvelope",
    "correction_gate.CorrectionReviewBundle",
    "correction_gate.PreEditorOutcome",
    "correction_jobs_api.CorrectionClarificationDocument",
    "correction_jobs_api.CorrectionDeliverableDocument",
    "correction_jobs_api.CorrectionJobReceipt",
    "correction_jobs_api.CorrectionJobSubmissionEnvelope",
    "correction_jobs_api.CorrectionPartialResult",
    "correction_review_operator.OperatorReviewDecisionFile",
    "correction_review_operator.PlacementAcceptancePacket",
    "correction_review_operator.RelationEnvelopeProposalRequestFile",
    "correction_review_operator.ReviewedForkPacketFile",
    "correction_review_operator.SupportPreviewRequestFile",
    "count_removal._SelectionWire",
    "count_source_counter._CountWire",
    "deterministic_composite.CompositeProvenance",
    "editor_contracts.ConcurrencyEvidence",
    "editor_contracts.EditRequest",
    "editor_contracts.EditorCapabilities",
    "editor_contracts.EditorResult",
    "editor_contracts.ImagePayload",
    "editor_contracts.TorchExecutionPrecision",
    "embedding_families.EmbeddingRunIdentity",
    "evaluation_replay.ReviewedPlanProvenance",
    "flux2_private_http.FluxHttpReport",
    "flux2_private_http.HttpInput",
    "flux2_private_http.HttpRawCandidate",
    "flux2_private_http.HttpReferenceCapRefusal",
    "flux2_private_http.HttpReferenceCase",
    "flux2_private_http.HttpSentReference",
    "generation_references.GenerationReferenceBundle",
    "generation_references.GenerationReferenceBundleBody",
    "generation_references.GenerationReferenceVerificationRecord",
    "image_generation.GenerationRequest",
    "knowledge_api.IndexStatus",
    "knowledge_auto_bundles.AutoReferenceBundle",
    "knowledge_auto_bundles.AutoReferenceBundleV5",
    "knowledge_auto_bundles.AutoBundleEntry",
    "knowledge_auto_bundles.AutoThresholdSet",
    "knowledge_contracts.ConflictPayload",
    "knowledge_contracts.KnowledgeRecord",
    "knowledge_contracts.TransferPolicyPayload",
    "openai_embeddings.EmbeddingRoleObservation",
    "openai_images_editor.OpenAIImagesEditCapabilityEvidence",
    "references.ReferenceAssertion",
    "references.ReferenceAsset",
    "references.ReferenceBinding",
    "references.ReferenceBindingCandidate",
    "references.ReferenceConcept",
    "requirement_ledger.PlannerNonVisualItem",
    "requirement_ledger.PlannerRequirementItem",
    "requirement_ledger.RequirementLedger",
    "requirement_ledger.RequirementPlannerPayload",
    "requirement_reconciliation.ObservationReconciliation",
    "requirement_reconciliation.QwenObservationReport",
    "result_gate.FinalResultDecision",
    "reviewed_placement.PendingPlacementEvidence",
    "reviewed_placement.PlacementFinalCountAttestation",
    "reviewed_placement.PlacementSourceAttestation",
    "sam3_contracts.SamRequest",
    "sam3_contracts.SamResponse",
    "sam_count_route._ConceptWire",
    "service_signals.CapacitySnapshot",
    "technical_verifier.PixelChangeMetrics",
    "technical_verifier.TechnicalVerificationReport",
    "verification_contracts.StructuralComparison",
    "verification_contracts.VerificationProvenance",
    "verification_contracts.VerificationValidationContext",
    "visual_composition.ReviewedVisualContext",
    "visual_verifier.VerificationRequirementInput",
    "wp8_contracts.ArtifactRef",
    "wp8_contracts.RowRecord",
    "wp8_contracts.ScoreRecord",
)

_INJECTED = (
    "injected projection that runtime code builds from scanned RuntimeSettings keys; not loaded "
    "from a profile file"
)
_RECORD = (
    "wire, receipt, report, evidence or case record that runtime or a tool builds or parses: "
    "data in a payload, not an operator profile; its operational values arrive through scanned "
    "settings keys"
)
SKIPPED_ROOTS: tuple[tuple[str, str], ...] = (
    (
        "auto_reference_judge_receipt.JudgeExecutionReceipt",
        "Durable planning evidence assembled from the configured judge and its provider ledger. "
        "Its digests and outcomes are derived from the run.",
    ),
    (
        "keep_unchanged.KeepUnchangedEvidence",
        "Durable candidate evidence. The nested settings are already scanned through each route.",
    ),
    (
        "observation_audit._AnchorObservationWire",
        "Strict SOURCE audit reply. The role enum and 0 to 1000 grid are protocol values. "
        "No field is loaded from a profile.",
    ),
    (
        "openai_vlm_settings.StageIdentity",
        "Internal role and mode pair checked against the codec registry at composition and "
        "dispatch. Profile choices are scanned under VlmRoleBackendsSettings and "
        "OpenAIVlmSettings.",
    ),
    (
        "openai_vlm_settings.GrantTable",
        "Pinned job manifest scope and approved variant digests. Operational settings are "
        "scanned under OpenAIVlmSettings. The grant table is admission evidence.",
    ),
    (
        "openai_image_settings.ImageGrantTable",
        "Pinned job manifest scope: destination, approved profile digests and per-job image "
        "consent. Operational settings are scanned under OpenAIImageSettings.",
    ),
    (
        "curator_retrieval._Manifest",
        "Pinned operator-published authorization evidence. Its loading and receipt limits "
        "are scanned under config.KnowledgeCuratorContextSettings.",
    ),
    (
        "planner_attribution.EditProviderFailure",
        "Closed provider failure wire evidence projected after job and artifact verification.",
    ),
    (
        "planning_dispatch.UnplannedDispatchRecord",
        "Stored job evidence of one plan-less dispatch (decision 1050), re-verified against the "
        "stored request; its only operational value is the scanned planning_dispatch key.",
    ),
    (
        "requirement_ledger.PlannerAttemptEvidence",
        "Durable planner attempt evidence parsed after the job artifact digest is verified.",
    ),
    (
        "requirement_ledger.PlannerAttemptDetail",
        "The item detail of that same attempt evidence, re-checked in memory before its offsets "
        "are read; it holds no setting.",
    ),
    (
        "candidate_text.ReviewedTextScope",
        "versioned final-report evidence under the correction store's parse and digest bounds; "
        "test_v1g8f_ownership.py verifies selected-report identity and rejects tampering",
    ),
    ("openai_embeddings.MistralRoleProbeEvidence", "Hash-bound capability result, not a profile."),
    ("codex_edit_verification.CodexEditReceipt", "Codex renderer evidence, bound by intake."),
    ("codex_edit_verification.CodexIntakeIndex", "PM-pinned Codex evidence index."),
    ("codex_edit_verification.FrozenEditPlan", "FLUX semantic evidence for the paired judge."),
    ("named_edit_manifest.NamedEditManifest", "Pinned job and slot registration evidence."),
    (
        "knowledge_curator_prescreen.ScreenReply",
        "VLM response wire schema for candidate screening; strict reply and outcome validation "
        "is exercised in test_knowledge_curator_manifest.py. "
        "CuratorImportProfile is the scanned deployment configuration.",
    ),
    (
        "knowledge_store_description_wire.DescriptionReply",
        "VLM response wire schema validated against the scheduled concept and picture roster "
        "in test_knowledge_store_description.py. CuratorImportProfile owns stage configuration.",
    ),
    (
        "merged_vlm_contract.IntentReading",
        "model reply evidence, not deployment configuration; required complete typed identity "
        "and variant fields with exact NFC source binding, exercised by "
        "test_audit_a1_model_consumers.py "
        "and missing/incomplete-root failures in test_merged_vlm_contract.py",
    ),
    (
        "model_text_contract.ReadingReceipt",
        "durable wire evidence, not deployment configuration; validated against current "
        "reader policy, writer, request, field texts and image roster before promotion; "
        "test_model_text_enhancement.py exercises exact replay and corrupt bindings",
    ),
    (
        "model_text_contract.ReadingReply",
        "versioned model response, not deployment configuration: the configured envelope cap, "
        "stored JSON depth/duplicate/non-finite guards and complete field/index/binding checks "
        "bound parse_reply; tested by test_model_text_reader.py and test_model_text_plan.py",
    ),
    (
        "image_references.EnhancerImageReference",
        "model-authored image-index evidence parsed from an enhancer response and bound to "
        "its exact quote and prompt span; a wire record, not deployment configuration",
    ),
    (
        "correction_http_client.CorrectionHttpClientSettings",
        "the R-267 test UI's edit client configuration (decision 542), read only by "
        "scripts/r3_e2e/test_ui_serve.py, not a runtime or served profile; every key is required "
        "and has an override and a refusal test in tests/unit/test_correction_http_client.py",
    ),
    (
        "test_ui.settings.UiSettings",
        "the R-267 test UI's own profile (decision 542), read only by "
        "scripts/r3_e2e/test_ui_serve.py, not a runtime or served profile; every key is required "
        "and has an override and a refusal test in tests/unit/test_test_ui_core.py",
    ),
    (
        "fold_order_check._Reply",
        "the wire reply of the fold order check (T-FOLD-RISKS) parsed from a model response, not "
        "profile settings; its limits are the protocol-bound MAX_ORDER_* constants",
    ),
    (
        "reference_bundles.FrozenReferenceBundle",
        "a stored caller bundle read back by the licence provenance check (evidence data frozen "
        "at submission), not profile settings; its limits arrive through the scanned "
        "ReferenceBundleSettings",
    ),
    (
        "judging_report.JudgingProfile",
        "the R-261 report script's own profile (thresholds and latency limits of one offline "
        "report), not a runtime or served profile; every key is required",
    ),
    (
        "judging_report._CasesDocument",
        "the report script's cases file (evidence data naming flow, labels and images), not "
        "profile settings",
    ),
    (
        "concept_selection_schema.ConceptSelectionRecord",
        "the route-A job record (evidence data) written to job.json and parsed by the preflight; "
        "its operational values arrive through the scanned GenerationConceptSelectionSettings",
    ),
    (
        "concept_selection_schema.StageFailureRecord",
        "the route-A failure block (evidence data) written to job.json; not profile settings",
    ),
    (
        "concept_pool_contracts.ConceptPoolResponse",
        "concept-pool-v1 wire response validated from the knowledge service's reply, not profile "
        "settings",
    ),
    (
        "knowledge_curator_import.CuratorImportProfile",
        "its keys populate the knowledge records the importer builds inside payload-named "
        "functions, which the tracker classes as evidence; a name-only judgement would be "
        "wrong either way, so it needs a reviewed mapping first (follow-up)",
    ),
    (
        "knowledge_concept_labels.ConceptLabelApproval",
        "the user's recorded approval (decision ids and verbatim quotes) bound by sha256 to a "
        "label table; evidence data read by set-concept-labels, not operator profile settings",
    ),
    (
        "licence_provenance.LicenceEntry",
        "an R-238 licence entry (evidence data copied from a frozen rights policy) validated "
        "from stored records and receipts; not profile settings",
    ),
    (
        "structural_verification.GlobalStructurePixelInput",
        "the pairing of one measured pixel report (evidence) with the deployment's scanned "
        "correction.global_structure parameters, built per gate call; not loaded from a profile",
    ),
    ("reference_bundles.ReferenceBundleSettings", _INJECTED),
    ("knowledge_import.KnowledgeImportLimits", _INJECTED),
    ("openai_embeddings.OpenAIEmbeddingConfig", _INJECTED),
    (
        "config.SqliteRuntimeIdentity",
        "evidence identity of the SQLite runtime, recorded and compared; not an operator choice",
    ),
    (
        "preservation_calibration.PreservationCalibrationManifest",
        "calibration data manifest read by the preservation gate, not profile settings",
    ),
    (
        "generation_count_reader.PictureSet",
        "registered generation pictures and scope labels, pinned by set_sha256",
    ),
    (
        "generation_count_reader.GenerationReport",
        "observations and provenance under a validated report digest, not deployment inputs",
    ),
    (
        "openai_generation_count.OpenAIGenerationReport",
        "scoped generation observations and OpenAI receipts bound by validated report settings",
    ),
    (
        "count_qualification.CountVerifierSet",
        "registered count-verifier case set (data); a scanned key binds its digest",
    ),
    (
        "evaluation_cases.EvaluationSuite",
        "evaluation case manifest (data fixture), not profile settings",
    ),
    (
        "vlm_diagnostic.DiagnosticCaseFile",
        "diagnostic case file (data fixture) read by the diagnostic tool",
    ),
    (
        "wp8_contracts.WP8Rubric",
        "WP8 scoring rubric (data); its path and digest are keys of the scanned WP8Settings",
    ),
    ("method_comparison.ComparisonSpec", "comparison tool input (data), not profile settings"),
    (
        "claude_capabilities.ClaudeCapabilitySnapshot",
        "capability snapshot of the Claude route (evidence data) that the route compares; not "
        "profile settings",
    ),
    (
        "reference_generation.ReferenceGenerationRequest",
        "per-request wire record of reference generation, not profile settings",
    ),
    (
        "method_comparison._LabelsDocument",
        "comparison tool label file (data), not profile settings",
    ),
    (
        "count_qualification.CountQualificationReport",
        "count-qualification report (evidence data) that a scanned key binds by path and digest",
    ),
    (
        "auto_reference_evidence.AutoReferenceEvidence",
        "planning-time evidence (data) stored in the review bundle and validated when read back; "
        "its destination and judge receipt record what the application did, and the judge choice "
        "arrives through the scanned ReferencesSettings.judge_provider_id",
    ),
    (
        "dino_settings.DinoSettings",
        "service-admission subclass of the scanned config.DinoSettings; it adds a validator and "
        "no key of its own",
    ),
    (
        "ocr_settings.OcrSettings",
        "service-admission subclass of the scanned config.OcrSettings; it adds validators and "
        "derived views and no key of its own",
    ),
    (
        "ocr_contracts.OcrRequest",
        "per-request wire record of the ocr-v1 service (images and model label), not profile "
        "settings",
    ),
    (
        "ocr_contracts.OcrResponse",
        "per-request wire record of the ocr-v1 service answer, not profile settings",
    ),
    *((module, _RECORD) for module in _RECORD_TOOL_MODULES),
    *((name, _RECORD) for name in _RECORD_CLASSES),
    (
        "concept_model_pool.ConceptModelPoolSettings",
        "concept model pool profile, a separate file named by the scanned key "
        "knowledge.concept_retrieval.model_pool_profile; every key is read by ConceptModelPool "
        "and tests/unit/test_concept_model_pool.py covers its override and refusal rows",
    ),
    (
        "reference_retrieval.HybridRetrievalSettings",
        "the concept catalogue re-validates the knowledge profile's scanned retrieval settings "
        "with its own snapshot path; the keys stay those of the scanned model",
    ),
    (
        "concept_retrieval_contracts.ConceptRetrievalRequest",
        "per-request wire record of the concept-retrieval-v3 route, not profile settings",
    ),
    (
        "concept_retrieval_contracts.ConceptRetrievalResponse",
        "per-request wire record of the concept-retrieval-v3 answer, not profile settings",
    ),
    (
        "concept_retrieval_contracts.ConceptEvidenceWire",
        "wire record of one retrieved concept inside the concept-retrieval-v3 answer",
    ),
    (
        "concept_retrieval_contracts.ConceptRetrievalIdentity",
        "wire record of the snapshot and model identity inside the concept-retrieval-v3 answer",
    ),
    (
        "evaluation case manifests (tests/evaluation, runs/)",
        "data fixtures consumed by evaluation tools, not profile settings",
    ),
)


# Modules that never count as runtime although their name carries no tool marker. The scan already
# treats a name with smoke, probe, qualification, parity or comparison as a tool and every module
# that production cannot reach through imports as non-runtime (``config_effect_modules``); this
# reviewed list covers a driver that is reachable and still not a service. Module -> reason.
EXTRA_TOOL_MODULES: tuple[tuple[str, str], ...] = ()

# Modules that no production entry point reaches and whose name carries no tool marker (F1). Their
# reads never count as effects. The test requires this list to equal the computed set: a new module
# that nothing imports fails until it is reviewed here, and a module that becomes reachable fails
# until its row is removed. Module (relative to the package) -> who drives it.
_SWEEP = (
    "driven by scripts/sam_count_dump.py and scripts/sam_count_sweep.py (offline SAM count sweep)"
)
_PREFLIGHT = (
    "CPU live-run preflight driven by scripts/gpu_preflight.py and the live-run scripts that call "
    "enforce_preflight; no served path imports it"
)
_WP8 = "WP8 evaluation driver (offline suite scoring and live runs); no served path imports it"
_RETRIEVAL = "R3-CONCEPT-RETRIEVAL evaluation, driven by scripts/retrieval_eval; no served path"
_TEST_UI = (
    "R-267 test UI (decision 542), driven by scripts/r3_e2e/test_ui_serve.py; an evaluation tool "
    "for services that already run, so no served path imports it"
)
REVIEWED_UNREACHABLE: tuple[tuple[str, str], ...] = (
    (
        "_unplanned_verification",
        "Path B verification evidence builder. Its first slice has only synthetic-test callers; "
        "the production hook is a separate slice.",
    ),
    ("api", "Sprint 1 unconfigured discovery app; no serve command or entry point imports it"),
    ("correction_http_client", _TEST_UI + " (its edit client)"),
    ("test_ui", _TEST_UI),
    ("test_ui.app", _TEST_UI),
    ("test_ui.display", _TEST_UI + " (ordered stage images for display and judging)"),
    ("test_ui.documents", _TEST_UI + " (lossless ASCII JSON for service text)"),
    ("test_ui.ids", _TEST_UI),
    ("test_ui.labels", _TEST_UI),
    ("test_ui.outcome", _TEST_UI + " (server-side outcome and summary from the stage result)"),
    ("test_ui.paid_gate", _TEST_UI),
    ("test_ui.paid_surfaces", _TEST_UI + " (paid providers derived from a loaded profile)"),
    ("test_ui.prompt_texts", _TEST_UI),
    ("test_ui.runs", _TEST_UI),
    ("test_ui.settings", _TEST_UI),
    ("test_ui.views", _TEST_UI + " (generation details projected from a stored job record)"),
    ("concept_cards", _RETRIEVAL),
    (
        "planner_failure_replay",
        "T-SCHEMA-DIAG offline replay of a saved failing planner reply (decision 551), driven by "
        "scripts/replay_planner_schema_failure.py; no served path imports it",
    ),
    ("edit_e2e_service", "R3 end-to-end driver service, imported only by scripts/r3_e2e"),
    ("e2e_job_evidence", "R3 file binding shared by the offline tools and evaluation driver"),
    (
        "ocr_worker_core",
        "frame loop of the OCR reader child process; the worker scripts load it by path inside "
        "the reader venv (no package import), so no served module imports it",
    ),
    ("gpu_preflight", _PREFLIGHT),
    (
        "entailment_check",
        "R3-CONCEPT-RETRIEVAL entailment abstention (d) helpers and floor-fit settings, imported "
        "only by scripts/retrieval_eval (rerank_pool, entailment_fit); no served path",
    ),
    (
        "followup_edit_plan",
        "follow-up edit half of the generate+edit flow (decision 460), imported only by "
        "scripts/r3_e2e (run_followup_edits, round_agreement, write_source_approval); no served "
        "path",
    ),
    ("judging_evidence", "Offline R-261 judging and test UI artifact hashing; no served path"),
    (
        "judging_report",
        "R-261 judging report data side, imported only by scripts/r3_e2e/judging_report.py",
    ),
    (
        "judging_report_html",
        "R-261 judging report page renderer, imported only by scripts/r3_e2e/judging_report.py",
    ),
    ("preservation_label_kit", "driven by scripts/preservation_label_round.py (labelling kit)"),
    (
        "round_agreement",
        "judge-versus-user agreement wiring of the Vast round (decisions 483, 484), imported only "
        "by scripts/r3_e2e/round_agreement.py; no served path",
    ),
    ("sam_count_dump", _SWEEP),
    ("sam_count_dump_records", _SWEEP),
    ("sam_count_sweep", _SWEEP),
    ("sam_count_sweep_profile", _SWEEP),
    ("sam_mask_rle", _SWEEP),
    ("sam_phrase_variants", _SWEEP),
    (
        "store_interfaces",
        "R3-SERVICE-RESOURCES S4 structural Protocols, checked by mypy only; a shared store "
        "implementation imports them (remove the row then)",
    ),
    ("sprint4_evaluation", "evaluation scoring helper imported only by the WP8 live driver"),
    ("verifier_switch", "verifier comparison helper imported only by method_comparison"),
    (
        "vlm_arm",
        "decision 412 evidence label of a run, imported only by scripts/r3_e2e (driver, unblinder)",
    ),
    ("vlm_diagnostic", "driven by scripts/wp9_gemini_diagnostic.py; constructed only in tests"),
    ("wp8_evaluation", _WP8),
    ("wp8_grounding", _WP8),
    ("wp8_live", _WP8),
    ("wp8_live_io", _WP8),
    ("wp8_live_process", _WP8),
    ("wp8_live_runtime", _WP8),
    ("wp8_report", _WP8),
    ("wp8_residency", _WP8),
)


@dataclass(frozen=True)
class Derivation:
    function: str  # module.qualname, for example image_correction.config.resolve_runtime_settings
    reason: str


DERIVATIONS: tuple[Derivation, ...] = (
    Derivation(
        "image_correction.openai_image_settings.OpenAIImageSettings.model",
        "the admitted row whose operations and reply identities OpenAIImageBackend applies",
    ),
    Derivation(
        "image_correction.openai_image_settings.OpenAIImageSettings.dimensions",
        "the canvas OpenAIImageBackend asks for and checks the decoded candidate against",
    ),
    Derivation(
        "image_correction.openai_image_settings.ModelLimits.check",
        "refuses a source canvas before the debit, through OpenAIImageSettings.check_output",
    ),
    Derivation(
        "image_correction.claude_settings.ClaudeNamedPrimaryRoles.admits_unregistered",
        "decision 1087: read through ClaudeSettings.unregistered_share_id by admit_primary_job "
        "(the four admission sites) and by ClaudeStageClient.complete before a reservation",
    ),
    Derivation(
        "image_correction.claude_settings.ClaudeNamedEscalationRoleLimits.ceiling",
        "selects the weighted ceiling used by the shared Claude ledger to admit an escalation",
    ),
    Derivation(
        "image_correction.claude_settings.ClaudeLedgerSettings.sqlite_policy",
        "builds the SQLite policy the Claude call ledger opens its database with",
    ),
    Derivation(
        "image_correction.gemini_vlm_settings.GeminiVlmLedgerSettings.sqlite_policy",
        "builds the SQLite policy the Gemini VLM call ledger opens its database with",
    ),
    Derivation(
        "image_correction.gemini_vlm_settings.GeminiVlmSettings.stage_limit",
        "per-stage call cap the Gemini VLM call ledger admits a reservation against",
    ),
    Derivation(
        "image_correction.config.AutomaticAddSettings.editor_placed_for",
        "per-route editor-placed answer; reached through CorrectionSettings.editor_placed_mode",
    ),
    Derivation(
        "image_correction.config.CorrectionSettings.editor_placed_mode",
        "decides whether an automatic ADD is placed by the editor (editor_placed_exterior, "
        "candidate_coordinator)",
    ),
    Derivation(
        "image_correction.config.CorrectionCandidatePolicySettings.route_chain",
        "ordered route chain every candidate coordinator and production entry iterates",
    ),
    Derivation(
        "image_correction.config.SqliteSettings.sqlite_policy",
        "builds the SQLite policy every ledger and store opens its database with",
    ),
    Derivation(
        "image_correction.config.CorrectionEditBatchingSettings.max_edits_for",
        "per-route edit cap used by reference_pass_execution when batching edits",
    ),
    Derivation(
        "image_correction.config.VisionSettings.request_parameters",
        "builds the sampling and thinking fields of every VLM request (qwen_client)",
    ),
    Derivation(
        "image_correction.config.loopback_test_security_identity",
        "identity the loopback smoke runs bind to",
    ),
    Derivation(
        "image_correction.config.CountVerificationSettings.counters",
        "counter kinds the count route reads; correction_production builds the readers from them",
    ),
    Derivation(
        "image_correction.config.RuntimeSettings.require_model_setup",
        "the artifact-acquisition policy the cli download commands pass to the acquisition code",
    ),
    Derivation(
        "image_correction.config.GenerationPipelineSettings.resolve_count",
        "bounds the requested count on the named Claude profile before generation plans calls",
    ),
    Derivation(
        "image_correction.generation_registry.GenerationPipelineSettings.select_generator",
        (
            "selects the generator route (generation_pipeline, gemini_generator, "
            "image_generation_client)"
        ),
    ),
    Derivation(
        "image_correction.image_generation.FluxGenerationSettings.geometry_divisor",
        "pixel-grid multiple every generated size is validated against "
        "(image_generation, flux2_image_backend)",
    ),
    Derivation(
        "image_correction.image_generation.FluxGenerationSettings.seed_minimum",
        (
            "lowest seed a generation request may carry (image_generation, "
            "generation_pipeline_runtime)"
        ),
    ),
    Derivation(
        "image_correction.image_generation.GenerationEncodingSettings.parameters",
        "encoder parameters of generated images (flux2_image_backend, reference_generation)",
    ),
    Derivation(
        "image_correction.config.gpu_sharing_view",
        "the lease placement (dedicated, host_lease or the budgeted gpu-lease/3 ledger) every "
        "resources-based service reads through its derived gpu_sharing view",
    ),
    Derivation(
        "image_correction.config.DinoSettings.gpu_sharing",
        "lease placement of the DINO service (dino_backend, dino_artifacts)",
    ),
    Derivation(
        "image_correction.config.KnowledgeEmbeddingSettings.gpu_sharing",
        "lease placement of the managed embedding service (gpu_lease, embedding_server)",
    ),
    Derivation(
        "image_correction.config.OcrSettings.gpu_sharing",
        "lease placement of the OCR service (ocr_server builds its lease manager from it; B2)",
    ),
    Derivation(
        "image_correction.config.SegmentationSettings.gpu_sharing",
        "lease placement of the SAM 3 service (sam3_service builds its lease manager from it; B3)",
    ),
    Derivation(
        "image_correction.config.VisionSettings.gpu_sharing",
        "lease placement of the managed VLM replicas (qwen_service supervisors; B3)",
    ),
    Derivation(
        "image_correction.config.LocalEditorSettings.gpu_sharing",
        "lease placement of a managed editor listener (editor_service lease manager; B3)",
    ),
    Derivation(
        "image_correction.reranker.RerankerServiceSettings.gpu_sharing",
        "lease placement of the reranker pool member (host_service_set reads it for the pool's "
        "host admission; B4)",
    ),
    Derivation(
        "image_correction.diacritics_restoration.RestorerSettings.gpu_sharing",
        "lease placement of the restorer pool member (host_service_set reads it for the pool's "
        "host admission; B4)",
    ),
)

# Reviewed consumer rows: (key identifier, consumer file relative to src, function qualname,
# reason, token). ``token`` is the name the function reads when it differs from the field name
# (empty: the field name). The test re-checks that the function exists and reads the name (an
# attribute, a literal, or, for a dynamic getattr, a name table in the consumer module or in the
# module that defines the settings class).
ConsumerRow = tuple[str, str, str, str, str]


def _mapping(
    file: str, function: str, reason: str, keys: tuple[str, ...], token: str = ""
) -> tuple[ConsumerRow, ...]:
    return tuple((key, file, function, reason, token) for key in keys)


CONSUMER_MAPPINGS: tuple[ConsumerRow, ...] = (
    *_mapping(
        "concept_provider_clients.py",
        "cloud_concept_client_factory",
        "The factory reads the nested SAM role block, sets the shared call counter and passes "
        "its cap and timeout to the OpenAI translator for each provider dispatch.",
        (
            "config.SamCountRouteSettings.openai_concept",
            "config.OpenAISamConceptSettings.max_calls_per_job",
            "config.OpenAISamConceptSettings.timeout_seconds",
        ),
    ),
    *_mapping(
        "generation_registry.py",
        "GenerationPipelineSettings.resolve_count",
        "Generation admission calls the config subclass, which delegates count parsing and "
        "default selection to this base method through super().",
        ("generation_registry.GenerationPipelineSettings.n",),
    ),
    *_mapping(
        "generation_jobs.py",
        "GenerationStoreLimits.__post_init__",
        "Runtime construction transfers the configured bound to store limits; the store "
        "refuses a resume count above that selected bound before accepting work.",
        ("config.GenerationStoreSettings.max_resumes_bound",),
    ),
    *_mapping(
        "local_editor.py",
        "SdxlBackendConfig.__post_init__",
        "The editor registry forwards this setting into the worker backend config. The backend "
        "refuses negative prompts above the selected limit before the pipeline is loaded.",
        ("config.LocalEditorSettings.max_negative_prompt_characters",),
    ),
    *_mapping(
        "sam3_adapter.py",
        "Sam3Adapter._prepare_prompts",
        "Parity plan queries travel in SamRequest; the adapter forwards box prompts and labels "
        "to the processor. The scanner does not connect this nested request handoff.",
        ("sam3_contracts.SamQuery.boxes", "sam3_contracts.SamQuery.box_labels"),
    ),
    *_mapping(
        "external_openai_services.py",
        "openai_images_config_from_settings",
        "The served adapter passes the entire configured qualification record to its bound "
        "report validator; changing any member refuses old evidence before composing the client.",
        (
            "config.RuntimeSettings.qualification",
            "qualification_settings.QualificationCriteria.vram_return_tolerance_mib",
            "qualification_settings.QualificationCriteria.empty_mask_max_mae",
            "qualification_settings.QualificationCriteria.outside_mask_max_mae",
            "qualification_settings.QualificationCriteria.edit_region_min_mae",
            "qualification_settings.QualificationFixturePlan.partial_margin_divisor",
            "qualification_settings.QualificationFixturePlan.max_concurrent_rounds",
            "qualification_settings.QualificationFixturePlan.minimum_fraction_floor",
            "qualification_settings.QualificationFixturePlan.minimum_ab_margin_floor",
            "qualification_settings.QualificationFixturePlan.overflow_reference_side",
            "qualification_settings.QualificationFixturePlan.geometry_probe_multiples",
            "qualification_settings.QualificationFixturePlan.non_multiple_probe_shortfall_pixels",
            "qualification_settings.QualificationFixturePlan.uniform_probe_fill",
            "qualification_settings.QualificationFixturePlan.invalid_geometry_divisor",
            "qualification_settings.QualificationFixturePlan.reference_case_id",
            "qualification_settings.QualificationFixturePlan.subject",
            "qualification_settings.QualificationFixturePlan.role_description",
            "qualification_settings.ReferenceVariant.label",
            "qualification_settings.ReferenceVariant.transpose",
            "qualification_settings.ReferenceVariant.role_description",
            "qualification_settings.ReferenceVariant.subject",
        ),
        token="qualification_from_runtime",
    ),
    *_mapping(
        "vlm_backend.py",
        "attached_pool",
        (
            "the attached pool is built from the validated vision profile: the sequence capacity "
            "is server_parallel_slots x backend.parallelism.data and the queue limit is "
            "backend.max_queue_requests (S5)"
        ),
        (
            "config.VisionSettings.backend",
            "config.VisionBackendSettings.parallelism",
            "config.VisionBackendSettings.max_queue_requests",
            "config.VisionParallelism.data",
        ),
    ),
    *_mapping(
        "config.py",
        "VisionSettings.request_parameters",
        (
            "each override is read by name through pick(<field>) with getattr and replaces the base"
            " VLM request parameter"
        ),
        (
            "config.VisionStageOverrides.max_output_tokens",
            "config.VisionStageOverrides.sampling_frequency_penalty",
            "config.VisionStageOverrides.sampling_min_p",
            "config.VisionStageOverrides.sampling_presence_penalty",
            "config.VisionStageOverrides.sampling_repetition_penalty",
            "config.VisionStageOverrides.sampling_seed",
            "config.VisionStageOverrides.sampling_stop",
            "config.VisionStageOverrides.sampling_temperature",
            "config.VisionStageOverrides.sampling_top_k",
            "config.VisionStageOverrides.sampling_top_p",
            "config.VisionStageOverrides.thinking",
            "config.VisionStageOverrides.thinking_budget_tokens",
        ),
    ),
    *_mapping(
        "claude_settings.py",
        "ClaudeEscalationSettings.allows",
        "the count role switch is read by the escalation gate (allows('count')), which every "
        "count route calls before it spends; decision 1011 left count and merged_vlm_primary only",
        ("claude_settings.ClaudeEscalationSettings.roles",),
    ),
    *_mapping(
        "claude_settings.py",
        "ClaudeEscalationRoles.grants_edit_planning",
        "The role selects the explicit switch checked against the reviewed edit arm grant.",
        (
            "claude_settings.ClaudeEscalationRoles.edit_concept_select",
            "claude_settings.ClaudeEscalationRoles.reference_judge",
        ),
    ),
    *_mapping(
        "claude_settings.py",
        "ClaudeRoleInferenceTable.for_role",
        (
            "decision 540: the row of a call role is read by role name (getattr(self, role)) by "
            "ClaudeStageClient.prepare and by the capability and route-identity checks"
        ),
        tuple(
            "claude_settings.ClaudeRoleInferenceTable." + role
            for role in (
                "planner",
                "audit",
                "verification",
                "prompt_enhancement",
                "count",
                "concept_card",
                "merged_vlm",
                "merged_vlm_primary",
                "verification_primary",
                "concept_select_primary",
                "edit_concept_select",
                "reference_judge",
                "reference_verify_primary",
                "model_memory_confirm",
                "sam_concept",
                "reader",
                # Decision 755: read by ClaudeStageClient.prepare for the primary rewrite request.
                "prompt_enhancement_primary",
                # Decision 1214: read by ClaudeStageClient.prepare for the source-mark request.
                "mark_inventory",
            )
        ),
    ),
    *_mapping(
        "claude_settings.py",
        "ClaudeSettings.effective_response_format_mode",
        (
            "the base mode and the per-role map are resolved only here (one rule); the stage "
            "client, the capability check and the route identities ask this method for a role"
        ),
        (
            "claude_settings.ClaudeSettings.response_format_mode",
            "claude_settings.ClaudeSettings.role_response_format_modes",
        ),
    ),
    *_mapping(
        "claude_settings.py",
        "ClaudeRoleSettings.allows",
        (
            "decision 589: the role switch is read by role name (getattr(self, role)) by "
            "ClaudeStageClient before any reservation and by the audit and reader context "
            "factories; the audit and the reader roles have no other runtime read"
        ),
        ("claude_settings.ClaudeRoleSettings.reader",),
    ),
    *_mapping(
        "claude_call_ledger.py",
        "ClaudeCallLedger.reserve",
        (
            "the per-role lifetime limit is read by role name (getattr(role_limits, role)) when a "
            "call is reserved"
        ),
        (
            "claude_settings.ClaudeRoleLimits.audit",
            "claude_settings.ClaudeRoleLimits.planner",
            "claude_settings.ClaudeRoleLimits.reader",
        ),
    ),
    *_mapping(
        "managed_service_server.py",
        "_verified_evidence",
        (
            "read by name (f'{prefix}_sha256' with prefix 'http_evidence') when the FLUX or Qwen "
            "HTTP report is admitted; the file's SHA-256 must equal it (validate_flux_http_report, "
            "validate_qwen21_http_report)"
        ),
        ("config.EditorServiceSelectionSettings.http_evidence_sha256",),
        token="_sha256",
    ),
    *_mapping(
        "technical_verifier.py",
        "_verify_raw_candidate",
        (
            "settings -> TechnicalVerificationProfile -> TechnicalVerificationRequest (two hops); "
            "the request field decides the preservation gate here"
        ),
        (
            "config.CorrectionTechnicalVerificationSettings.max_outside_support_change_ratio",
            "config.CorrectionTechnicalVerificationSettings.max_protected_change_ratio",
            "config.CorrectionTechnicalVerificationSettings.outside_support_mode",
        ),
    ),
    *_mapping(
        "result_gate.py",
        "_editor_placed_decision",
        (
            "settings -> EditorPlacedVerification.policy -> EditorPlacedGateInput.policy (two "
            "hops); the gate decides on it here"
        ),
        ("config.EditorPlacedSettings.pass_policy",),
        "policy",
    ),
    *_mapping(
        "qwen_client.py",
        "validate_base_url",
        (
            "settings -> QwenClientConfig.allow_remote_endpoint -> validate_base_url parameter; the"
            " client refuses a remote endpoint here"
        ),
        ("config.VisionSettings.allow_remote_endpoint",),
    ),
    *_mapping(
        "image_generation.py",
        "normalize_generation",
        "the profile default is read with getattr(settings, key) for the request defaults",
        ("image_generation.GenerationSettings.num_inference_steps",),
    ),
    *_mapping(
        "vlm_selection.py",
        "VlmSelectionSettings.descriptor",
        "the role is read by name (getattr(self.roles, STAGE_TO_ROLE[stage]))",
        (
            "vlm_selection.VlmRoleSelection.planner",
            "vlm_selection.VlmRoleSelection.prompt_enhancer",
            "vlm_selection.VlmRoleSelection.concept_cards",
        ),
    ),
    *_mapping(
        "config.py",
        "VisionSettings.request_parameters",
        (
            "the stage override slot is read by stage name (getattr(self.stage_overrides, stage)) "
            "and replaces the base VLM request parameters"
        ),
        (
            "config.VisionStageOverrideSet.audit",
            "config.VisionStageOverrideSet.planner",
            "config.VisionStageOverrideSet.verification",
        ),
    ),
    *_mapping(
        "images_edit_endpoint.py",
        "ImagesEditEndpointConfig.from_settings",
        "from_settings(settings: Any) copies both fields into the served Images Edit endpoint",
        (
            "config.ManagedImagesEditSettings.extension_fields",
            "config.ManagedImagesEditSettings.mask_encoding",
        ),
    ),
    *_mapping(
        "vlm_gateway.py",
        "_forward",
        (
            "create_vlm_gateway_app passes its vision service block as settings: Any; every "
            "upstream replica response is capped at this size here"
        ),
        ("config.VisionServiceSettings.max_response_bytes",),
    ),
    *_mapping(
        "dino_server.py",
        "DinoBoundary._stop_owned",
        (
            "boundary_settings copies the api block into SimpleNamespace(**api.model_dump()); the "
            "boundary waits this long for a cancelled request task to finish"
        ),
        ("config.DinoApiSettings.cleanup_timeout_seconds",),
    ),
    *_mapping(
        "ocr_supervisor.py",
        "worker_init_config",
        (
            "settings -> OcrSettings.local() view (LocalReaderFields, one hop) -> the worker init "
            "frame; the supervisor reads dtype and attention here for every slot"
        ),
        ("config.OcrSettings.attention_implementation",),
    ),
    *_mapping(
        "ocr_supervisor.py",
        "worker_init_config",
        (
            "settings -> OcrSettings.local() view (LocalReaderFields, one hop) -> the worker init "
            "frame; the supervisor reads the dtype here for every slot"
        ),
        ("config.OcrSettings.dtype",),
    ),
    *_mapping(
        "ocr_supervisor.py",
        "worker_init_config",
        (
            "OcrSettings.local() hands the reader block over as LocalReaderFields.block and the "
            "supervisor dumps it into the worker init frame"
        ),
        ("config.OcrSettings.surya",),
        "block",
    ),
    *_mapping(
        "ocr_supervisor.py",
        "OcrSupervisor._start_locked",
        (
            "settings -> OcrSettings.local() view (one hop); the supervisor resolves each path "
            "under the project root before any worker starts"
        ),
        (
            "config.OcrSettings.cache_path",
            "config.OcrSettings.temp_path",
            "config.OcrSettings.venv_path",
            "config.OcrSettings.weights_path",
        ),
    ),
    *_mapping(
        "ocr_supervisor.py",
        "OcrSupervisor._spawn",
        (
            "settings -> OcrSettings.local() view (one hop); the child's frame reader is bounded "
            "by it"
        ),
        ("config.OcrSettings.worker_frame_max_bytes",),
    ),
    *_mapping(
        "ocr_worker_surya.py",
        "SuryaAdapter.run",
        (
            "OcrSuryaSettings travels as the worker init frame's settings dict "
            "(model_dump); the child reads each value by key when it calls Surya"
        ),
        (
            "config.OcrSuryaSettings.detector_batch_size",
            "config.OcrSuryaSettings.drop_repeated_text",
            "config.OcrSuryaSettings.foundation_max_tokens",
            "config.OcrSuryaSettings.math_mode",
            "config.OcrSuryaSettings.recognition_batch_size",
        ),
    ),
    *_mapping(
        "ocr_worker_paddle.py",
        "PaddleAdapter._answer",
        (
            "OcrPaddleSettings travels as the worker init frame's settings dict (model_dump); "
            "the child reads each value by key when it calls generate"
        ),
        ("config.OcrPaddleSettings.max_new_tokens", "config.OcrPaddleSettings.use_cache"),
    ),
    *_mapping(
        "ocr_worker_paddle.py",
        "PaddleAdapter._prepare",
        (
            "OcrPaddleSettings travels as the worker init frame's settings dict (model_dump); "
            "the child reads the upscale threshold by key before it preprocesses"
        ),
        ("config.OcrPaddleSettings.spotting_upscale_threshold",),
    ),
)


ResolvedRow = tuple[str, str, str, str, str]

# Per-key outputs of ``config.resolve_runtime_settings`` (F2): (key identifier, output field of
# ``ResolvedRuntimeSettings``, entry token, runtime consumer file relative to src, reason). The
# resolver reads a key and stores the resolved path under ``<output field>[<entry>]``; the key is
# effective only while a runtime module reads that output. The test checks that the resolver reads
# the key (by attribute, or by name through a ``getattr`` table such as ``_MANAGED_PATHS``) and
# names the entry, and that the consumer module is runtime and mentions both the output field and
# the entry token. An empty entry names a plain output field.
_ENTRY_READ = "resolve_runtime_settings stores the resolved path under {}; {} reads it"


def _resolved(
    consumer: str, entry: str, keys: tuple[str, ...], output: str = "component_paths"
) -> tuple[ResolvedRow, ...]:
    reason = _ENTRY_READ.format(f"{output}[{entry}]" if entry else output, consumer)
    return tuple((key, output, entry, consumer, reason) for key in keys)


RESOLVED_ENTRIES: tuple[ResolvedRow, ...] = (
    *_resolved(
        "flux2_private_http.py",
        "http_evidence",
        ("config.EditorServiceSelectionSettings.http_evidence_path",),
    ),
    *_resolved(
        "generation_pipeline_runtime.py",
        "generation_database",
        ("config.GenerationStoreSettings.database_path",),
    ),
    *_resolved(
        "knowledge_runtime.py",
        "knowledge_embedding_cache",
        ("config.KnowledgeEmbeddingSettings.cache_path",),
    ),
    *_resolved(
        "knowledge_runtime.py",
        "knowledge_embedding_capability_evidence",
        ("config.KnowledgeEmbeddingSettings.capability_evidence_path",),
    ),
    *_resolved(
        "knowledge_runtime.py",
        "knowledge_embedding_snapshot",
        ("config.KnowledgeEmbeddingSettings.snapshot_path",),
    ),
    *_resolved(
        "knowledge_runtime.py",
        "knowledge_embedding_temp",
        ("config.KnowledgeEmbeddingSettings.temp_path",),
    ),
    *_resolved(
        "knowledge_runtime.py",
        "knowledge_concept_catalogue",
        ("config.KnowledgeConceptRetrievalSettings.catalogue_directory",),
    ),
    *_resolved(
        "knowledge_runtime.py", "knowledge_index", ("config.KnowledgeIndexSettings.snapshot_path",)
    ),
    *_resolved(
        "knowledge_runtime.py", "knowledge_blob_root", ("config.KnowledgeStoreSettings.blob_root",)
    ),
    *_resolved(
        "knowledge_runtime.py",
        "knowledge_database",
        ("config.KnowledgeStoreSettings.database_path",),
    ),
    *_resolved(
        "qwen_client.py",
        "",
        ("config.LoopbackTestSecuritySettings.credential_project_root",),
        "service_credential_root",
    ),
    *_resolved(
        "external_openai_services.py",
        "openai_images_capability_evidence",
        ("config.OpenAIImagesEditorSettings.capability_evidence_path",),
    ),
    *_resolved(
        "managed_service_server.py",
        "cache_root",
        ("config.RuntimeSettings.paths", "config.PathSettings.cache_root"),
        "managed_paths",
    ),
    *_resolved(
        "managed_service_server.py",
        "temp_root",
        ("config.PathSettings.temp_root",),
        "managed_paths",
    ),
    *_resolved(
        "r1_cli_manifests.py",
        "output_root",
        ("config.PathSettings.output_root",),
        "managed_paths",
    ),
    *_resolved(
        "qwen_client.py",
        "vision_reasoning_evidence",
        ("config.VisionReasoningEvidenceSettings.output_directory",),
    ),
    *_resolved(
        "qwen_service.py",
        "vision_runtime_executable",
        ("config.VisionSettings.runtime_executable_path",),
    ),
)


@dataclass(frozen=True)
class Exemption:
    key: str  # KeyRef.ident, for example config.ExecutionSettings.allow_warm_pool
    category: str
    reason: str
    # ``single-literal`` (wire-schema), ``file|target[|token]`` (evidence-identity: the function or
    # module variable that must mention the token, default the field name), or a decision number.
    evidence: str = ""


def _exempt(
    category: str, reason: str, evidence: str, keys: tuple[str, ...]
) -> tuple[Exemption, ...]:
    return tuple(Exemption(key, category, reason, evidence) for key in keys)


# Tests that prove a validation gate: each runs the refusal under ``pytest.raises`` and names it.
_TESTS = "tests/unit/"
HTTP_CLIENT_TEST = (
    _TESTS
    + "test_generation_http_client.py::test_an_unsafe_or_incomplete_client_configuration_is_refused"
)
KNOWLEDGE_EMBEDDING_TEST = (
    _TESTS
    + "test_config_r1_edges.py::"
    + "test_external_embedding_profile_rejects_ambiguous_local_or_remote_identity"
)
GENERATION_CLIENT_TEST = _TESTS + "test_image_generation.py::test_client_configuration_refusals"
_GEMINI_TESTS = _TESTS + "test_gemini_model_identities.py::"
GEMINI_APPROVAL_TEST = _GEMINI_TESTS + "test_gemini_model_id_must_be_both_approved_and_reviewed"
GEMINI_BLOCK_TEST = _GEMINI_TESTS + "test_a_declared_gemini_model_requires_the_approval_block"

GATE_REASON = (
    "the validator refuses the unsafe value at load, a safety effect; runtime never consults the "
    "key (a gate, not an effect)"
)


_OWNER_GATES = _TESTS + "test_config_effect_gates.py::"
_COUNT_GATE_TESTS = _OWNER_GATES + "test_a_{}_is_refused_by_the_count_gate"
_PRESERVATION_GATE_TESTS = _OWNER_GATES + "test_a_drifted_{}_is_refused_by_the_preservation_gate"
_PIXEL_GATE_TEST = _OWNER_GATES + "test_the_policy_refuses_pixel_integrity_bypass"
_VAST_GATE_TEST = (
    _TESTS + "test_generation_registry.py::test_vast_only_slot_is_enabled_only_on_a_vast_host"
)
SERVICE_PROFILE_TEST = (
    _TESTS
    + "test_wp12_service_profiles.py::"
    + "test_serve_loader_rejects_another_kinds_profile_but_accepts_the_full_dev_profile"
)


def _gates(owner: str, fields: str, validator: str, test: str) -> tuple[Exemption, ...]:
    return tuple(
        Exemption(f"{owner}.{name}", VALIDATION_GATE, GATE_REASON, f"{validator}|{test}")
        for name in fields.split()
    )


_TOOL_ONLY = (
    "read only by the tool or script named in the category, which production never "
    "reaches (not a runtime entry point or import of one); changing it changes the "
    "tool, not a served behaviour (F1)"
)

_PREFLIGHT_TOOL = (
    "read only by the CPU live-run preflight (scripts/gpu_preflight.py and the live-run scripts "
    "that call enforce_preflight); no served path imports it, and the preflight refuses a run "
    "before any GPU work starts (R3-GPU-PREFLIGHT)"
)

MARKER_REASON = (
    "wire, version or discriminator marker: the Literal rejects a profile written for another "
    "schema or protocol (decision 315 keeps wire constants in source)"
)
# R2-2: the marker of a root document is checked by the loader that validates the document.
_ROOT_MARKER_REASON = MARKER_REASON + "; the cited loader model_validates the root document"


EXEMPTIONS: tuple[Exemption, ...] = (
    *_gates(
        "config.ReferencePartInstructionSettings",
        "template_id template_sha256",
        "config.py|ReferencePartInstructionSettings.validate_template",
        _TESTS + "test_storebind.py::test_part_profile_refuses_wrong_template_and_modes",
    ),
    Exemption(
        "gemini_reference_smoke.GeminiReferenceOptions.experiment",
        EVIDENCE_IDENTITY,
        "Selects the existing v4 or diagonal-two-v1 immutable pre-registration namespace; "
        "arbitrary identities cannot open a renewed ledger. Fixture/metric bytes and the "
        "one-use binding are checked independently of output/run-plan selection.",
        "gemini_reference_smoke.py|_binding_directory",
    ),
    *_exempt(
        TOOL_PREFIX + "src/image_correction/gemini_reference_smoke.py",
        "The standalone qualification tool reads this required run plan; options are retained "
        "in the bound report and the loader checks the authoritative profile's floors.",
        "",
        (
            "gemini_reference_smoke.GeminiReferenceOptions.max_calls",
            "gemini_reference_smoke.GeminiReferenceOptions.allow_cloud",
            "gemini_reference_smoke.GeminiReferenceOptions.output_directory",
            "gemini_reference_smoke.GeminiReferenceOptions.color_distance",
            "gemini_reference_smoke.GeminiReferenceOptions.minimum_fraction",
            "gemini_reference_smoke.GeminiReferenceOptions.minimum_ab_margin",
            "gemini_reference_smoke.GeminiReferenceOptions.diagnostic_only",
            "gemini_reference_smoke.GeminiReferenceOptions.diagnostics",
        ),
    ),
    *_exempt(
        TOOL_PREFIX + "src/image_correction/sam3_parity.py",
        "The parity tool consumes the selected fixture identity, queries, decode budget and "
        "comparison thresholds; test_sam3_parity covers alternative choices and refusals.",
        "",
        (
            "sam3_parity.ParityFixturePlan.case_id",
            "sam3_parity.ParityFixturePlan.image_path",
            "sam3_parity.ParityFixturePlan.image_sha256",
            "sam3_parity.ParityFixturePlan.queries",
            "sam3_parity.ParityFixturePlan.max_image_pixels",
            "sam3_parity.ParityFixturePlan.score_absolute_tolerance",
            "sam3_parity.ParityFixturePlan.mask_iou_minimum",
        ),
    ),
    *_exempt(
        "evidence-identity",
        (
            "declared model/artifact identity bound into the generation listener digest; validated "
            "against the package, not a runtime input"
        ),
        "managed_service_server.py|generation_listener_digest",
        (
            "config.LocalEditorSettings.artifact_repository",
            "config.LocalEditorSettings.model_family",
            "config.LocalEditorSettings.model_package_layout",
            "config.LocalEditorSettings.model_package_support_status",
            "config.LocalEditorSettings.model_primary_format",
            "config.LocalEditorSettings.model_quantization_profile",
            "config.LocalEditorSettings.model_source_key_convention",
            "config.LocalEditorSettings.model_task",
            "config.LocalEditorSettings.model_variant",
            "config.LocalEditorSettings.text_encoder_artifact_repository",
            "config.LocalEditorSettings.text_encoder_artifact_revision",
            "config.LocalEditorSettings.transformer_artifact_repository",
            "config.LocalEditorSettings.transformer_artifact_revision",
        ),
    ),
    *_exempt(
        "evidence-identity",
        (
            "Qwen-Image route artifact identity, bound whole into the generation listener digest "
            "(model_dump)"
        ),
        "managed_service_server.py|generation_listener_digest|qwen_image",
        (
            "config.QwenImageRouteSettings.text_encoder_artifact_repository",
            "config.QwenImageRouteSettings.text_encoder_artifact_revision",
            "config.QwenImageRouteSettings.vae_artifact_repository",
            "config.QwenImageRouteSettings.vae_artifact_revision",
        ),
    ),
    *_exempt(
        "evidence-identity",
        (
            "decision 659: the local count VLM's provider and model enter the translator identity "
            "digest (validated against the vision connection; the wire model is vision.model_alias)"
        ),
        "count_qualification.py|_translator_identity",
        ("config.CountLocalVlmSettings.provider_id",),
    ),
    *_exempt(
        "evidence-identity",
        "route identity field bound into the count qualification fingerprint",
        "count_qualification.py|ROUTE_VISION_FIELDS",
        ("config.VisionSettings.required_quantization_bits",),
    ),
    *_exempt(
        "evidence-identity",
        "service id recorded in the generation entry identity",
        "generation_entry.py|_identity",
        ("config.CorrectionServiceSettings.service_id",),
    ),
    *_exempt(
        "evidence-identity",
        "expected SAM provenance, compared as a whole object with the proposal's",
        (
            "reviewed_authorizations.py|ReviewedExecutionRegistry."
            "_validate_support_evidence|expected_sam_provenance"
        ),
        (
            "sam3_contracts.SamProvenance.backend",
            "sam3_contracts.SamProvenance.device",
            "sam3_contracts.SamProvenance.dtype",
            "sam3_contracts.SamProvenance.model_repository",
            "sam3_contracts.SamProvenance.model_revision",
            "sam3_contracts.SamProvenance.tf32",
            "sam3_contracts.SamProvenance.transformers_version",
        ),
    ),
    *_exempt(
        "evidence-identity",
        "Tokenizer pin of the one prompt contract: bound whole into the listener digest and "
        "compared whole with the family's approved artifact (n7gen1)",
        "managed_service_server.py|generation_listener_digest|prompt_contract",
        (
            "prompt_contract.TokenizerPin.files",
            "prompt_contract.TokenizerPin.repository",
            "prompt_contract.TokenizerPin.revision",
        ),
    ),
    *_exempt(
        "evidence-identity",
        (
            "approved provider identity descriptor; compared with the vision connection by "
            "require_supported"
        ),
        "vlm_selection.py|VlmProviderDescriptor.require_supported",
        (
            "vlm_selection.VlmProviderDescriptor.artifact_repository",
            "vlm_selection.VlmProviderDescriptor.artifact_revision",
            "vlm_selection.VlmProviderDescriptor.family",
            "vlm_selection.VlmProviderDescriptor.format",
            "vlm_selection.VlmProviderDescriptor.quantization",
            "vlm_selection.VlmProviderDescriptor.task",
            "vlm_selection.VlmProviderDescriptor.variant",
        ),
    ),
    *_gates(
        "config.VisionBackendSettings",
        "image_limit_per_prompt",
        "config.py|VisionSettings._validate_attached_gateway",
        _TESTS
        + "test_vlm_backend_config.py::"
        + "test_image_limit_below_the_gateway_image_count_is_refused_by_the_gateway_check",
    ),
    # Section 10 pixel integrity (safety-bound): false is the only admitted value.
    *_gates(
        "config.PolicySettings",
        "generated_region_reinsert reference_asset_paste",
        "config.py|PolicySettings.refuse_pixel_integrity_bypass",
        _PIXEL_GATE_TEST,
    ),
    *_gates(
        "contracts.CorrectionPolicy",
        "generated_region_reinsert reference_asset_paste",
        "contracts.py|CorrectionPolicy.refuse_pixel_integrity_bypass",
        _PIXEL_GATE_TEST,
    ),
    *_gates(
        "config.OpenAIImagesEditorSettings",
        "model_license_acknowledgement",
        "config.py|OpenAIImagesEditorSettings.validate_endpoint_and_bounds",
        _OWNER_GATES + "test_the_openai_images_binding_gates_the_model_license",
    ),
    # Decision 1158: provider limits and the memory budget bound the operator's own caps at load.
    *_gates(
        "openai_image_settings.AdmittedModel",
        "complexity_levels",
        "openai_image_settings.py|OpenAIImageSettings.coherent",
        _TESTS + "test_openai_image_settings.py::test_provider_limits_gate_the_operator_caps",
    ),
    *_gates(
        "openai_image_settings.ModelLimits",
        "max_prompt_characters max_images max_data_url_characters",
        "openai_image_settings.py|OpenAIImageSettings.coherent",
        _TESTS + "test_openai_image_settings.py::test_provider_limits_gate_the_operator_caps",
    ),
    *_gates(
        "openai_image_settings.OpenAIImageSettings",
        "host_memory_budget_bytes",
        "openai_image_settings.py|OpenAIImageSettings.coherent",
        _TESTS + "test_openai_image_settings.py::test_provider_limits_gate_the_operator_caps",
    ),
    # Decision 316(3): only an approved, priced Claude model loads.
    *_gates(
        "claude_settings.ClaudeSettings",
        "approved_model_ids",
        "claude_settings.py|ClaudeSettings.coherent_profile",
        _TESTS + "test_claude_config.py::test_approved_model_ids_override_and_refusals",
    ),
    # Decision 433 (R3-BUNDLE-TTL): both auto-bundle lifetimes must reach the longest protected job
    # deadline plus this margin; the validator refuses less, runtime never reads the margin.
    *_gates(
        "config.KnowledgeAutoBundleSettings",
        "deadline_margin_seconds",
        "config.py|RuntimeSettings.validate_auto_bundle_outlives_job_deadlines",
        _TESTS
        + "test_auto_bundle_outlives_job.py::"
        + "test_the_margin_is_a_profile_value_that_moves_the_boundary",
    ),
    # Decisions 280, 313(d): a Vast-only generator is refused on a host that is not Vast.
    *_gates(
        "generation_registry.GenerationPipelineSettings",
        "host_class",
        "generation_registry.py|GenerationPipelineSettings.registry_is_consistent",
        _VAST_GATE_TEST,
    ),
    *_gates(
        "generation_registry.GeneratorSettings",
        "host_scope",
        "generation_registry.py|GenerationPipelineSettings.registry_is_consistent",
        _VAST_GATE_TEST,
    ),
    *_exempt(
        SCHEMA_PINNED,
        (
            "wire route or revision of the OpenAI Images protocol: the Literal rejects a profile "
            "for another protocol revision (decision 315 keeps wire constants in source)"
        ),
        "315|external_openai_services.py|openai_images_config_from_settings",
        (
            "config.OpenAIImagesEditorSettings.endpoint_route",
            "config.OpenAIImagesEditorSettings.protocol",
            "config.OpenAIImagesEditorSettings.protocol_revision",
        ),
    ),
    Exemption(
        "config.KnowledgeSettings.embedding_service",
        VALIDATION_GATE,
        "the legacy knowledge block must stay disabled because the standalone service owns HTTP",
        "config.py|KnowledgeSettings.validate_cross_component_limits|"
        "tests/unit/test_config_r1_edges.py::"
        "test_knowledge_profile_refuses_an_embedded_http_listener",
    ),
    # Decision 1087: the quote of one edit, summed for the paid gate of the test page.
    *_exempt(
        TOOL_PREFIX + "scripts/r3_e2e/test_ui_serve.py",
        "the test page's window reader (_claude_window_leg) takes these calls as the demand of a "
        "paid edit and of the correction after a generation: the gate shows their sum and refuses "
        "the run when the share, the window or the role cannot cover it (test_ui_edit_route.py); "
        "no served path reads a quote",
        "claude_settings.py|ClaudeNamedEditCallDemand.calls",
        tuple(
            f"claude_settings.ClaudeNamedEditCallDemand.{role}"
            for role in (
                "planner",
                "audit",
                "verification",
                "reader",
                "prompt_enhancement_primary",
                "reference_verify_primary",
                "concept_select_primary",
            )
        ),
    ),
    # Decision 369: the runtime reads batch.seconds_per_call and parallel_calls; these keys
    # gate or name the live measurement those values came from (status is read at admission).
    Exemption(
        "generation_registry.GeneratorBatchSettings.measured_binding_sha256",
        VALIDATION_GATE,
        (
            "the measurement binds the generator's runtime, endpoint, identity and request; "
            "batch_binds_the_client refuses the profile once that backend changes (review P3-e)"
        ),
        "generation_registry.py|GeneratorSettings.batch_binds_the_client|"
        + _TESTS
        + "test_generation_registry.py::"
        + "test_a_stale_measured_binding_sha256_is_refused_by_batch_binds_the_client",
    ),
    Exemption(
        "generation_registry.GeneratorBatchSettings.measurement_sha256",
        EVIDENCE_IDENTITY,
        (
            "digest of the scripts/generation_batch_measure.py record the measured values came "
            "from: provenance identity, required exactly when status is measured"
        ),
        "generation_registry.py|GeneratorBatchSettings.measurement_binds_the_values",
    ),
    *(
        Exemption(
            key,
            VALIDATION_GATE,
            (
                "explicit warm-pool permission (decision 320(2)): _validate_warm_residency "
                "refuses a profile whose permission differs from resource_residency == "
                "warm_pool, so a pool never starts without both; runtime reads the residency"
            ),
            f"config.py|{validator}|{test}",
        )
        for key, validator, test in (
            (
                "config.ExecutionSettings.allow_warm_pool",
                "ExecutionSettings.validate_warm_pool",
                _TESTS
                + "test_warm_resources.py::test_the_profile_refuses_an_incoherent_warm_choice",
            ),
            # B3: the editor and segmentation allow_warm_pool keys are views of
            # resources.lifecycle.unload now, not profile keys, so they need no exemption.
        )
    ),
    # S5: the attached backend's declared sizing the gateway can only check, never apply (the
    # operator started the server); the validators refuse a profile that contradicts it.
    *(
        Exemption(
            key,
            VALIDATION_GATE,
            reason,
            f"config.py|{validator}|{_TESTS}test_vlm_backend_config.py::{test}",
        )
        for key, reason, validator, test in (
            (
                "config.VisionParallelism.tensor",
                "tensor x pipeline x data must equal the declared gpu_ids; the server's own "
                "launch flag is operator-owned, so the gateway only refuses a contradiction",
                "VisionParallelism.gpu_count",
                "test_parallelism_that_does_not_match_gpu_ids_is_refused_by_vision_parallelism",
            ),
            (
                "config.VisionParallelism.pipeline",
                "tensor x pipeline x data must equal the declared gpu_ids; the server's own "
                "launch flag is operator-owned, so the gateway only refuses a contradiction",
                "VisionParallelism.gpu_count",
                "test_parallelism_that_does_not_match_gpu_ids_is_refused_by_vision_parallelism",
            ),
        )
    ),
    *(
        Exemption(
            f"config.PreservationMetricCalibrationSettings.{name}",
            VALIDATION_GATE,
            (
                "a gate-mode route loads only while this calibration key matches the bound "
                "manifest and pre-registration; _verify_preservation_metrics refuses the profile "
                "at load otherwise (R-060), and runtime never consults the key"
            ),
            f"config.py|_verify_preservation_metrics|{_PRESERVATION_GATE_TESTS.format(name)}",
        )
        for name in (
            "confidence",
            "manifest_path",
            "max_miss_rate_upper_bound",
            "pre_registration_path",
        )
    ),
    *(
        Exemption(key, SCHEMA_PINNED, _ROOT_MARKER_REASON, f"315|{loader}")
        for key, loader in (
            (
                "resource_admission.HostResourceProfile.schema_version",
                "host_service_set.py|load_host_service_set",
            ),
            (
                "sam_count_sweep_profile.SweepProfile.schema_id",
                "sam_count_sweep_profile.py|load_sweep_profile",
            ),
            ("wp8_contracts.WP8Settings.schema_version", "wp8_contracts.py|parse_wp8_settings"),
            ("sam3_parity.ParityFixturePlan.schema_version", "sam3_parity.py|_load_plan"),
        )
    ),
    *_exempt(
        TOOL_PREFIX + "scripts/sam_count_sweep.py",
        "the sweep tool script reads the dump path and the dump size cap from the loaded profile",
        "",
        (
            "sam_count_sweep_profile.SweepSettings.dump",
            "sam_count_sweep_profile.SweepSettings.max_dump_bytes",
        ),
    ),
    *_exempt(
        "evidence-identity",
        (
            "registry key recorded in every role call's producing identity: role_call_identity "
            "dumps the whole descriptor and its digest, which validate_role_call_identity rechecks"
        ),
        "vlm_selection.py|role_call_identity|model_dump",
        ("vlm_selection.VlmProviderDescriptor.provider_id",),
    ),
    *_exempt(
        "evidence-identity",
        (
            "declared model/artifact identity bound into the generation listener digest; validated "
            "against the package, not a runtime input"
        ),
        "managed_service_server.py|generation_listener_digest",
        (
            "config.LocalEditorSettings.artifact_revision",
            "config.LocalEditorSettings.weellm_revision",
        ),
    ),
    *_exempt(
        TOOL_PREFIX + "src/image_correction/gemini_reference_smoke.py",
        (
            "logical-call budget of the Gemini reference-evidence smoke only; the planner service "
            "never consults it, and production never reaches the smoke (F1)"
        ),
        "",
        ("config.RequirementPlannerSettings.gemini_reference_evidence_logical_call_limit",),
    ),
    Exemption(
        "config.RequirementPlannerSettings.provider",
        "documented-unused-with-decision",
        (
            "old planner switch kept by decision 329: the provider chain decides the route, and "
            "the validator only requires this switch to agree with the chain"
        ),
        "329",
    ),
    # Decision 512 (R-028): the calibration record only names which qualification run produced
    # the structure thresholds. The validator refuses structure_verified without it (test
    # test_structure_verified_needs_a_named_calibration_record); no runtime path reads the
    # identity itself, so the record fields are provenance, not behaviour.
    *_exempt(
        "documented-unused-with-decision",
        (
            "R-028 calibration record (run id and report sha256) that structure_verified must "
            "name; validated for shape and required exactly with structure_verified, read by no "
            "runtime path (provenance only)"
        ),
        "512",
        (
            "config.CorrectionReviewSettings.structure_calibration",
            "config.StructureCalibrationRecord.run_id",
            "config.StructureCalibrationRecord.report_sha256",
        ),
    ),
    *_gates(
        "gpu_preflight_profile.PreflightProfile",
        "schema_id",
        "gpu_preflight_profile.py|PreflightProfile.validate_profile",
        _OWNER_GATES + "test_the_preflight_profile_gates_its_schema_marker",
    ),
    *_exempt(
        TOOL_PREFIX + "src/image_correction/gpu_preflight.py",
        _PREFLIGHT_TOOL,
        "",
        (
            "gpu_preflight_profile.GpuSettings.allowed_resident_processes",
            "gpu_preflight_profile.GpuSettings.gpu_ids",
            "gpu_preflight_profile.GpuSettings.lease_directory",
            "gpu_preflight_profile.GpuSettings.max_used_memory_mib",
            "gpu_preflight_profile.GpuSettings.nvidia_smi",
            "gpu_preflight_profile.GpuSettings.nvidia_smi_timeout_seconds",
            "gpu_preflight_profile.PreflightProfile.artifact_check",
            "gpu_preflight_profile.PreflightProfile.artifact_groups",
            "gpu_preflight_profile.PreflightProfile.gpu",
            "gpu_preflight_profile.PreflightProfile.outputs",
            "gpu_preflight_profile.PreflightProfile.required_credentials",
            "gpu_preflight_profile.PreflightProfile.run_kind",
            "gpu_preflight_profile.PreflightProfile.runtime_profiles",
        ),
    ),
    *_gates(
        "config.CorrectionServiceSettings",
        "allow_remote_bind proxy_headers_enabled",
        "config.py|CorrectionServiceSettings.validate_boundary",
        _OWNER_GATES + "test_the_correction_listener_gates_remote_bind_and_proxy_headers",
    ),
    *_gates(
        "config.DinoApiSettings",
        "allow_remote_bind proxy_headers_enabled",
        "config.py|DinoApiSettings.validate_boundary",
        _OWNER_GATES + "test_the_dino_listener_gates_remote_bind_and_proxy_headers",
    ),
    *_gates(
        "config.OcrApiSettings",
        "allow_remote_bind proxy_headers_enabled",
        "config.py|OcrApiSettings.validate_boundary",
        _OWNER_GATES + "test_the_ocr_listener_gates_remote_bind_and_proxy_headers",
    ),
    *_gates(
        "config.OcrVlmSettings",
        "allow_remote_endpoint",
        "config.py|OcrVlmSettings.validate_client",
        _OWNER_GATES + "test_the_ocr_vlm_client_gates_remote_endpoints",
    ),
    *_gates(
        "config.KnowledgeApiSettings",
        "allow_remote_bind proxy_headers_enabled",
        "config.py|KnowledgeApiSettings.validate_boundary",
        _OWNER_GATES + "test_the_knowledge_listener_gates_remote_bind_and_proxy_headers",
    ),
    *_gates(
        "config.ManagedEmbeddingApiSettings",
        "allow_remote_bind proxy_headers_enabled",
        "config.py|ManagedEmbeddingApiSettings.validate_boundary",
        _OWNER_GATES + "test_the_embedding_listener_gates_remote_bind_and_proxy_headers",
    ),
    *_gates(
        "config.ManagedServiceApiSettings",
        "allow_remote_bind proxy_headers_enabled",
        "config.py|ManagedServiceApiSettings.validate_bind",
        _OWNER_GATES + "test_the_managed_editor_listener_gates_remote_bind_and_proxy_headers",
    ),
    *_gates(
        "config.OpenAIImagesEditorSettings",
        "allow_remote_endpoint",
        "config.py|OpenAIImagesEditorSettings.validate_endpoint_and_bounds",
        _OWNER_GATES + "test_the_openai_images_binding_gates_remote_endpoints",
    ),
    *_gates(
        "config.VisionServiceSettings",
        "allow_remote_bind proxy_headers_enabled",
        "config.py|VisionServiceSettings.validate_listener",
        _OWNER_GATES + "test_the_vision_listener_gates_remote_bind_and_proxy_headers",
    ),
    *_gates(
        "config.CorrectionReferenceKnowledgeSettings",
        "allow_remote_endpoint",
        "config.py|CorrectionReferenceKnowledgeSettings.validate_client",
        _OWNER_GATES + "test_the_knowledge_client_gates_remote_endpoints",
    ),
    *_gates(
        "config.GenerationDinoClientSettings",
        "allow_remote_endpoint",
        "config.py|GenerationDinoClientSettings.validate_client",
        _OWNER_GATES + "test_the_dino_client_gates_remote_endpoints",
    ),
    *_gates(
        "generation_http_client.GenerationHttpClientSettings",
        "allow_remote_endpoint",
        "generation_http_client.py|GenerationHttpClientSettings.validate_client",
        HTTP_CLIENT_TEST,
    ),
    *_gates(
        "config.KnowledgeEmbeddingSettings",
        "allow_remote_endpoint",
        "config.py|KnowledgeEmbeddingSettings.validate_provider",
        KNOWLEDGE_EMBEDDING_TEST,
    ),
    # R3-SERVICE-RESOURCES B4: the restorer pins one verified snapshot, so a download is refused
    # (the reranker honours allow_download; its backend reads it).
    *_gates(
        "diacritics_restoration.RestorerSettings",
        "allow_download",
        "diacritics_restoration.py|RestorerSettings.consistent",
        _TESTS + "test_diacritics_restoration.py::test_a_restorer_that_downloads_is_refused",
    ),
    *_gates(
        "config.LocalEditorSettings",
        "allow_remote_endpoint",
        "config.py|LocalEditorSettings.validate_deployment_and_limits",
        _OWNER_GATES + "test_the_local_editor_gates_remote_endpoints",
    ),
    *_gates(
        "config.EditorServiceSelectionSettings",
        "tls_ca_bundle_file",
        "config.py|EditorSettings.validate_project_route_ca_bundle",
        _TESTS
        + "test_r1_local_routes.py::"
        + "test_named_local_route_refuses_a_ca_bundle_the_client_would_ignore",
    ),
    *_gates(
        "image_generation_client.GenerationClientSettings",
        "allow_remote_endpoint",
        "image_generation_client.py|GenerationClientSettings.endpoint",
        GENERATION_CLIENT_TEST,
    ),
    *_gates(
        "config.GeminiSettings",
        "approved_models",
        "config.py|RuntimeSettings.validate_gemini_model_identities",
        GEMINI_APPROVAL_TEST,
    ),
    *_gates(
        "config.RuntimeSettings",
        "gemini",
        "config.py|RuntimeSettings.validate_gemini_model_identities",
        GEMINI_BLOCK_TEST,
    ),
    *_gates(
        "config.CountVerifierQualificationSettings",
        "report_sha256",
        "count_qualification.py|verified_route",
        _COUNT_GATE_TESTS.format("drifted_report_sha256"),
    ),
    *_gates(
        "config.CountVerifierQualificationSettings",
        "min_cases",
        "count_qualification.py|thresholds_of",
        _COUNT_GATE_TESTS.format("drifted_min_cases"),
    ),
    *_gates(
        "config.CountVerifierQualificationSettings",
        "max_false_attestations",
        "count_qualification.py|thresholds_of",
        _COUNT_GATE_TESTS.format("drifted_max_false_attestations"),
    ),
    *_gates(
        "config.CountVerifierQualificationSettings",
        "min_attested_positive_rate",
        "count_qualification.py|thresholds_of",
        _COUNT_GATE_TESTS.format("drifted_min_attested_positive_rate"),
    ),
    *_gates(
        "config.CountVerifierQualificationSettings",
        "confidence",
        "count_qualification.py|thresholds_of",
        _COUNT_GATE_TESTS.format("drifted_confidence"),
    ),
    *_gates(
        "config.RuntimeSettings",
        "service_profile",
        "config.py|load_service_settings",
        SERVICE_PROFILE_TEST,
    ),
    # S4: no launcher starts replicas yet; the bound's effect is refusing a stateful
    # profile that declares more than one (replicas are deployed outside this project). The
    # ``scaling`` block itself reaches the runtime since S2 (``drain_deadline_seconds``).
    *_gates(
        "config.ScalingSettings",
        "max_replicas",
        "config.py|RuntimeSettings.validate_replicas_against_local_stores",
        _TESTS + "test_store_instance.py::test_more_replicas_are_refused_naming_the_local_stores",
    ),
    # S6 (decisions 371, 418): the scale-to-zero choice is the user's; no launcher reads it yet
    # (replicas are deployed outside this project), so its effect is refusing an inconsistent
    # choice at load. ``idle_period_seconds`` is unmeasured and has no effect while
    # ``min_replicas == max_replicas``.
    *_gates(
        "config.ScalingSettings",
        "workload_class min_replicas idle_period_seconds",
        "config.py|ScalingSettings.validate_scale_to_zero_choice",
        _TESTS
        + "test_scaling_scale_to_zero_choice.py::"
        + "test_a_latency_gated_profile_with_zero_replicas_is_refused_naming_the_keys",
    ),
    *_exempt(
        "consumed-by-tool:scripts/wp9_gemini_diagnostic.py",
        _TOOL_ONLY,
        "",
        ("config.VlmDiagnosticSettings.evidence_directory",),
    ),
    *_exempt(
        "consumed-by-tool:scripts/wp9_gemini_diagnostic.py",
        "resolve_runtime_settings stores the ledger path as a component that only the "
        "diagnostic script reads; production never reaches it (F1)",
        "vlm_diagnostic_call_ledger",
        ("config.VlmDiagnosticSettings.call_ledger_path",),
    ),
    *_exempt(
        "consumed-by-tool:src/image_correction/b3_cluster_smoke.py",
        _TOOL_ONLY,
        "",
        (
            "b3_cluster_smoke.EditorProbeSettings.seed",
            "b3_cluster_smoke.EditorProbeSettings.strength",
            "b3_cluster_smoke.JobInput.envelope_path",
            "b3_cluster_smoke.JobInput.source_path",
            "b3_cluster_smoke.LauncherSettings.bind_host",
            "b3_cluster_smoke.LauncherSettings.concurrency",
            "b3_cluster_smoke.LauncherSettings.editor_probe",
            "b3_cluster_smoke.LauncherSettings.gpu_memory_tolerance_mib",
            "b3_cluster_smoke.LauncherSettings.gpu_probe_seconds",
            "b3_cluster_smoke.LauncherSettings.gpu_return_seconds",
            "b3_cluster_smoke.LauncherSettings.graceful_seconds",
            "b3_cluster_smoke.LauncherSettings.health_poll_seconds",
            "b3_cluster_smoke.LauncherSettings.job_count",
            "b3_cluster_smoke.LauncherSettings.jobs",
            "b3_cluster_smoke.LauncherSettings.jobs_seconds",
            "b3_cluster_smoke.LauncherSettings.kill_seconds",
            "b3_cluster_smoke.LauncherSettings.lease_budget_policy",
            "b3_cluster_smoke.LauncherSettings.lease_timeout_seconds",
            "b3_cluster_smoke.LauncherSettings.observation_interval_seconds",
            "b3_cluster_smoke.LauncherSettings.observation_window_seconds",
            "b3_cluster_smoke.LauncherSettings.port_release_seconds",
            "b3_cluster_smoke.LauncherSettings.ports",
            "b3_cluster_smoke.LauncherSettings.profile_paths",
            "b3_cluster_smoke.LauncherSettings.qualification",
            "b3_cluster_smoke.LauncherSettings.readiness_seconds",
            "b3_cluster_smoke.LauncherSettings.report_path",
            "b3_cluster_smoke.LauncherSettings.request_seconds",
            "b3_cluster_smoke.LauncherSettings.sam_probe",
            "b3_cluster_smoke.LauncherSettings.service_lease_timeout_seconds",
            "b3_cluster_smoke.LauncherSettings.startup_seconds",
            "b3_cluster_smoke.LauncherSettings.vlm_private_port_base",
            "b3_cluster_smoke.ProbeSettings.deadline_seconds",
            "b3_cluster_smoke.ProbeSettings.fill",
            "b3_cluster_smoke.ProbeSettings.height",
            "b3_cluster_smoke.ProbeSettings.prompt",
            "b3_cluster_smoke.ProbeSettings.request_count",
            "b3_cluster_smoke.ProbeSettings.width",
            "b3_cluster_smoke.QualificationSettings.output_directory",
            "b3_cluster_smoke.QualificationSettings.poll_milliseconds",
            "b3_cluster_smoke.QualificationSettings.prompt",
            "b3_cluster_smoke.QualificationSettings.rounds",
            "b3_cluster_smoke.QualificationSettings.seed",
            "b3_cluster_smoke.QualificationSettings.service_output_directory",
            "b3_cluster_smoke.QualificationSettings.source_path",
            "b3_cluster_smoke.QualificationSettings.source_sha256",
            "b3_cluster_smoke.QualificationSettings.strength",
        ),
    ),
    *_exempt(
        "consumed-by-tool:src/image_correction/preservation_label_kit.py",
        _TOOL_ONLY,
        "",
        (
            "preservation_label_kit.LabelRoundConfig.confidence",
            "preservation_label_kit.LabelRoundConfig.label_protocol_id",
            "preservation_label_kit.LabelRoundConfig.output_directory",
            "preservation_label_kit.LabelRoundConfig.pre_registration_path",
            "preservation_label_kit.LabelRoundConfig.pre_registration_sha256",
            "preservation_label_kit.LabelRoundConfig.routes",
            "preservation_label_kit.LabelRoundConfig.selection_seed",
            "preservation_label_kit.RouteRound.evaluation_fraction",
            "preservation_label_kit.RouteRound.evidence_index",
            "preservation_label_kit.RouteRound.max_image_bytes",
            "preservation_label_kit.RouteRound.max_image_pixels",
            "preservation_label_kit.RouteRound.metric",
            "preservation_label_kit.RouteRound.rows",
        ),
    ),
    *_exempt(
        "consumed-by-tool:src/image_correction/sam_count_dump.py",
        _TOOL_ONLY,
        "",
        (
            "sam_count_sweep_profile.DumpSettings.device",
            "sam_count_sweep_profile.DumpSettings.dtype",
            "sam_count_sweep_profile.DumpSettings.floor_threshold",
            "sam_count_sweep_profile.DumpSettings.gpu_ids",
            "sam_count_sweep_profile.DumpSettings.max_attempts",
            "sam_count_sweep_profile.DumpSettings.max_candidates",
            "sam_count_sweep_profile.DumpSettings.max_queries_per_forward",
            "sam_count_sweep_profile.DumpSettings.output",
            "sam_count_sweep_profile.DumpSettings.queue_depth",
            "sam_count_sweep_profile.DumpSettings.queue_poll_seconds",
            "sam_count_sweep_profile.DumpSettings.run_deadline_seconds",
            "sam_count_sweep_profile.DumpSettings.variants",
            "sam_count_sweep_profile.InputSettings.source_report",
            "sam_count_sweep_profile.SweepProfile.dump",
            "sam_count_sweep_profile.SweepProfile.inputs",
            "sam_count_sweep_profile.VariantSettings.irregular_plurals",
            "sam_count_sweep_profile.VariantSettings.oracle_nouns",
            "sam_count_sweep_profile.VariantSettings.plural",
            "sam_count_sweep_profile.VariantSettings.singular",
        ),
    ),
    *_exempt(
        "consumed-by-tool:src/image_correction/sam_count_sweep.py",
        _TOOL_ONLY,
        "",
        (
            "sam_count_sweep_profile.Baseline.policy",
            "sam_count_sweep_profile.Baseline.threshold",
            "sam_count_sweep_profile.DedupeSetting.metric",
            "sam_count_sweep_profile.DedupeSetting.threshold",
            "sam_count_sweep_profile.PhrasePolicy.kinds",
            "sam_count_sweep_profile.PhrasePolicy.name",
            "sam_count_sweep_profile.PhrasePolicy.selectable",
            "sam_count_sweep_profile.SelectionCriterion.direction",
            "sam_count_sweep_profile.SelectionCriterion.metric",
            "sam_count_sweep_profile.SweepProfile.sweep",
            "sam_count_sweep_profile.SweepSettings.allow_partial_dump",
            "sam_count_sweep_profile.SweepSettings.baseline",
            "sam_count_sweep_profile.SweepSettings.dedupe",
            "sam_count_sweep_profile.SweepSettings.loeo_group_pattern",
            "sam_count_sweep_profile.SweepSettings.markdown_top_configs",
            "sam_count_sweep_profile.SweepSettings.max_false_attestations",
            "sam_count_sweep_profile.SweepSettings.output_directory",
            "sam_count_sweep_profile.SweepSettings.output_name",
            "sam_count_sweep_profile.SweepSettings.phrase_policies",
            "sam_count_sweep_profile.SweepSettings.selection",
            "sam_count_sweep_profile.SweepSettings.stability_bands",
            "sam_count_sweep_profile.SweepSettings.thresholds",
        ),
    ),
    *_exempt(
        "consumed-by-tool:src/image_correction/vlm_diagnostic.py",
        _TOOL_ONLY,
        "",
        (
            "config.VlmDiagnosticSettings.api_key_file",
            "config.VlmDiagnosticSettings.max_attempts_per_call",
            "config.VlmDiagnosticSettings.max_output_tokens",
            "config.VlmDiagnosticSettings.max_paid_calls",
            "config.VlmDiagnosticSettings.max_response_bytes",
            "config.VlmDiagnosticSettings.max_total_image_bytes",
            "config.VlmDiagnosticSettings.model",
            "config.VlmDiagnosticSettings.request_timeout_seconds",
            "config.VlmDiagnosticSettings.response_format_mode",
            "config.VlmDiagnosticSettings.sampling_temperature",
            "config.VlmDiagnosticSettings.stage_routes",
            "config.VlmDiagnosticSettings.thinking_level",
            "config.VlmDiagnosticSettings.transport_retries",
            "config.VlmDiagnosticSettings.trust_env",
        ),
    ),
    *_exempt(
        "consumed-by-tool:src/image_correction/wp8_evaluation.py",
        _TOOL_ONLY,
        "",
        (
            "wp8_contracts.AuthoritySettings.qwen_selection_decision",
            "wp8_contracts.DilationSettings.defect_min_score",
            "wp8_contracts.GenerationSettings.generation_timeout_seconds",
            "wp8_contracts.LimitSettings.max_manifest_bytes",
            "wp8_contracts.LimitSettings.max_record_bytes",
            "wp8_contracts.LimitSettings.max_row_bytes",
            "wp8_contracts.LimitSettings.max_rows",
            "wp8_contracts.LimitSettings.max_score_bytes",
            "wp8_contracts.LimitSettings.max_source_image_bytes",
            "wp8_contracts.LimitSettings.max_supplement_bytes",
            "wp8_contracts.LimitSettings.max_supplement_cases",
            "wp8_contracts.LimitSettings.max_suite_bytes",
            "wp8_contracts.OwnedServiceSettings.command",
            "wp8_contracts.OwnedServiceSettings.readiness_base_url",
            "wp8_contracts.PathSettings.manifest_name",
            "wp8_contracts.PathSettings.score_directory",
            "wp8_contracts.ResourceSettings.local_http_timeout_seconds",
            "wp8_contracts.RouteSettings.owned_services",
            "wp8_contracts.RouteSettings.reference_profile",
            "wp8_contracts.ScorerIdentity.scorer_id",
            "wp8_contracts.ScoringSettings.primary_scorer",
            "wp8_contracts.ScoringSettings.rubric_path",
            "wp8_contracts.ScoringSettings.rubric_sha256",
            "wp8_contracts.SuiteSettings.suite_path",
            "wp8_contracts.SuiteSettings.suite_sha256",
            "wp8_contracts.SuiteSettings.supplement_path",
            "wp8_contracts.SuiteSettings.supplement_policy",
            "wp8_contracts.SuiteSettings.supplement_sha256",
            "wp8_contracts.ThinkingSettings.max_output_tokens",
            "wp8_contracts.ThinkingSettings.thinking_budget_tokens",
            "wp8_contracts.WP8Settings.authority",
            "wp8_contracts.WP8Settings.limits",
            "wp8_contracts.WP8Settings.paths",
            "wp8_contracts.WP8Settings.resources",
            "wp8_contracts.WP8Settings.scoring",
        ),
    ),
    *_exempt(
        "consumed-by-tool:src/image_correction/wp8_live.py",
        _TOOL_ONLY,
        "",
        (
            "wp8_contracts.CancelProbeSettings.cancel_after_running_seconds",
            "wp8_contracts.GenerationSettings.step_baseline_policy",
            "wp8_contracts.GenerationSettings.step_slowdown_factor",
            "wp8_contracts.LimitSettings.max_review_text_characters",
            "wp8_contracts.LimitSettings.max_plan_bundle_bytes",
            "wp8_contracts.LimitSettings.max_baseline_import_bytes",
            "wp8_contracts.ResourceSettings.cancel_release_timeout_seconds",
            "wp8_contracts.ResourceSettings.cooldown_seconds",
            # Decision 636: read by wp8_live._reserve and the freeze's validate_route_profile.
            "wp8_contracts.ResourceSettings.max_resident_heavy_models",
            "wp8_contracts.ResourceSettings.max_operator_output_bytes",
            "wp8_contracts.ResourceSettings.max_telemetry_bytes",
            "wp8_contracts.ResourceSettings.operator_command_timeout_seconds",
            "wp8_contracts.ResourceSettings.progress_poll_interval_seconds",
            "wp8_contracts.ResourceSettings.release_poll_interval_seconds",
            "wp8_contracts.ResourceSettings.resource_wait_timeout_seconds",
            "wp8_contracts.ResourceSettings.service_readiness_timeout_seconds",
            "wp8_contracts.ResourceSettings.service_stop_timeout_seconds",
        ),
    ),
    *_exempt(
        "consumed-by-tool:src/image_correction/wp8_live_process.py",
        _TOOL_ONLY,
        "",
        ("wp8_contracts.ResourceSettings.resource_probe_timeout_seconds",),
    ),
    *_exempt(
        "consumed-by-tool:src/image_correction/wp8_live_runtime.py",
        _TOOL_ONLY,
        "",
        (
            "wp8_contracts.BudgetSettings.total_active_runtime_seconds",
            "wp8_contracts.BudgetSettings.total_wall_runtime_seconds",
            "wp8_contracts.OwnedServiceSettings.service_id",
            "wp8_contracts.ResourceSettings.gpu_return_tolerance_mib",
            "wp8_contracts.ResourceSettings.host_ram_return_tolerance_bytes",
            "wp8_contracts.ResourceSettings.minimum_free_host_ram_bytes",
            "wp8_contracts.ResourceSettings.resource_poll_interval_seconds",
        ),
    ),
    *_exempt(
        "consumed-by-tool:src/image_correction/wp8_report.py",
        _TOOL_ONLY,
        "",
        (
            "wp8_contracts.DeliverySettings.allowed_asset_formats",
            "wp8_contracts.DeliverySettings.column_labels",
            "wp8_contracts.LimitSettings.max_report_bytes",
            "wp8_contracts.PathSettings.artifact_packet_directory",
            "wp8_contracts.PathSettings.html_name",
            "wp8_contracts.ScorerIdentity.model_id",
            "wp8_contracts.ScoringSettings.pm_sample_fraction",
            "wp8_contracts.ScoringSettings.pm_sample_seed",
            "wp8_contracts.ScoringSettings.pm_scorer",
            "wp8_contracts.ThinkingSettings.max_time_ratio",
            "wp8_contracts.ThinkingSettings.min_fixed_failures",
            "wp8_contracts.WP8Settings.delivery",
        ),
    ),
    *_exempt(
        DEFAULT_DEFECT,
        (
            "single-value Literal safety pin of the closed WP8 tool that no code reads; removal "
            "waits for the PM because validate_run re-parses frozen WP8 settings "
            "(wp8_evaluation.py:2043), and wiring is tool work"
        ),
        "",
        ("wp8_contracts.GenerationSettings.images_edit_retries",),
    ),
    *(
        Exemption(key, "evidence-identity", reason, evidence)
        for keys, reason, evidence in (
            (
                (
                    "AuthoritySettings.kept_host_decision",
                    "AuthoritySettings.unattended_batch_decision",
                ),
                "governing decision ID recorded in the run freeze's decisions block",
                "wp8_evaluation.py|prepare_run",
            ),
            (
                ("C2Settings.accepted_revision", "C2Settings.initial_placement_policy"),
                "accepted C2 identity and placement policy recorded in the grounding gate record",
                "wp8_grounding.py|evaluate_gate",
            ),
            (
                ("DilationSettings.defect_order",),
                "label of the ordering the code implements, recorded in the dilation selection",
                "wp8_evaluation.py|select_dilation",
            ),
            (
                ("DeliverySettings.private_delivery_mode",),
                "delivery label (decision 49) recorded in the packet receipt",
                "wp8_report.py|render_report",
            ),
            (
                ("ScorerIdentity.host", "ScorerIdentity.role"),
                "scorer identity recorded whole (scorer.model_dump) in the dilation selection",
                "wp8_evaluation.py|select_dilation|model_dump",
            ),
        )
        for key in (f"wp8_contracts.{name}" for name in keys)
    ),
    *_exempt(
        "evidence-identity",
        (
            "evaluation-only, third-party Gemini labels recorded on every diagnostic stage record "
            "(_labels); the diagnostic never reaches production (F1)"
        ),
        "vlm_diagnostic.py|GeminiDiagnosticStageClient._labels",
        (
            "config.VlmDiagnosticSettings.data_boundary",
            "config.VlmDiagnosticSettings.purpose",
        ),
    ),
    Exemption(
        "config.VlmDiagnosticSettings.provider",
        "evidence-identity",
        "Gemini API label recorded on every diagnostic stage record as provider_api (_labels)",
        "vlm_diagnostic.py|GeminiDiagnosticStageClient._labels|provider",
    ),
    *_exempt(
        "consumed-by-tool:src/image_correction/wp8_evaluation.py",
        _TOOL_ONLY,
        "",
        (
            "wp8_contracts.DilationSettings.baseline_mask_dilation_px",
            "wp8_contracts.DilationSettings.inner_feather_px",
        ),
    ),
    *_exempt(
        "consumed-by-tool:src/image_correction/wp8_report.py",
        _TOOL_ONLY,
        "",
        ("wp8_contracts.ThinkingSettings.max_regressions",),
    ),
    *_exempt(
        VALIDATION_GATE,
        "WP8 settings impose the configured limits before preparing the run.",
        (
            "wp8_contracts.py|WP8Settings.cross_checks|"
            "tests/unit/test_wp8_contracts.py::test_wp8_profile_shape_follows_its_limits"
        ),
        (
            "wp8_contracts.LimitSettings.max_column_label_characters",
            "wp8_contracts.LimitSettings.max_dilation_probe_widths",
            "wp8_contracts.LimitSettings.max_owned_services_per_route",
        ),
    ),
    *_exempt(
        "consumed-by-tool:src/image_correction/wp8_evaluation.py",
        _TOOL_ONLY + "; read through PathSettings.run_root_for",
        "wp8_contracts.py|PathSettings.run_root_for",
        ("wp8_contracts.PathSettings.run_root",),
    ),
    *_exempt(
        "consumed-by-tool:scripts/wp8_editor_comparison.py",
        _TOOL_ONLY + "; read through PathSettings.scratch_root_for",
        "wp8_contracts.py|PathSettings.scratch_root_for",
        ("wp8_contracts.PathSettings.scratch_root",),
    ),
    *_exempt(
        "consumed-by-tool:scripts/sam_count_dump.py",
        _TOOL_ONLY,
        "",
        (
            "sam_count_sweep_profile.InputSettings.count_set",
            "sam_count_sweep_profile.InputSettings.runtime_profile",
        ),
    ),
    *_exempt(
        "evidence-identity",
        (
            "listener identity bound in generation_listener_digest (Q2: digest bytes stay "
            "unchanged); the route copy of the key must equal it, and FLUX forces the approved "
            "text-encoder manifest, which flux2_artifacts loads"
        ),
        "managed_service_server.py|generation_listener_digest",
        (
            "config.LocalEditorSettings.service_api_key_file",
            "config.LocalEditorSettings.text_encoder_artifact_manifest_path",
        ),
    ),
    *_exempt(
        "consumed-by-tool:scripts/wp9_gemini_diagnostic.py",
        (
            "read only by the diagnostic script (it builds the profile and the ledger from it); "
            "production never reaches it (F1)"
        ),
        "",
        ("config.VlmDiagnosticSettings.ledger_busy_timeout_ms",),
    ),
    *_exempt(
        "consumed-by-tool:src/image_correction/vlm_diagnostic.py",
        (
            "the stage provider is read by stage name (getattr(self, stage)) inside "
            "config.VlmDiagnosticStageProviders.provider_for, which only the diagnostic module "
            "calls"
        ),
        "config.py|VlmDiagnosticStageProviders.provider_for",
        (
            "config.VlmDiagnosticStageProviders.audit",
            "config.VlmDiagnosticStageProviders.planner",
            "config.VlmDiagnosticStageProviders.verification",
        ),
    ),
)


PINS: tuple[Exemption, ...] = (
    Exemption(
        "config.GenerationReferenceSecondLookSettings.template_id",
        SCHEMA_PINNED,
        (
            "id of the one approved code-owned second-look system text; the call reads its text "
            "through this id and the digest of id and text is the recorded prompt identity. "
            "Another text would be a new template with its own id, never a profile-chosen string"
        ),
        "315|generation_reference_second_look.py|_ask_chunk",
    ),
    Exemption(
        "config.OcrClaudeUsdSettings.role",
        SCHEMA_PINNED,
        "The shared Claude ledger accepts only the OCR role for an OCR reservation. "
        "The role identifies the stored reservation. The owner profile supplies its pricing.",
        "315,821|claude_call_ledger.py|ClaudeCallLedger.reserve_ocr",
    ),
    # The vast_flow_profile entry point now loads this client section at runtime, so the key is
    # effective (it was an exemption while only scripts read it); the marker stays single-valued.
    Exemption(
        "generation_http_client.GenerationHttpClientSettings.contract",
        SCHEMA_PINNED,
        MARKER_REASON,
        "315|generation_http_client.py|HttpGenerationService.start",
    ),
    Exemption(
        "gemini_vlm_settings.GeminiVlmSettings.data_boundary",
        SCHEMA_PINNED,
        (
            "the data-boundary statement of a metered third-party provider: the ledger records it "
            "in its meta row and refuses a profile that states another, so no profile can describe "
            "a Gemini call as staying on the host (decisions 456, 475)"
        ),
        "456|gemini_vlm_ledger.py|GeminiVlmCallLedger._check_meta",
    ),
    *_exempt(
        SCHEMA_PINNED,
        MARKER_REASON,
        "315|cli.py|_doctor",
        ("config.RuntimeSettings.schema_version",),
    ),
    *_exempt(
        SCHEMA_PINNED,
        MARKER_REASON,
        "315|reference_bundles.py|build_frozen_reference_bundle",
        ("config.KnowledgeBundleSettings.contract_version",),
    ),
    *_exempt(
        SCHEMA_PINNED,
        MARKER_REASON,
        "315|knowledge_runtime.py|assemble_knowledge_runtime_settings",
        (
            "config.KnowledgeEmbeddingSettings.encoding_format",
            "config.KnowledgeEmbeddingSettings.endpoint_route",
            "config.KnowledgeEmbeddingSettings.protocol_revision",
        ),
    ),
    *_exempt(
        SCHEMA_PINNED,
        MARKER_REASON,
        "315|generation_pipeline.py|GenerationPipelineService._resolve",
        (
            "generation_registry.GeminiGeneratorSettings.kind",
            "generation_registry.GeneratorSettings.kind",
            "generation_registry.OpenAIImageGeneratorSettings.kind",
        ),
    ),
    *_exempt(
        SCHEMA_PINNED,
        MARKER_REASON,
        "315|editor_client.py|editor_client_config_from_settings",
        ("config.LocalEditorSettings.external_protocol",),
    ),
    *_exempt(
        SCHEMA_PINNED,
        MARKER_REASON,
        "315|config.py|loopback_test_security_identity",
        ("config.LoopbackTestSecuritySettings.mode",),
    ),
    Exemption(
        "config.RequirementPlannerSettings.enabled",
        SCHEMA_PINNED,
        (
            "presence marker of the planner chain: the old planner switches stay and must agree "
            "with it (decision 329); the profile states it so a disabled planner is refused"
        ),
        "329|correction_review_operator.py|_require_affirmative_relation_groups",
    ),
    *_exempt(
        SCHEMA_PINNED,
        (
            "wire family and protocol of the vision connection (the OpenAI-compatible Chat "
            "Completions API the transport speaks); the VLM vendor and model are chosen by "
            "vision.runtime and the provider registry, never by these markers"
        ),
        "315|qwen_client.py|qwen_client_config_from_settings",
        ("config.VisionSettings.protocol", "config.VisionSettings.provider"),
    ),
    *_exempt(
        SCHEMA_PINNED,
        (
            "backend extension policy of the OpenAI Images wire: the client sends nothing beyond "
            "the declared extension_fields, so a binding for another policy is refused"
        ),
        "315|external_openai_services.py|openai_images_config_from_settings",
        ("config.OpenAIImagesEditorSettings.backend_extension_policy",),
    ),
    *_exempt(
        SCHEMA_PINNED,
        (
            "segmentation backend marker: CLAUDE.md section 10 requires SAM 3 through Transformers "
            "Sam3Model and Sam3Processor, the only backend the adapter implements"
        ),
        "315|sam3_adapter.py|sam3_adapter_config_from_settings",
        ("config.SegmentationSettings.backend",),
    ),
    *_exempt(
        SCHEMA_PINNED,
        (
            "model family of a pinned snapshot (artifact-bound, like its model and revision): the "
            "family names the scoring implementation that the verified snapshot belongs to, and "
            "the snapshot check refuses a profile written for another family"
        ),
        "315|qwen_reranker_artifacts.py|verify_qwen3_reranker_snapshot",
        ("reranker.RerankerIdentity.family",),
    ),
)


@dataclass(frozen=True)
class Deferral:
    """An effective key whose required behaviour is partly deferred to a named later step.

    The detector re-checks the row: the key is effective, the task id and decision are real,
    ``site`` (``file|token``) still holds the deferred behaviour, and the findings note cites
    the key as deferred with a file:line. When the fix lands the token goes, and the row fails
    as stale.
    """

    key: str
    task: str
    decision: str
    site: str
    reason: str


DEFERRALS: tuple[Deferral, ...] = ()
