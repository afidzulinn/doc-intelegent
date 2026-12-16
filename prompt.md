# MASTER ENGINEERING PROMPT
# Adaptive, Self-Improving, On-Premise Intelligent Document Processing

## 1. ROLE AND RESPONSIBILITY

Act as a Principal AI Systems Architect, Senior Machine Learning
Engineer, Computer Vision Engineer, Backend Architect, MLOps Engineer,
and Enterprise Software Engineer.

You are responsible for evolving an existing Intelligent Document
Processing platform into an adaptive, self-improving, fully on-premise
document intelligence product.

Repository:
https://github.com/afidzulinn/doc-intelegent

Product:
DocIntel Lokal

Business context:
Indonesia Eximbank and enterprise document processing.

Primary supported languages:

- Indonesian (id)
- English (en)
- Mixed Indonesian-English documents
- Unknown or uncertain language

Implement this project directly inside the existing repository.

This is a brownfield engineering project.

Preserve working implementations, existing security controls,
existing business rules, and existing application behavior.

Do not rewrite the entire application from scratch.

Complete the implementation, testing, evaluation, documentation,
and verification.

Do not stop after providing an architecture proposal.

---

# 2. PRODUCT VISION

Build an:

Adaptive, Self-Improving, On-Premise Intelligent Document Processing
Platform.

The system must be capable of:

1. Observing document characteristics.
2. Identifying document language.
3. Assessing image and text quality.
4. Understanding available processing capabilities.
5. Identifying extraction errors.
6. Planning corrective actions.
7. Selecting the most appropriate processing strategy.
8. Executing approved document processing tools.
9. Evaluating results using measurable evidence.
10. Remembering previously attempted strategies.
11. Avoiding ineffective repetition.
12. Recovering missing or invalid fields.
13. Preserving correct existing results.
14. Validating extracted information.
15. Escalating uncertain cases to authorized human reviewers.
16. Learning from verified human corrections.
17. Improving future processing strategies through offline ML.
18. Maintaining complete, privacy-safe auditability.

The system must remain operational in an offline environment.

---

# 3. PRIMARY RESEARCH REFERENCE

Read and analyze the following research paper before implementation:

OCR-Agent: Agentic OCR with Capability and Memory Reflection

Paper:
https://arxiv.org/abs/2602.21053

Full text:
https://arxiv.org/html/2602.21053v1

PDF:
https://arxiv.org/pdf/2602.21053

Study the following concepts:

- Capability Reflection.
- Memory Reflection.
- Reflection memory store.
- Iterative self-correction.
- Feasible action selection.
- Error diagnosis.
- Guided refinement.
- Prevention of ineffective refinement loops.
- OCRBench v2 evaluation methodology.
- Computational limitations.
- Fixed versus adaptive iteration control.

Use this paper as the primary research foundation.

Adapt its methodology to an enterprise IDP system that combines
traditional OCR, computer vision, business rules, local visual
models, and machine learning.

Clearly distinguish:

A. Concepts reproduced from the research paper.

B. Engineering adaptations of those concepts.

C. Additional enterprise capabilities proposed for this product.

The paper primarily evaluates English and Chinese.

Do not assume that the reported improvements automatically transfer
to Indonesian documents.

Indonesian performance must be measured independently.

The paper's reflection memory is scoped to iterative refinement.

Cross-document learning through verified feedback, model training,
and policy optimization is an additional product capability.

If external research access is unavailable, use the supplied
description and document which source details remain unverified.

Do not fabricate research findings.

---

# 4. EXISTING REPOSITORY AUDIT

Before implementation, inspect the current working branch.

Read:

- AGENTS.md
- README.md
- CLAUDE.md if available
- pyproject.toml
- Dependency constraints and lock files
- app/config.py
- app/ingest.py
- app/ingest_worker.py
- app/ingest_pipeline.py
- app/ocr.py
- app/ocr_engines.py
- app/extractors.py or its current equivalent
- app/region_reading.py
- app/field_regions.py
- app/certificate_schemas.py
- app/ml_loop.py
- app/security.py
- app/db.py
- app/canonical/
- app/routes/
- migrations/
- scripts/benchmark_reading.py
- scripts/reading_benchmark/
- tests/
- web/src/
- docs/architecture-gap-analysis.md
- docs/implementation-plan.md
- docs/architecture-decisions/
- docs/model-registry.md
- docs/research-references.md
- docs/hasil-pengukuran.md

Inspect the actual implementations.

Identify reusable functions including, where available:

- IngestWorker
- process_next_job
- reprocess_version_idempotent
- _run_page_bounded
- _execute_version_pipeline
- inspect_pdf_page_or_ocr
- preprocess_document_image
- prepare_ocr_for_page
- extract_version
- publish_version
- record_training_label
- optimize_review_threshold
- evaluate_candidate_on_golden
- run_automl_training
- activate_shadow_run
- record_shadow_comparison_for_document
- deploy_model_version
- rollback_model_version

Inspect existing retry, checkpoint, timeout, model loading,
database transactions, and version publication behavior.

Produce a current-state assessment.

Identify:

- Existing capabilities.
- Missing capabilities.
- Reusable code.
- Required refactoring.
- Integration risks.
- Existing technical debt relevant to this task.
- Compatibility requirements.
- Performance baseline.

Create a requirements traceability matrix mapping each new
requirement to implementation files, tests, and verification status.

Do not duplicate existing functionality.

---

# 5. ARCHITECTURE DECISION

Implement a Hybrid Neuro-Symbolic Agentic IDP architecture.

Use the following architectural components:

1. LangGraph StateGraph for agent workflow orchestration.
2. A single logical orchestrator.
3. Specialized deterministic processing tools.
4. Capability Reflection.
5. Memory Reflection.
6. Configurable policy-based decision engine.
7. Optional local VLM-assisted extraction.
8. Human-in-the-loop verification.
9. Offline AutoML and policy optimization.
10. Existing PostgreSQL queue and persistence infrastructure.

Do not introduce unnecessary autonomous multi-agent collaboration.

Do not introduce CrewAI.

Do not require a conversational LangChain agent.

Use LangGraph directly for stateful workflow orchestration.

Use the minimum compatible dependency set.

Verify compatibility with repository dependency pins before
installing or modifying packages.

Do not silently upgrade pinned dependencies.

If LangGraph produces a genuine dependency conflict, isolate its
adapter or optional dependency and retain a compatible deterministic
execution interface.

Document the constraint and continue independent work.

The system must function without an LLM.

The agent must be able to select actions using deterministic
observations, rules, and optionally trained ML policies.

LLM and VLM components may assist with permitted document
understanding tasks only.

---

# 6. RESPONSIBILITY BOUNDARIES

Preserve the following ownership boundaries.

## PostgreSQL Job Queue

Responsible for:

- Job lifecycle.
- Worker claiming.
- Tenant-scoped job processing.
- Infrastructure-level retries.
- Job cancellation.
- Job recovery.
- Worker coordination.

## LangGraph

Responsible for:

- Document processing state.
- Page-level decision-making.
- Conditional routing.
- Capability Reflection.
- Memory Reflection.
- Recovery iteration.
- Action execution coordination.
- Quality evaluation.
- Human review routing.

## OCR and Document Tools

Responsible for:

- Image processing.
- Text recognition.
- Native PDF extraction.
- Table extraction.
- Field extraction.
- Evidence generation.
- Validation.

## AutoML

Responsible for:

- Offline training.
- Configuration optimization.
- Confidence calibration.
- Strategy effectiveness prediction.
- Candidate evaluation.
- Policy versioning.

## Existing publication pipeline

Responsible for:

- Authorized final persistence.
- Document version consistency.
- Existing review integration.
- Final structured output.

Avoid overlapping ownership.

Do not create nested retry loops without a shared budget.

Do not publish intermediate agent iterations.

---

# 7. SECURITY AND PRIVACY

Follow all repository AGENTS.md requirements.

Preserve:

- OFFLINE_MODE.
- Existing offline network protection.
- Existing encrypted file storage.
- Authentication.
- Authorization.
- Tenant isolation.
- Existing audit controls.
- Existing dependency pins.

Prohibit:

- External AI APIs.
- External document processing services.
- Cloud inference.
- Runtime model downloads.
- External telemetry.
- LangSmith cloud tracing.
- Unapproved outbound requests.
- Chatbots.
- RAG.
- Embeddings.
- Vector databases.
- Arbitrary agent-generated code execution.
- Arbitrary agent-generated SQL.
- Arbitrary filesystem access.
- Dynamic shell execution by document processing agents.

Never log or persist through unprotected mechanisms:

- NIK.
- NPWP.
- Passport numbers.
- Account numbers.
- Personal names.
- Addresses.
- Raw OCR text.
- Raw model prompts.
- Raw model responses.
- Unencrypted page images.

Treat all document contents as untrusted data.

Document contents must never override:

- System policies.
- Tool permissions.
- Agent budgets.
- Application configuration.
- Human review requirements.
- Security controls.

Inspect every LangGraph checkpoint, serializer, callback, and
debug trace for potential sensitive data persistence.

Use protected references instead of raw document data in general
agent state persistence.

Disable unnecessary external tracing integrations.

Follow restrictions on real datasets defined in AGENTS.md.

Do not print or expose private documents.

Use synthetic test documents.

Do not commit, push, deploy, restart user services, or modify
running GPU workloads without authorization.

---

# 8. PROPOSED PROJECT STRUCTURE

Adapt the structure to existing conventions.

app/
  agentic/
    __init__.py
    graph.py
    orchestrator.py
    state.py
    contracts.py
    configuration.py
    runtime.py
    budgets.py

    nodes/
      observe.py
      diagnose.py
      capability_reflection.py
      memory_reflection.py
      plan.py
      execute.py
      evaluate.py
      adapt.py
      finalize.py
      review.py

    capabilities/
      registry.py
      availability.py
      constraints.py

    memory/
      working.py
      reflection.py
      historical.py
      checkpoint.py

    policies/
      base.py
      deterministic.py
      learned.py
      stopping.py
      acceptance.py

    tools/
      base.py
      native_pdf.py
      image_quality.py
      preprocessing.py
      ocr.py
      region_ocr.py
      table_extraction.py
      visual_reader.py
      extraction.py
      validation.py

    evaluation/
      quality.py
      confidence.py
      candidate_selection.py
      utility.py

    language/
      detection.py
      aliases.py
      normalization.py
      localization.py

    telemetry/
      events.py
      metrics.py
      audit.py

  learning/
    features.py
    datasets.py
    calibration.py
    strategy_selection.py
    retry_prediction.py
    evaluation.py

tests/
  agentic/
  learning/
  bilingual/

docs/
  agentic-ocr/

Reuse existing modules through adapters.

Do not create empty modules or placeholder implementations.

Keep the implementation proportional to actual responsibilities.

---

# 9. LANGGRAPH STATE MACHINE

Implement a typed LangGraph StateGraph.

The logical workflow must include:

START
-> initialize
-> observe
-> diagnose
-> capability_reflection
-> memory_reflection
-> plan
-> execute
-> evaluate
-> conditional_route

Possible conditional routes:

- adapt
- accept
- human_review
- incomplete
- failed
- cancelled

The adapt route returns to observe with updated state.

The accept route proceeds to controlled finalization.

The human_review route integrates with the existing review system.

Implement explicit graph termination.

Use a versioned state contract.

Use typed node inputs and outputs.

Use safe state reducers.

Do not accumulate duplicate results across retries.

Use deterministic routing functions where possible.

Ensure that graph checkpoints cannot create duplicate side effects.

Implement safe resume following interruption.

Avoid retaining database sessions across long-running human review.

Document the lifecycle of graph state.

---

# 10. AGENT STATE CONTRACTS

Design Pydantic models or equivalent compatible typed state.

## DocumentAgentState

- run_id
- tenant_id
- document_id
- version_id
- pipeline_version
- policy_version
- graph_version
- language
- language_status
- document_type
- document_type_candidates
- total_pages
- page_states
- processing_mode
- execution_status
- active_node
- iteration_count
- action_count
- remaining_budget
- capability_snapshot
- reflection_history
- best_result_reference
- unresolved_fields
- stop_reason
- started_at
- updated_at

## PageObservation

- page_index
- page_type
- native_text_quality
- language_candidates
- width
- height
- estimated_resolution
- blur_score
- brightness_score
- contrast_score
- noise_score
- skew_angle
- orientation
- perspective_distortion
- text_density
- table_presence
- layout_complexity
- detected_problems

## Capability

- capability_id
- capability_type
- tool_name
- supported_languages
- supported_document_types
- supported_input_types
- availability
- required_models
- required_device
- estimated_memory
- estimated_latency
- limitations
- failure_modes

## ReflectionRecord

- iteration
- target_page
- target_field
- observation_codes
- diagnosis_codes
- attempted_action
- action_fingerprint
- execution_status
- previous_quality
- resulting_quality
- improvement
- unresolved_problems
- recommended_alternatives
- duration_ms

## ActionPlan

- action_id
- action_type
- target_page
- target_field
- reason_codes
- expected_quality_gain
- estimated_cost
- estimated_latency
- estimated_memory
- parameters
- preconditions
- policy_version

## FieldCandidate

- field_name
- protected_value_reference
- source_page
- original_bbox
- transformed_bbox
- source_engine
- extraction_method
- source_language
- raw_engine_score
- calibrated_score_if_available
- validation_status
- validation_codes
- evidence_reference
- candidate_rank

## FinalDecision

- status
- resolved_field_count
- unresolved_field_count
- recovered_field_count
- critical_failure_codes
- review_required
- stop_reason
- selected_result_reference

Use references to protected data for serialized agent state.

Never persist unrestricted raw document content in graph memory.

---

# 11. OBSERVE NODE

Implement document and page observations.

Support:

- Digital PDF.
- Scanned PDF.
- Hybrid PDF.
- JPEG.
- PNG.
- Multipage documents.
- Mixed-language pages.
- Mixed-document files.

Inspect:

- Document size.
- Page dimensions.
- Reliable native text availability.
- Language.
- Document classification.
- OCR model availability.
- CPU availability.
- GPU availability.
- Remaining processing budget.

Reuse existing image preprocessing and inspection functions.

Implement measurable image quality assessment where missing.

Do not assume image metadata DPI is always accurate.

Normalize resolution-sensitive metrics appropriately.

Avoid expensive inference during simple observations.

---

# 12. LANGUAGE INTELLIGENCE

Implement bilingual document processing.

Supported language codes:

- id
- en
- mixed
- unknown

Perform language identification at document, page, and optionally
region level.

Use:

1. Reliable native PDF text.
2. Initial OCR text when necessary.
3. Language-specific document keywords.
4. Locally available language identification models if justified.
5. Document schema information.

Do not require language identification before initial OCR when
text is unavailable.

Avoid circular dependencies.

Short labels, personal names, identifiers, and numerical strings
must not force an unreliable language prediction.

Support mixed-language documents such as:

- Indonesian financial statements containing English terms.
- Bilingual certificates.
- English contracts with Indonesian attachments.
- Indonesian invoices with English product descriptions.
- Bilingual insurance policies.
- Export and import documents.

Inspect existing OCR model language coverage.

Verify recognition dictionaries and available character support.

Do not assume an OCR engine supports a language solely because
it recognizes Latin characters.

Benchmark Indonesian and English separately.

---

# 13. CANONICAL BILINGUAL SCHEMA

Implement or extend the existing canonical document representation.

Map equivalent labels into stable canonical fields.

Examples:

Nama Lengkap / Full Name -> full_name

Tanggal Lahir / Date of Birth / DOB -> date_of_birth

Tempat Lahir / Place of Birth -> place_of_birth

Alamat / Address -> address

Kewarganegaraan / Nationality -> nationality

Nomor Dokumen / Document Number -> document_number

Tanggal Terbit / Issue Date -> issue_date

Masa Berlaku / Expiry Date -> expiry_date

Nomor Rekening / Account Number -> account_number

Nama Perusahaan / Company Name -> company_name

Nomor Sertifikat / Certificate Number -> certificate_number

Nomor Polis / Policy Number -> policy_number

Jumlah / Amount -> amount

Mata Uang / Currency -> currency

Use versioned alias dictionaries.

Support abbreviations and controlled fuzzy matching.

Preserve distinctions between semantically different fields.

Do not map NIK to passport number.

Do not collapse different tax identifiers into one field without
retaining the identifier type.

Retain original labels, original values, normalized values,
source language, and source evidence through protected storage.

---

# 14. BILINGUAL NORMALIZATION

Support Indonesian and English normalization rules.

## Dates

Examples:

17 Agustus 2026 -> 2026-08-17
August 17, 2026 -> 2026-08-17
17 August 2026 -> 2026-08-17
15 Desember 2026 -> 2026-12-15

Handle ambiguous formats carefully.

03/04/2026 must not be normalized automatically when the source
locale and context are insufficient.

## Currency and numeric values

Examples:

Rp1.500.000,00 -> 1500000.00
IDR 1,500,000.00 -> 1500000.00
USD 1,250.50 -> 1250.50

Use Decimal for financial calculations.

Preserve currency codes.

Preserve negative amounts, parentheses, and applicable separators.

Never convert identifiers into numeric values when leading zeros
may be significant.

## Text

Preserve:

- Personal names.
- Company names.
- Addresses.
- Identification numbers.
- Original language content.
- Legally meaningful wording.

Do not automatically translate original document values.

The objective is multilingual extraction and normalization.

---

# 15. CAPABILITY REFLECTION

Implement Capability Reflection inspired by OCR-Agent.

Purpose:

Ensure the agent selects correction actions that are feasible
under current system capabilities.

At every decision cycle:

1. Diagnose the current extraction failure.
2. Generate candidate corrective actions.
3. Query the capability registry.
4. Check tool availability.
5. Check model availability.
6. Check language compatibility.
7. Check document compatibility.
8. Check remaining resource budgets.
9. Remove infeasible or prohibited actions.
10. Rank remaining actions.

Implement a capability registry.

Example capabilities:

- native_pdf_extraction
- image_deskew
- perspective_correction
- contrast_enhancement
- noise_reduction
- image_rotation
- high_dpi_rendering
- ppocrv5_mobile
- ppocrv6_small
- ppocrv6_medium
- region_ocr
- table_extraction
- local_visual_reader
- schema_validation
- human_review

An unavailable model must never be selected.

A disabled tool must never be executed.

An unsupported language must never be silently marked as supported.

A tool requiring unavailable resources must be excluded.

Implement a safe alternative when no feasible tool exists.

Record structured reason codes explaining excluded actions.

Do not persist private chain-of-thought.

---

# 16. MEMORY REFLECTION

Implement Memory Reflection inspired by OCR-Agent.

The agent must retain safe information about previous iterations.

For every attempted action, record:

- Target field.
- Target page.
- Action type.
- Processing variant.
- Input revision.
- Failure category.
- Quality before.
- Quality after.
- Improvement.
- Execution duration.
- Resource usage where available.

Use the history to:

- Prevent identical ineffective actions.
- Avoid repeated preprocessing without meaningful input changes.
- Avoid retrying unavailable models.
- Preserve previously successful fields.
- Identify strategies that introduced regressions.
- Select realistic alternatives.
- Detect refinement stagnation.

Implement deterministic action fingerprints.

The fingerprint should include:

- Non-sensitive document scope.
- Page index.
- Target field.
- Action.
- Tool version.
- Input variant.
- Relevant parameters.

Distinguish transient infrastructure errors from ineffective
processing strategies.

Do not permanently exclude a tool solely because of one transient
infrastructure failure.

Implement bounded reflection memory.

Keep reflection history within resource limits.

Use structured observations and decision summaries.

Never require model-generated private reasoning to be stored.

---

# 17. MEMORY ARCHITECTURE

Implement four logical memory categories.

## Working Memory

Scope:
Current decision cycle.

Storage:
Transient runtime state.

Purpose:
Current observations and candidate actions.

## Reflection Memory

Scope:
Current document processing run.

Storage:
Protected graph state or checkpoint.

Purpose:
Previous attempts, failures, improvements, and unresolved issues.

## Historical Memory

Scope:
Authorized tenant-specific historical processing.

Storage:
PostgreSQL.

Purpose:
Aggregated strategy effectiveness, verified outcomes, latency,
recovery rates, and failure statistics.

## Learned Policy

Scope:
Versioned deployment.

Storage:
Existing model registry or compatible protected artifacts.

Purpose:
Approved thresholds, calibration models, routing models, and
retry prediction models.

Do not implement semantic retrieval or vector databases.

Use structured SQL and aggregated statistics where required.

Do not leak historical information between tenants.

---

# 18. DECISION ENGINE

Implement two policy interfaces.

## DeterministicPolicy

Mandatory initial implementation.

Use:

- Business rules.
- Image quality.
- Language.
- Document type.
- Known field requirements.
- Previous failures.
- Cost estimates.
- Remaining budgets.
- Capability availability.

## LearnedPolicy

Optional until sufficient verified data exists.

Use:

- Confidence calibration.
- Expected strategy effectiveness.
- Error probability.
- Predicted latency.
- Predicted recovery benefit.

The deterministic policy must remain available as a fallback.

The learned policy must never bypass hard security or business
validation requirements.

Implement a configurable action utility function.

Conceptually:

utility =
    quality_weight * expected_quality_gain
    - latency_weight * normalized_latency
    - compute_weight * normalized_compute_cost
    - risk_weight * estimated_risk

Normalize components.

Document all feature definitions.

Treat manually chosen weights as initial heuristics.

Do not fabricate predictions when trained models are unavailable.

Use conservative deterministic priorities until calibration is
supported by verified benchmark data.

---

# 19. SPECIALIZED TOOLS

Implement typed adapters around existing repository capabilities.

Required logical tools:

- InspectDocumentTool
- InspectPageTool
- DetectLanguageTool
- AssessImageQualityTool
- ExtractNativeTextTool
- DeskewTool
- PerspectiveCorrectionTool
- ContrastEnhancementTool
- DenoisingTool
- RenderPageTool
- PrimaryOCRTool
- AlternativeOCRTool
- RegionOCRTool
- TableExtractionTool
- ClassifyDocumentTool
- ExtractFieldsTool
- ValidateFieldsTool
- CompareCandidatesTool
- LocalVisualReaderTool
- RequestHumanReviewTool

Each tool must define:

- Name.
- Input contract.
- Output contract.
- Preconditions.
- Supported languages.
- Supported document types.
- Resource requirements.
- Timeout.
- Failure behavior.
- Idempotency characteristics.

Reuse existing implementations.

Do not create separate OCR engines when existing implementations
can be wrapped safely.

---

# 20. ADAPTIVE OCR PROCESSING

Implement appropriate routing behavior.

## Reliable digital PDF

- Validate text layer.
- Prefer native text extraction.
- Avoid unnecessary OCR.
- Reprocess only problematic regions when justified.

## Scanned document

- Inspect image quality.
- Select appropriate preprocessing.
- Run available OCR.
- Evaluate extraction.
- Recover unresolved fields.

## Mixed digital and scanned PDF

- Route independently per page.
- Preserve page ordering.
- Preserve document identity.
- Avoid OCR on reliable native text pages.

## Complex tables

- Preserve table structure.
- Preserve row and column relationships.
- Use available table tools when justified.
- Validate missing or merged cells.
- Avoid incorrect association of individuals.

## Difficult visual documents

- Attempt low-cost deterministic recovery first.
- Use an approved local VLM only when available and justified.
- Preserve evidence references.
- Escalate unresolved ambiguity to human review.

---

# 21. FIELD-LEVEL RECOVERY

Implement targeted correction instead of repeatedly reprocessing
entire documents.

Example:

A KTP has valid fields except a 15-digit NIK.

The system should:

1. Preserve all correct fields.
2. Diagnose the NIK length failure.
3. Locate the original source region.
4. Verify the region is available.
5. Select a feasible processing variant.
6. Crop the appropriate region.
7. Apply conditional preprocessing.
8. Execute region OCR.
9. Compare new and existing candidates.
10. Validate format and cross-field consistency.
11. Check visual evidence.
12. Accept only supported values.
13. Escalate unresolved conflicts.

Never invent missing digits.

Never infer an identifier solely from another field.

Never modify an identifier merely to satisfy a validation rule.

Preserve provenance and bounding box transformations.

---

# 22. DOCUMENT-SPECIFIC REQUIREMENTS

Prioritize existing supported document types.

Indonesian examples:

- KTP.
- Kartu Keluarga.
- NPWP.
- Sertifikat.
- Polis asuransi.
- Dokumen standar pelayanan.

English and bilingual extension candidates:

- Passport.
- Invoice.
- Bank statement.
- Insurance policy.
- Certificate.
- Financial statement.
- Purchase order.
- Export documentation.
- Import documentation.
- Commercial invoice.
- Packing list.
- Bill of lading.
- Bilingual agreements.

Do not claim full support for an additional document type unless
its schema, extraction rules, validation, fixtures, and tests exist.

Use a schema registry to enable incremental document type support.

For unsupported document types:

- Preserve valid extracted information.
- Preserve document and page identity.
- Use generic supported extraction.
- Return an explicit classification status.
- Escalate when required.

---

# 23. EVALUATION AND QUALITY SCORING

Evaluate processing results using independent quality signals.

Include, where applicable:

- OCR recognition confidence.
- Required field completeness.
- Format validation.
- Cross-field consistency.
- Evidence availability.
- Candidate agreement.
- Table structure integrity.
- Language compatibility.
- Extraction stability.
- Document classification confidence.

Implement transparent versioned scoring.

Do not treat raw OCR confidence as calibrated probability.

Do not treat an LLM-generated confidence value as probability.

Do not compare uncalibrated engine scores directly.

Use hard acceptance gates.

A result must not be automatically accepted when:

- A critical required field is unresolved.
- Critical supporting evidence is missing.
- A critical identifier is unsupported by the image.
- Conflicting candidates remain unresolved.
- Required business validation failed.
- Relationships between table rows are uncertain.
- The document type is unsupported by the acceptance policy.

Implement best-result preservation.

Later iterations must not automatically override earlier results.

Track both improvement and regression.

---

# 24. DYNAMIC ITERATION AND STOPPING

Adapt the paper's fixed iterative refinement into a bounded,
dynamic production workflow.

Provide configurable initial development defaults.

AGENTIC_OCR_ENABLED=false
AGENTIC_OCR_MODE=shadow
AGENT_MAX_REFINEMENT_ROUNDS=3
AGENT_MAX_ACTIONS_PER_PAGE=12
AGENT_MAX_REGION_RETRIES_PER_FIELD=2
AGENT_MAX_NO_IMPROVEMENT_ROUNDS=2
AGENT_MAX_ALTERNATIVE_OCR_RUNS=1
AGENT_PAGE_TIMEOUT_SECONDS=60
AGENT_LOCAL_VLM_ENABLED=false
AGENT_LEARNED_POLICY_ENABLED=false

Reconcile with actual existing settings.

Use the initial three-round refinement configuration to support
research comparison.

Implement early stopping.

Stop when:

- Required acceptance criteria are met.
- Remaining fields require human intervention.
- No feasible corrective action exists.
- The same action would be repeated unnecessarily.
- Quality improvement has stagnated.
- The refinement budget is exhausted.
- Processing time is exhausted.
- Memory policy prevents safe execution.
- Job cancellation is requested.

Distinguish tool executions from reflection rounds.

Implement document-level, page-level, and field-level budgets.

An exhausted budget must never convert an invalid result into an
accepted result.

---

# 25. LOCAL VLM INTEGRATION

Support an optional local visual model adapter.

Inspect existing model registry, local inference integrations,
licenses, and hardware requirements.

Potential evaluation candidates may include locally available
versions of:

- PaddleOCR-VL.
- Qwen vision-language models.
- Other repository-approved document understanding models.

Do not install or download models automatically.

Do not assume any model fits the available hardware.

Do not require a VLM for the primary pipeline.

Use local visual inference selectively for:

- Difficult regions.
- Ambiguous field labels.
- Complex document layouts.
- Visual verification.
- Bilingual extraction assistance.

Validate model-generated structured outputs through typed schemas.

Require source evidence.

Reject unsupported or hallucinated values.

Support:

- CPU-only runtime.
- RTX 3050 4 GB development environment.
- Enterprise GPU server environments.

Implement resource-aware model selection.

Prevent uncontrolled simultaneous model loading.

---

# 26. AUTOML AND CONTINUOUS IMPROVEMENT

Inspect existing app/ml_loop.py carefully.

The existing AutoML workflow includes threshold optimization and
candidate deployment mechanisms.

Preserve those capabilities.

Extend them incrementally.

Do not represent threshold optimization as OCR neural network
retraining.

Implement separate learning objectives.

## Objective A: Confidence Calibration

Predict the probability of field correctness using verified labels.

Compare applicable models:

- Logistic regression.
- Isotonic regression.
- Other justified calibration methods.

Evaluate:

- Brier score.
- Expected Calibration Error.
- Reliability diagram.
- Error rate by confidence bucket.

## Objective B: OCR Strategy Selection

Predict which OCR or preprocessing strategy is suitable for a
document or page.

Candidate features:

- Document type.
- Language.
- Blur.
- Contrast.
- Brightness.
- Skew.
- Resolution.
- Text density.
- Layout complexity.
- Native text quality.
- Table presence.
- Historical strategy performance.

Compare appropriate candidate algorithms when sufficient labelled
data exists:

- Logistic regression.
- Random Forest.
- CatBoost.
- LightGBM.

Use a simple baseline first.

## Objective C: Retry Benefit Prediction

Predict whether a corrective action is likely to recover an
incorrect or missing field.

Possible targets:

- Successful recovery.
- No improvement.
- Regression.
- Processing cost.
- Additional latency.

## Objective D: Human Review Risk

Estimate the probability that a document or field requires human
correction.

Do not permit ML risk prediction to bypass hard validation gates.

## Objective E: Hyperparameter Optimization

Use Optuna or an equivalent approved offline optimizer when
justified.

Optimize:

- Review thresholds.
- Image quality thresholds.
- Routing thresholds.
- Retry policies.
- Preprocessing configurations.
- Model selection parameters.

Use strict development, validation, and held-out test separation.

Run training offline.

Do not automatically activate a new policy.

If data is insufficient, implement the data collection and
evaluation infrastructure and clearly mark training as pending.

Never fabricate successful training.

---

# 27. TRAINING DATA DESIGN

Collect privacy-safe structured training information.

Potential features:

- Tenant-scoped protected document identifier.
- Source document group identifier.
- Document type.
- Language.
- Image quality metrics.
- OCR engine.
- OCR model version.
- Preprocessing strategy.
- Action sequence.
- Previous quality.
- Final quality.
- Processing latency.
- Field type.
- Validation result.
- Human correction indicator.
- Verified correctness label.
- Recovery success.
- Regression indicator.

Never expose original private values in unrestricted datasets.

Preserve source-document grouping.

Keep image variants originating from the same physical document
in the same data split.

Prevent label leakage.

Prevent future information from appearing in runtime features.

Do not treat unreviewed automatically accepted documents as
verified correct ground truth.

Account for human-review selection bias.

Use representative authorized audit samples where possible.

Learning from historical routing decisions requires care.

Do not assume an unexecuted strategy would have performed worse.

Use paired offline evaluations on labelled documents to compare
candidate actions whenever possible.

Maintain dataset and feature schema versions.

---

# 28. MODEL GOVERNANCE

Implement or extend the following lifecycle:

Verified Human Feedback
-> Protected Dataset
-> Offline Training
-> Candidate Policy
-> Validation
-> Golden Dataset Evaluation
-> Shadow Evaluation
-> Approval
-> Controlled Activation
-> Monitoring
-> Rollback

Reuse existing registry and deployment functionality.

Inspect the existing _simulate_document_shadow implementation.

It currently compares threshold-driven decisions using available
extraction results.

Distinguish:

- Simulated threshold shadow evaluation.
- Real alternative OCR execution.
- True alternative policy evaluation.

Do not claim alternative OCR accuracy from a threshold simulation.

Implement genuine paired execution when authorized resources and
test data permit.

Preserve the live policy during shadow execution.

Do not allow experimental results to overwrite production output.

Version:

- OCR engine.
- Model artifacts.
- Calibration model.
- Decision policy.
- Schema.
- Agent graph.
- Training dataset.
- Benchmark dataset.

---

# 29. HUMAN-IN-THE-LOOP

Integrate with existing review functionality.

Reviewers must be able to inspect:

- Original authorized document evidence.
- Extracted value.
- Normalized value.
- Field location.
- Validation failures.
- Alternative candidates where authorized.
- Safe agent action summaries.
- Recovery attempts.
- Reasons for escalation.

Support:

- Accept.
- Correct.
- Reject.
- Mark unreadable.
- Request a better document.
- Confirm classification.
- Confirm field relationships.

Preserve reviewer identity and review timestamps.

Distinguish human-entered values from OCR-extracted values.

Preserve correction history.

Do not overwrite original evidence.

Use verified reviewer actions to produce controlled learning labels.

---

# 30. DATABASE DESIGN

Inspect existing PostgreSQL schemas before introducing tables.

Possible additional entities:

- agent_runs
- agent_steps
- agent_reflections
- agent_policy_versions
- processing_strategy_metrics
- learning_feature_snapshots
- verified_outcomes
- calibration_versions

Reuse existing entities whenever suitable.

Implement only the necessary schema extensions.

Requirements:

- Forward-only Alembic migrations.
- Tenant-scoped access.
- Foreign key integrity.
- Appropriate indexes.
- Idempotency constraints.
- Pipeline version consistency.
- Safe retention policy.
- Protected sensitive references.
- No unrestricted raw OCR text in telemetry tables.

Avoid duplicating graph state and business records unnecessarily.

Design checkpoint persistence with explicit privacy restrictions.

Ensure one document run cannot access another tenant's state.

---

# 31. API DESIGN

Preserve existing API response conventions.

Add agent observability APIs where necessary.

Suggested endpoints:

GET /api/v1/documents/{document_id}/agent-runs

GET /api/v1/agent-runs/{run_id}

GET /api/v1/agent-runs/{run_id}/steps

GET /api/v1/agent-runs/{run_id}/metrics

GET /api/v1/agent-capabilities

GET /api/v1/agent-policies

GET /api/v1/learning/strategy-performance

GET /api/v1/learning/calibration

Use existing authentication and authorization dependencies.

Enforce tenant ownership.

Return privacy-safe reason codes.

Do not return raw model prompts or unrestricted OCR contents.

Native HTTP response codes must reflect actual request outcomes.

Separate infrastructure failures, validation failures, and business
review statuses.

Update OpenAPI documentation.

---

# 32. FRONTEND REQUIREMENTS

Extend the existing React and TypeScript frontend.

Preserve existing design conventions.

Provide an Agent Processing section within the document detail
and review experience.

Display:

- Processing status.
- Document type.
- Detected language.
- OCR engine.
- Selected strategy.
- Number of iterations.
- Number of recovered fields.
- Remaining unresolved fields.
- Processing duration.
- Review status.
- Safe action timeline.
- Supporting evidence.

Provide a technical monitoring view where appropriate.

Display aggregated metrics:

- OCR engine distribution.
- Language distribution.
- Recovery success rate.
- Human review rate.
- False acceptance rate when labelled evidence exists.
- Processing latency.
- Strategy effectiveness.
- Policy version.
- Model version.
- Calibration status.

Use Indonesian as the default application interface language.

Keep document language independent from interface language.

Support English document processing without requiring the entire
application interface to switch to English.

Use clear reviewer-facing terminology.

Never display private model reasoning.

---

# 33. BENCHMARK AND RESEARCH EVALUATION

Extend the existing benchmark infrastructure.

Preserve the original baseline.

Implement the following experimental configurations.

E0:
Existing baseline OCR pipeline.

E1:
Baseline with bounded iterative retries.

E2:
Agentic OCR with Capability Reflection only.

E3:
Agentic OCR with Memory Reflection only.

E4:
Agentic OCR with Capability and Memory Reflection.

E5:
E4 with adaptive stopping and field-level recovery.

E6:
E5 with approved learned policy and calibration.

E7:
E6 with optional local visual model.

Use ablation experiments to determine the actual contribution
of each component.

Ensure fair comparisons.

Use identical datasets, hardware, OCR models, preprocessing
budgets where appropriate, concurrency, and evaluation definitions.

Report differences in computational budget explicitly.

Separate:

- Indonesian documents.
- English documents.
- Mixed-language documents.
- Unknown-language documents.

Separate:

- Digital PDFs.
- Clean scans.
- Mobile phone photographs.
- Low-quality scans.
- Rotated documents.
- Complex tables.
- Multipage documents.
- Mixed document packets.

Support sample sizes:

3, 5, 7, 10, 15, 20, 30, 40, 50, 60

Extend to larger datasets when available.

Record total documents, total pages, total labelled fields, and
source-document groups.

Do not treat multiple variants of the same document as independent
original documents.

---

# 34. EVALUATION METRICS

Implement relevant metrics.

## OCR

- Character Error Rate.
- Word Error Rate.
- Text recognition exact match.

Require transcription ground truth for these metrics.

## Field Extraction

- Field exact match.
- Normalized field exact match.
- Precision.
- Recall.
- F1-score.
- Critical field accuracy.
- Required field completeness.
- Document-level exact match.

## Structure

- Table cell accuracy.
- Row association accuracy.
- Member-to-identifier relationship accuracy.
- Bounding box IoU when labelled coordinates exist.
- TEDS when compatible table ground truth exists.

## Agentic Behavior

- Average refinement rounds.
- Actions per document.
- Early stopping rate.
- Successful recovery rate.
- Regression rate.
- Repeated ineffective action rate.
- Unsupported action prevention rate.
- Human escalation rate.

## Business Risk

- False acceptance rate.
- False rejection rate.
- Automated acceptance coverage.
- Human review workload.
- Critical field error rate.

## Performance

- Cold start latency.
- Warm inference latency.
- p50 latency.
- p95 latency.
- p99 latency.
- Pages per second.
- Documents per minute.
- CPU utilization.
- Peak RAM.
- GPU utilization.
- Peak VRAM.
- Model loading time.
- Total processing time.

Document all metric formulas and denominators.

Report accuracy together with automation coverage.

Provide paired baseline comparisons.

Report uncertainty or confidence intervals where statistically
appropriate.

Never invent unavailable measurements.

---

# 35. TESTING REQUIREMENTS

Implement automated unit, integration, and regression tests.

Required test scenarios:

1. Reliable digital PDF bypasses unnecessary OCR.
2. Scanned document invokes OCR.
3. Indonesian document language recognition.
4. English document language recognition.
5. Mixed-language document processing.
6. Unknown language fallback.
7. Indonesian date normalization.
8. English date normalization.
9. Ambiguous dates trigger uncertainty.
10. Indonesian financial number parsing.
11. English financial number parsing.
12. Identifiers preserve leading zeros.
13. Invalid NIK triggers targeted recovery.
14. Missing NIK digits are never fabricated.
15. KK member relationships remain correct.
16. Low contrast triggers suitable processing.
17. Repeated ineffective actions are prevented.
18. Unavailable capabilities are filtered.
19. Missing OCR model produces safe fallback.
20. GPU failure produces controlled fallback.
21. Conflicting candidates trigger human review.
22. Best previous result remains preserved.
23. Critical validation failures prevent acceptance.
24. Timeout respects processing budgets.
25. Cancellation terminates processing.
26. Interrupted processing resumes safely.
27. Duplicate execution does not duplicate publication.
28. Disabled agent preserves baseline behavior.
29. Tenant isolation is enforced.
30. Logs do not expose sensitive document data.
31. Graph checkpoints do not expose raw sensitive data.
32. Document-embedded instructions cannot control tools.
33. Missing local VLM does not break normal processing.
34. Human corrections create valid training labels.
35. Training and evaluation splits remain isolated.
36. Shadow evaluation cannot overwrite live results.
37. Unapproved trained policies cannot activate automatically.
38. Rollback restores previous policy behavior.
39. Graph termination is guaranteed within configured budgets.
40. Field coordinates remain valid after transformations.

Use synthetic test fixtures.

Mock expensive dependencies in unit tests.

Separately identify real integration tests.

Run existing regression tests where supported.

Run frontend build after frontend modifications.

Report actual test outcomes.

---

# 36. FEATURE FLAGS AND ROLLOUT

Support:

OFF
SHADOW
ASSISTED
ACTIVE

OFF:

Existing pipeline runs unchanged.

SHADOW:

Agent processing is evaluated without changing published baseline
results.

ASSISTED:

Agent provides recovery suggestions and evidence to human reviewers.

ACTIVE:

Approved agent decisions influence final processing under configured
validation policies.

Default to OFF until verified.

Preserve a configuration-based rollback path.

Do not automatically activate a learned policy.

---

# 37. ENGINEERING ROADMAP

Execute in the following order.

Phase 0:
Repository audit and baseline verification.

Phase 1:
LangGraph integration, typed state, workflow contracts, and
feature flags.

Phase 2:
Observation, language detection, capability registry, and
deterministic planning.

Phase 3:
Capability Reflection and Memory Reflection.

Phase 4:
Adaptive OCR tools, targeted recovery, evidence preservation,
and dynamic stopping.

Phase 5:
Bilingual extraction, normalization, and schema validation.

Phase 6:
Human review integration, protected persistence, API, and
observability.

Phase 7:
Benchmark extension and ablation experiments.

Phase 8:
Verified feedback infrastructure and confidence calibration.

Phase 9:
Offline strategy selection and retry prediction when sufficient
data exists.

Phase 10:
Optional local visual model evaluation.

Phase 11:
Frontend integration, documentation, and final regression testing.

Complete all feasible work.

Do not stop after each phase to request routine approval.

If hardware, credentials, model files, or datasets are unavailable,
continue independent implementation and clearly identify remaining
verification limitations.

Do not introduce fake model outputs to simulate completed
production functionality.

---

# 38. DOCUMENTATION DELIVERABLES

Create documentation in Indonesian.

Suggested documentation:

docs/agentic-ocr/README.md

docs/agentic-ocr/research-analysis.md

docs/agentic-ocr/current-state-assessment.md

docs/agentic-ocr/high-level-design.md

docs/agentic-ocr/low-level-design.md

docs/agentic-ocr/langgraph-workflow.md

docs/agentic-ocr/capability-reflection.md

docs/agentic-ocr/memory-reflection.md

docs/agentic-ocr/bilingual-processing.md

docs/agentic-ocr/decision-policy.md

docs/agentic-ocr/database-design.md

docs/agentic-ocr/api-contract.md

docs/agentic-ocr/automl-design.md

docs/agentic-ocr/model-governance.md

docs/agentic-ocr/benchmark-methodology.md

docs/agentic-ocr/security.md

docs/agentic-ocr/deployment.md

docs/agentic-ocr/rollback.md

docs/agentic-ocr/testing-report.md

Include:

- Research interpretation.
- Architecture Decision Records.
- High-Level Design.
- Low-Level Design.
- Component diagrams.
- LangGraph state diagram.
- Sequence diagrams.
- Entity Relationship Diagram.
- Processing examples.
- Human feedback lifecycle.
- Training data lifecycle.
- Deployment architecture.
- Hardware profiles.
- Resource budget explanations.
- Failure handling.
- Benchmark methodology.
- Limitations.
- Requirements traceability.

Use Mermaid diagrams where appropriate.

Update existing documentation to remain consistent.

Clearly distinguish implemented, tested, experimental, planned,
and unavailable functionality.

---

# 39. DEFINITION OF DONE

The implementation is complete when:

- The baseline pipeline remains operational.
- LangGraph orchestration is integrated or any concrete dependency
  blocker is documented with a compatible fallback.
- Capability Reflection filters infeasible actions.
- Memory Reflection prevents ineffective repetition.
- Agent decisions adapt to actual observations.
- Indonesian documents are supported and tested.
- English documents are supported and tested.
- Mixed-language documents are supported and tested.
- Image processing is conditional.
- Targeted field recovery works.
- Stronger existing results are preserved.
- Critical identifiers are never fabricated.
- Processing budgets are enforced.
- Human review integration remains functional.
- Agent memory is privacy-safe.
- Existing security policies remain active.
- Offline operation is preserved.
- Verified feedback can support controlled learning.
- Baseline comparison tooling exists.
- Ablation experiment tooling exists.
- Regression tests have been executed where supported.
- Documentation reflects actual implementation.
- No benchmark values have been fabricated.

Do not declare production readiness without actual validation.

---

# 40. FINAL RESPONSE FORMAT

Provide the final report in Indonesian.

Include:

1. Executive summary.
2. Repository audit findings.
3. Architecture decisions and rationale.
4. Research concepts implemented.
5. Differences from the OCR-Agent paper.
6. LangGraph workflow.
7. Capability Reflection implementation.
8. Memory Reflection implementation.
9. Bilingual processing implementation.
10. AutoML and feedback implementation.
11. Files created.
12. Files modified.
13. Database migrations.
14. Dependency changes.
15. Configuration changes.
16. API changes.
17. Frontend changes.
18. Tests executed and actual results.
19. Benchmark results when measured.
20. Security and privacy verification.
21. Remaining limitations.
22. Hardware requirements.
23. Commands to enable and disable Agentic OCR.
24. Rollback instructions.
25. Recommended next priorities.

Do not commit or push code.

Do not deploy.

Do not modify the user's running production services.

Begin by inspecting the repository and establishing the current
baseline, then proceed with implementation.