# MASTER IMPLEMENTATION PROMPT

## Universal On-Premise Intelligent Document Processing Platform

### 1. Role and responsibilities

Act as a Principal AI Engineer, Machine Learning Research Engineer, Data Engineer, Software Architect, Backend Engineer, MLOps Engineer, and Quality Assurance Engineer.

Your responsibility is to design, implement, test, evaluate, and document a robust, scalable, production-oriented Intelligent Document Processing platform.

Use all relevant available agent skills, MCP tools, research capabilities, and development workflows.

Do not build a superficial prototype or an application that only wraps an OCR model.

### 2. Project background

This project is intended for an enterprise document digitization and intelligent data extraction use case for Eximbank/Kemenkeu Indonesia.

The organization manages large volumes of physical documents that have been scanned and converted into digital files.

The incoming documents may contain structured, semi-structured, and unstructured information.

The document types, layouts, page counts, and image quality cannot always be determined in advance.

Possible documents include:

- KTP, KK, NPWP, passports, and identity documents.
- Tax forms and taxation documents.
- Corporate registration and legal documents.
- Certificates and diplomas.
- Financial statements and bank statements.
- Commercial invoices and packing lists.
- Export and import documents.
- Contracts and agreements.
- Official correspondence and internal memoranda.
- Historical documents.
- Handwritten and printed documents.
- Complex tables, charts, and mathematical formulas.
- Previously unseen document types.
- Multi-page PDFs containing multiple document types.

The platform must generalize beyond these examples.

### 3. Project objectives

Build a universal document intelligence system capable of:

1. Accepting heterogeneous scanned and digital documents.
2. Automatically assessing document quality.
3. Detecting orientation and correcting geometric distortions.
4. Recognizing document types.
5. Detecting boundaries between different documents within a single PDF.
6. Reading and reconstructing document content.
7. Understanding document layout and reading order.
8. Extracting key-value pairs, entities, tables, and sections.
9. Handling previously unseen document types.
10. Generating validated machine-readable outputs.
11. Preserving source evidence and document provenance.
12. Supporting human review and correction.
13. Processing documents asynchronously and in batches.
14. Running entirely within an on-premise environment.
15. Measuring model accuracy, latency, throughput, and computational efficiency.

### 4. Scope restrictions

This is an Intelligent Document Processing project.

Do not implement:

- Chatbot.
- Conversational AI.
- Retrieval-Augmented Generation.
- Embedding pipelines.
- Vector databases.
- Semantic retrieval.
- Agentic RAG.
- External commercial LLM APIs for confidential document processing.

LLMs and VLMs are used exclusively for document classification, visual understanding, information extraction, normalization, and validation assistance.

All document inference must run locally.

Ordinary SQL filtering, metadata search, and PostgreSQL full-text search may be implemented when useful.

### 5. Existing repository assessment

Before implementing anything:

- Inspect the entire existing repository.
- Identify existing models, dependencies, services, configurations, and architecture.
- Identify implemented, incomplete, duplicated, and broken functionality.
- Review existing documentation, benchmark datasets, research papers, and SDD files.
- Identify reusable components.
- Preserve working functionality.
- Do not rewrite the entire repository unnecessarily.
- Do not delete existing datasets, model weights, or configuration files without justification.
- Produce an architecture gap analysis.
- Produce an implementation plan and maintain progress documentation.
- Proceed with implementation rather than stopping after producing a plan.

Create or update:

- `AGENTS.md`
- `CLAUDE.md`
- `docs/architecture/`
- `docs/implementation-plan.md`
- `docs/architecture-gap-analysis.md`
- `docs/architecture-decisions/`
- `docs/research-references.md`
- `docs/model-registry.md`

If previous architecture documentation includes RAG or chatbot components, revise it to reflect the current IDP-only scope.

### 6. AI model selection

Implement a pluggable model architecture rather than tightly coupling the application to a single model.

#### 6.1 Standard OCR

Primary candidates:

- PP-OCRv6.
- PP-OCRv5.

Responsibilities:

- Text detection.
- Text recognition.
- Text localization.
- Multilingual document recognition.
- OCR confidence extraction when available.
- High-throughput document processing.

Evaluate Indonesian and English language recognition explicitly.

#### 6.2 Document preprocessing models

Evaluate and use when appropriate:

- PP-LCNet document orientation classification.
- UVDoc document unwarping.
- Text-line orientation classification.
- OpenCV-based geometric correction.
- Conventional computer vision algorithms for quality assessment.

Do not apply every image enhancement operation indiscriminately.

Preserve the original document.

#### 6.3 Complex document parsing

Primary candidate:

- PaddleOCR-VL-1.6, 0.9B.

Research comparison:

- PaddleOCR-VL-1.5, 0.9B.
- PP-StructureV3.
- Docling.
- MinerU, subject to license and deployment compatibility.

Responsibilities:

- Layout analysis.
- OCR.
- Table structure recognition.
- Reading order reconstruction.
- Chart recognition.
- Formula recognition.
- Seal text recognition.
- Text spotting.
- Complex and distorted document parsing.

Use the official PP-DocLayoutV3 integration when supported.

Do not instantiate duplicate layout engines unnecessarily.

#### 6.4 General-purpose visual understanding

Primary candidate:

- Qwen/Qwen3-VL-4B-Instruct.

Higher-resource candidate:

- Qwen/Qwen3-VL-8B-Instruct.

Responsibilities:

- Document type classification.
- Visual semantic understanding.
- Unknown document recognition.
- Complex field extraction.
- Visual verification.
- Targeted region re-examination.
- Fallback when conventional parsing is insufficient.

Do not run the general-purpose VLM on every document if the lightweight pipeline is sufficient.

#### 6.5 Semantic information extraction

Primary candidate:

- Qwen/Qwen3-4B-Instruct-2507.

Alternative:

- Qwen3-8B or another verified commercially compatible local instruction model.

Responsibilities:

- Semantic document classification.
- Named entity extraction.
- Key-value extraction.
- Business schema extraction.
- Dynamic structured extraction.
- Document section understanding.
- Data normalization.
- Multi-page information reconciliation.

Use constrained JSON generation or schema-guided decoding where supported.

The LLM must not fabricate missing values.

Do not use LLM-generated confidence scores as calibrated probabilities.

#### 6.6 Document processing framework

Use Docling as a candidate for:

- Native PDF extraction.
- Digital document parsing.
- OCR integration.
- TableFormer-based table reconstruction.
- Document serialization.
- Multi-format document conversion.

Build an internal canonical document representation capable of integrating outputs from Docling, PaddleOCR, and other parsing engines.

#### 6.7 Model registry

Each model configuration must record:

- Model identifier.
- Model version and revision.
- Weight checksum.
- Model license.
- Source repository.
- Inference backend.
- Device.
- Precision.
- Quantization.
- Batch size.
- Maximum input resolution.
- Maximum context length.
- Supported capabilities.
- Measured hardware requirements.

Verify exact model IDs, Python APIs, model weights, backend compatibility, and licenses against official documentation.

Do not invent package APIs or assume that every model version is compatible with every runtime.

### 7. Target system architecture

Implement a modular, asynchronous, adaptive multi-model architecture.

The expected processing pipeline is:

```text
Document Sources
    |
Secure Ingestion
    |
Object Storage + Document Metadata
    |
Persistent Job Queue
    |
File Validation and Page Rendering
    |
Page-level Quality Assessment
    |
Adaptive Preprocessing
    |
Adaptive Page Router
    |
    +-- Native PDF / Office --> Docling
    |
    +-- Standard Scan -------> PP-OCRv6
    |
    +-- Complex Scan --------> PaddleOCR-VL
    |
    +-- Fallback -----------> Alternative Parser / VLM
    |
Parsing Quality Gate
    |
Unified Document Representation
    |
Document Classification
    |
Multi-document Boundary Detection
    |
    +-- Known Document --> Schema-based Extraction
    |
    +-- Unknown Document -> Generic Extraction
    |
Qwen3 / Rules / Qwen3-VL
    |
Evidence-grounded Validation
    |
Human Review (when required)
    |
Approved Document Publication
    |
PostgreSQL + Object Storage
    |
JSON / CSV / XLSX / REST API
    |
Document Intelligence Dashboard
```

Security, auditability, observability, model versioning, and monitoring must apply across all stages.

### 8. Robust data processing pipeline

#### Stage 1: Secure document ingestion

Support:

- PDF.
- Multi-page TIFF.
- JPG and JPEG.
- PNG.
- BMP.
- DOCX.
- XLSX.
- CSV, when applicable.

Support single-file and bulk uploads.

Implement:

- MIME type and file signature validation.
- File size limits.
- Page count limits.
- SHA-256 file hashing.
- Duplicate detection.
- Unique document identifiers.
- Idempotency keys.
- Batch identifiers.
- Upload timestamps.
- File integrity checks.
- Corrupted file detection.
- Password-protected PDF detection.
- Malware scanning integration.
- Sandboxed file parsing.
- Resource limits for malformed or decompression-bomb files.

Store original files immutably according to the configured retention policy.

Never silently discard files.

#### Stage 2: Document rendering and page inspection

Process documents at page level rather than assuming an entire PDF has the same characteristics.

For each page:

- Determine whether reliable native text exists.
- Detect image-only scanned pages.
- Detect mixed text-image pages.
- Record dimensions and resolution.
- Record page numbering.
- Generate page previews.
- Detect blank pages.
- Preserve original reading sequence.

Evaluate configurable rendering resolutions such as 150, 200, and 300 DPI.

Use higher-resolution rendering or regional tiling only when justified.

Do not treat upscaling as recovery of missing original information.

#### Stage 3: Image quality assessment

Implement measurable quality indicators, including:

- Blur detection using variance of Laplacian or another validated method.
- Brightness and contrast assessment.
- Noise estimation.
- Skew angle estimation.
- Orientation classification.
- Resolution assessment.
- Perspective distortion detection.
- Occlusion detection where feasible.
- Text density assessment.
- Layout complexity assessment.

Store quality metrics for every page.

Quality thresholds must be configurable and calibrated using benchmark data.

Do not invent universal quality thresholds.

#### Stage 4: Adaptive preprocessing

Apply preprocessing selectively:

- Orientation correction.
- Deskew.
- Perspective transformation.
- Dewarping.
- Denoising.
- Contrast enhancement.
- CLAHE.
- Adaptive thresholding where beneficial.
- Border removal.
- Resolution adjustment.
- Region-of-interest cropping.

Store:

- Original image.
- Processed image.
- Applied transformations.
- Transformation parameters.
- Quality metrics before and after preprocessing.
- Coordinate transformation metadata.

Allow bounding boxes and polygons from processed images to be mapped back to original page coordinates.

Do not overwrite source images.

#### Stage 5: Adaptive model routing

Build a configurable document routing engine.

Routing decisions should consider:

- File format.
- Native text availability and reliability.
- Image quality.
- Layout complexity.
- Table presence.
- Text density.
- Document type when known.
- Available CPU/GPU resources.
- Previous parsing results.
- Historical measured model performance.

Routing strategy:

- Reliable native PDF text: use Docling or native extraction.
- Simple scanned pages: use PP-OCRv6.
- Complex pages with tables, formulas, or non-standard layout: use PaddleOCR-VL.
- Difficult pages or inconsistent outputs: apply targeted reprocessing or an alternative parser.
- Semantic uncertainty: use Qwen3 or Qwen3-VL.
- Unresolved extraction failures: send to human review.

Begin with a correctness-oriented routing strategy. Optimize lightweight routing after benchmark evidence is available.

Log every routing decision with its reason.

Avoid unbounded fallback loops.

#### Stage 6: Unified document representation

Create a canonical representation independent of model vendors.

The representation must preserve:

- Document ID and version.
- Page ID.
- Raw text.
- Normalized text.
- Text blocks.
- Lines and words when available.
- Reading order.
- Bounding boxes and polygons.
- Tables.
- Rows, columns, cells, and merged cells.
- Images, captions, charts, and formulas.
- Seal text where available.
- Model metadata.
- Source coordinates.
- Quality metrics.
- Native confidence scores when available.
- Processing timestamps.
- Provenance information.

Do not flatten the entire document into plain text prematurely.

Preserve a lossless reference to original parsing outputs.

Define a versioned schema using Pydantic.

#### Stage 7: Document classification and splitting

Implement hierarchical, open-set document classification.

The system must not assume every document belongs to a predefined class.

Support:

- Rule-based classification.
- Text-based classification.
- Visual classification.
- Page-level document classification.
- Document boundary detection.
- Multi-document PDF splitting.
- Unknown document handling.
- Provisional document type assignment.

Example taxonomy:

```text
Identity
    KTP
    KK
    NPWP
    Passport

Taxation
    Tax Form
    Tax Assessment
    Tax Invoice

Financial
    Bank Statement
    Financial Report
    Invoice

Legal
    Contract
    Company Registration
    Certificate

Trade
    Bill of Lading
    Packing List
    Letter of Credit

Correspondence
    Official Letter
    Memorandum

Unknown
```

The taxonomy must be extensible through configuration.

Do not force low-confidence documents into known categories.

#### Stage 8: Information extraction

Implement two extraction modes.

Mode A: Known document types.

Use a schema registry containing versioned business schemas.

Example schemas:

- Identity document.
- Family card.
- Tax document.
- Invoice.
- Financial statement.
- Bank statement.
- Certificate.
- Legal agreement.
- Trade document.

Use deterministic field mapping, rules, and spatial matching when sufficient.

Use an LLM only when semantic interpretation is required.

Mode B: Unknown document types.

Use a generic document schema supporting:

- Document title.
- Provisional document type.
- Language.
- Key-value pairs.
- Named entities.
- Organizations.
- Persons.
- Identifiers.
- Dates.
- Addresses.
- Monetary amounts.
- Tables.
- Sections.
- References.
- Source evidence.

Automatically discover candidate fields from explicit document content.

Do not invent business meaning that is not supported by the source.

Store unknown document extraction results as provisional until reviewed or otherwise validated.

#### Stage 9: Long document processing

For long documents:

- Process page-level and section-level units.
- Preserve page order and document boundaries.
- Respect model context limits.
- Avoid truncating content silently.
- Use layout-aware segmentation.
- Preserve complete tables wherever feasible.
- Reconstruct cross-page tables.
- Reconcile repeated headers.
- Resolve duplicated fields.
- Aggregate extracted information deterministically.

This is document segmentation for extraction, not RAG chunking.

#### Stage 10: Evidence-grounded extraction

Every extracted field should contain:

- Field name.
- Raw extracted value.
- Normalized value.
- Data type.
- Field status.
- Source document ID.
- Source page.
- Source text.
- Bounding box or polygon when available.
- Extraction method.
- Model identifier.
- Verification status.

When source coordinates are unavailable, represent that explicitly.

Use actual OCR or model confidence only when the model exposes meaningful confidence.

Any derived confidence score must be documented and calibrated before being used for automated decisions.

Example field representation:

```json
{
  "field_name": "invoice_total",
  "raw_value": "Rp 10.000.000",
  "normalized_value": {
    "amount": "10000000",
    "currency": "IDR"
  },
  "data_type": "money",
  "status": "extracted",
  "source": {
    "page_number": 1,
    "text": "Total: Rp 10.000.000",
    "polygon": [
      [120, 340],
      [400, 340],
      [400, 365],
      [120, 365]
    ]
  },
  "extraction_method": "ocr_and_rule",
  "verification_status": "pending_review"
}
```

Support explicit field statuses:

- Extracted.
- Not present.
- Unreadable.
- Ambiguous.
- Conflicting.
- Requires review.
- Verified.
- Rejected.

Do not fabricate placeholder values, zero amounts, arbitrary dates, or invented strings for unavailable data.

Represent unavailable values using explicit status and schema-compatible absence.

### 9. Validation and quality gates

Implement multiple validation layers.

#### Parsing validation

Check:

- Missing pages.
- Unexpected empty OCR results.
- Text completeness proxies.
- Broken layout structure.
- Invalid reading order.
- Duplicate content.
- Malformed tables.
- Missing cells.
- Inconsistent row and column counts.

#### Schema validation

Use Pydantic for:

- Required fields.
- Data types.
- Date formats.
- Identifier formats.
- Enumerations.
- Nested objects.
- Table structures.
- Cross-field constraints.

#### Business validation

Implement configurable domain-specific rules.

Examples:

- NIK format checking without claiming identity verification.
- Date consistency.
- Certificate issuance and expiry date consistency.
- Invoice subtotal, tax, and total reconciliation.
- Financial statement arithmetic.
- Bank statement balance reconciliation.
- Table row consistency.
- Currency validation.

Use `Decimal` for financial calculations instead of binary floating-point.

#### Evidence verification

Compare extracted values against source text, source image regions, or independent OCR results.

For critical numeric fields, use targeted second-pass verification when necessary.

Do not auto-correct numeric identifiers by guessing.

#### Publication gate

A document may only be marked approved when the relevant quality and validation requirements are satisfied.

Support partial success without marking incomplete documents as fully approved.

Provide human review for ambiguous, unreadable, unsupported, or conflicting fields.

### 10. Reliability and fault tolerance

Implement production-oriented asynchronous processing.

Use RabbitMQ and Celery as initial candidates.

Required capabilities:

- Persistent job state.
- Page-level checkpoints.
- Idempotent workers.
- At-least-once delivery handling.
- Bounded retries.
- Exponential backoff.
- Retryable and permanent error classification.
- Dead-letter queue.
- Worker heartbeat.
- Job timeouts.
- Cancellation.
- Graceful shutdown.
- Resume interrupted processing.
- GPU out-of-memory handling.
- Backpressure.
- Resource-aware scheduling.
- Priority queues.
- Atomic database updates.
- Transactional outbox or equivalent reliable publication mechanism.

A failed page must not cause successful pages to be processed repeatedly.

Use explicit state transitions:

```text
UPLOADED
QUEUED
PREPROCESSING
PARSING
CLASSIFYING
EXTRACTING
VALIDATING
REVIEW_REQUIRED
APPROVED
PARTIAL_SUCCESS
FAILED
CANCELLED
```

Define valid transitions and retry behavior.

Do not rely only on in-memory application state.

### 11. Data architecture

Use a logical Bronze, Silver, and Gold data architecture.

Bronze:

- Original documents.
- Raw file metadata.
- File hashes.
- Original page images.
- Immutable source references.

Silver:

- Preprocessed images.
- Raw OCR results.
- Parsed document representations.
- Layout information.
- Bounding boxes.
- Reconstructed tables.
- Classification results.
- Candidate extracted fields.
- Validation results.

Gold:

- Approved document records.
- Verified structured data.
- Normalized business fields.
- Approved tables.
- Export-ready data.

Use PostgreSQL for metadata, job state, structured records, and JSONB.

Use S3-compatible object storage for documents, images, and larger processing artifacts.

Use relational tables for stable and frequently queried business schemas.

Use JSONB for heterogeneous or previously unknown document types.

Implement database migrations using Alembic.

Include entities such as:

```text
documents
document_versions
document_pages
document_segments
processing_jobs
processing_attempts
page_quality_metrics
parsing_results
document_classifications
schema_registry
extraction_results
extracted_fields
extracted_tables
field_evidence
validation_results
review_tasks
review_history
model_registry
benchmark_runs
benchmark_metrics
audit_logs
```

Implement foreign keys, indexes, versioning, retention policies, and appropriate transaction boundaries.

### 12. Technology stack

Preferred implementation:

```text
Language:
    Python
    TypeScript

Backend:
    FastAPI
    Pydantic
    SQLAlchemy
    Alembic

Frontend:
    Next.js
    Tailwind CSS

Document Processing:
    PaddleOCR
    PaddleOCR-VL
    Docling
    OpenCV
    PDF rendering library

Data Processing:
    Polars
    Pandas when needed
    PyArrow

Storage:
    PostgreSQL
    JSONB
    S3-compatible Object Storage

Asynchronous Processing:
    RabbitMQ
    Celery

Inference:
    Paddle Inference
    PaddlePaddle
    Hugging Face Transformers
    vLLM where supported
    Ollama where supported

Experiment Tracking:
    MLflow

Model Observability:
    Langfuse, self-hosted

Infrastructure Monitoring:
    Prometheus
    Grafana
    OpenTelemetry

Deployment:
    Docker Compose for development
    Kubernetes for production
```

Avoid unnecessary services and dependencies.

Use a modular monolith with separate processing workers initially if that reduces implementation complexity.

Allow independent model-serving deployment when required by scaling or dependency isolation.

### 13. CPU and GPU resource architecture

Separate workloads into CPU and GPU workers.

CPU workers:

- File ingestion.
- File validation.
- PDF rendering.
- Image preprocessing.
- Native text extraction.
- Lightweight OCR where supported.
- Rules and regex.
- Schema validation.
- Database operations.
- Export generation.

GPU workers:

- GPU-accelerated OCR.
- Layout detection.
- Complex table recognition.
- PaddleOCR-VL inference.
- Qwen3-VL inference.
- Local LLM inference.

Implement hardware profiles for:

- CPU-only.
- RTX 3050 4 GB.
- RTX 4070 12 GB.
- RTX 3060 12 GB.
- NVIDIA L4 24 GB.
- NVIDIA L40 48 GB.
- NVIDIA A100.
- NVIDIA H100.

Detect the actual available hardware before selecting the configuration.

Do not assume that all models can be loaded simultaneously.

Implement configurable:

- Model loading and unloading.
- GPU affinity.
- Maximum concurrent jobs.
- Batch size.
- Dynamic batching where supported.
- Image resolution.
- Context length.
- Quantization.
- CPU offloading.
- VRAM limits.
- Queue capacity.

Separate measured hardware performance from estimated capacity projections.

### 14. API contracts

Implement REST APIs for:

```text
POST   /api/v1/documents
POST   /api/v1/documents/batch
GET    /api/v1/documents
GET    /api/v1/documents/{id}
GET    /api/v1/documents/{id}/pages
GET    /api/v1/documents/{id}/classification
GET    /api/v1/documents/{id}/extraction
GET    /api/v1/documents/{id}/validation
POST   /api/v1/documents/{id}/reprocess
POST   /api/v1/documents/{id}/export

GET    /api/v1/jobs
GET    /api/v1/jobs/{id}
POST   /api/v1/jobs/{id}/retry
POST   /api/v1/jobs/{id}/cancel

GET    /api/v1/reviews
GET    /api/v1/reviews/{id}
PATCH  /api/v1/reviews/{id}
POST   /api/v1/reviews/{id}/approve
POST   /api/v1/reviews/{id}/reject

GET    /api/v1/schemas
POST   /api/v1/schemas

GET    /api/v1/models
GET    /api/v1/models/{id}

POST   /api/v1/benchmarks
GET    /api/v1/benchmarks
GET    /api/v1/benchmarks/{id}

GET    /health/live
GET    /health/ready
GET    /metrics
```

Use asynchronous job creation with HTTP 202 when appropriate.

Provide consistent error responses, pagination, authorization, request tracing, and OpenAPI documentation.

### 15. Web application

Build a professional enterprise Document Intelligence Workspace.

Required modules:

- Overview dashboard.
- Drag-and-drop document upload.
- Bulk upload.
- Document library.
- Document classification results.
- Document splitting results.
- Original document viewer.
- Preprocessed image viewer.
- OCR bounding box overlay.
- Layout and table visualization.
- Extracted key-value fields.
- Structured JSON viewer.
- Editable extracted tables.
- Field source highlighting.
- Human review workspace.
- Approve and reject workflow.
- Processing queue.
- Retry and reprocessing controls.
- Data export.
- Schema management.
- Model management.
- Benchmark dashboard.
- Audit history.
- System health and resource monitoring.

The primary review interface must display the original document on the left and extracted information on the right.

Clicking an extracted field should highlight its corresponding source evidence when available.

Provide clear statuses for missing, unreadable, conflicting, and unverified information.

Do not include a chatbot interface.

### 16. Benchmark and research methodology

Create a reproducible evaluation framework.

Use synthetic documents, licensed public datasets, or properly authorized and anonymized samples.

Do not use unauthorized confidential identity or financial data.

Implement the following experiment matrix:

```text
EXP-01: Tesseract + Rules
EXP-02: PP-OCRv5 + Rules
EXP-03: PP-OCRv6 + Rules
EXP-04: Docling + Local LLM
EXP-05: PP-StructureV3 + Local LLM
EXP-06: PaddleOCR-VL-1.5 + Local LLM
EXP-07: PaddleOCR-VL-1.6 + Local LLM
EXP-08: Qwen3-VL Direct Extraction
EXP-09: PaddleOCR-VL + Qwen3-VL Verification
EXP-10: Adaptive Multi-Model Pipeline
```

Optional comparisons:

- MinerU.
- Alternative commercially compatible OCR and VLM models.

For each experiment, document the exact processing steps and ensure comparable output targets.

Compare different model pipelines using identical test samples and ground truth.

#### Dataset design

Create benchmark datasets containing:

- Clean scans.
- Low-resolution scans.
- Blurred images.
- Rotated documents.
- Skewed documents.
- Uneven lighting.
- Perspective distortions.
- Folded and warped documents.
- Complex tables.
- Handwritten content.
- Indonesian and English documents.
- Multi-page documents.
- Mixed-document PDFs.
- Unknown document categories.

Start with approximately 300 independently defined synthetic or authorized base documents across relevant document types.

Generate distortion variants separately and record their relationship to the original document.

Avoid train-test leakage between different variants of the same document.

Keep a separate unknown-document holdout set.

Scale workload tests to:

```text
100 documents
300 documents
1,000 documents
5,000 documents
10,000 documents
100,000 documents
```

Record actual page counts, file sizes, text lengths, and table complexity.

For large-scale load tests, document whether samples are repeated.

Do not treat repeated documents as independent accuracy samples.

#### Accuracy metrics

Measure:

- Character Error Rate.
- Word Error Rate.
- Document Classification Accuracy.
- Macro Precision, Recall, and F1.
- Unknown Document Detection Recall.
- Unknown Document False Acceptance Rate.
- Document Boundary Detection F1.
- Field Exact Match.
- Normalized Field Exact Match.
- Entity Extraction F1.
- Critical Numeric Field Accuracy.
- Extraction Completeness.
- Unsupported Field Rate.
- Schema Validity Rate.
- Source Evidence Accuracy.
- Table TEDS.
- Table TEDS-S where applicable.
- Table Cell Accuracy.
- Reading Order Accuracy.
- Human Review Rate.

Define matching rules for dynamic extraction and unknown document fields.

Report per-document-type metrics and aggregate metrics separately.

#### Performance metrics

Measure:

- End-to-end processing time.
- Per-stage processing time.
- P50, P95, and P99 latency.
- Pages per second.
- Documents per minute.
- Queue waiting time.
- CPU utilization.
- RAM usage.
- GPU utilization.
- Peak and average VRAM.
- Input and output token counts where applicable.
- Tokens per second.
- Cold-start time.
- Model loading time.
- Failure rate.
- Retry rate.
- Partial success rate.
- Concurrent processing capacity.

Run warm-up iterations and repeated measured trials.

Report model configuration, hardware, software versions, precision, resolution, batch size, concurrency, and dataset revision.

Use MLflow to track experiments and store reproducible results.

Do not fabricate benchmark results.

If a model cannot run on the available hardware, record the failure and reason.

### 17. Capacity planning

Based on actual measured benchmarks, estimate:

- Maximum document processing throughput.
- Daily document capacity.
- Storage growth.
- Queue backlog under peak workloads.
- Number of CPU workers.
- Number of GPU workers.
- Required RAM and VRAM.
- Scaling from consumer GPUs to enterprise GPUs.
- Expected operational bottlenecks.

Provide projections for NVIDIA L4, L40, A100, and H100 where relevant.

Distinguish clearly between:

- Measured results.
- Published research results.
- Engineering estimates.
- Untested assumptions.

Do not assume that GPU throughput scales linearly with VRAM, CUDA cores, or theoretical FLOPS.

### 18. Security requirements

The application handles potentially confidential government, financial, and personal information.

Implement:

- Fully local inference.
- Offline model artifact provisioning.
- Outbound network restrictions.
- Authentication and role-based access control.
- Document-level authorization.
- Encryption in transit and at rest.
- Secure secret management.
- Audit trails.
- Document access logging.
- Data retention policies.
- Controlled document deletion.
- Database backup and restore.
- PII masking where appropriate.
- Sanitization of observability data.
- Prompt injection resistance.
- Treat all document text as untrusted data.
- Prevent document contents from invoking tools or system commands.
- Disable unnecessary telemetry.
- Verify model and dependency licenses.

Ensure confidential documents, images, extracted text, prompts, and model outputs are not transmitted to external AI services.

Perform an offline inference acceptance test with outbound internet disabled after required artifacts have been provisioned.

### 19. Testing requirements

Implement:

- Unit tests.
- Integration tests.
- API contract tests.
- End-to-end tests.
- Data validation tests.
- Golden document regression tests.
- Model adapter tests.
- OCR regression tests.
- Table extraction tests.
- Unknown document tests.
- Multi-document splitting tests.
- Security tests.
- Load tests.
- Failure injection tests.

Test scenarios must include:

- Corrupted PDF.
- Duplicate upload.
- Blank page.
- Rotated document.
- Mixed scanned and native pages.
- Multiple document types in one PDF.
- Unreadable field.
- Incorrect numeric extraction.
- Invalid JSON generated by an LLM.
- Unsupported field hallucination.
- GPU out-of-memory.
- Worker termination during processing.
- RabbitMQ interruption.
- Database interruption.
- Object storage interruption.
- Model server timeout.
- Retry exhaustion.
- Document prompt injection.
- Unauthorized document access.

Verify that failures produce explicit statuses rather than silent data loss.

### 20. Repository structure

Use a modular structure and adapt it to the existing repository:

```text
document-intelligence/
├── apps/
│   ├── api/
│   └── web/
├── services/
│   ├── ingestion/
│   ├── rendering/
│   ├── quality_assessment/
│   ├── preprocessing/
│   ├── routing/
│   ├── parsing/
│   ├── classification/
│   ├── document_splitting/
│   ├── extraction/
│   ├── validation/
│   ├── review/
│   ├── storage/
│   └── export/
├── models/
│   ├── adapters/
│   ├── registry/
│   └── configurations/
├── schemas/
│   ├── canonical/
│   ├── known_documents/
│   └── generic/
├── workers/
│   ├── cpu/
│   └── gpu/
├── database/
│   ├── models/
│   └── migrations/
├── benchmarks/
│   ├── datasets/
│   ├── ground_truth/
│   ├── experiments/
│   ├── metrics/
│   └── results/
├── infrastructure/
│   ├── docker/
│   ├── kubernetes/
│   └── monitoring/
├── tests/
├── scripts/
├── docs/
├── reports/
├── AGENTS.md
├── CLAUDE.md
├── README.md
├── pyproject.toml
├── .env.example
└── docker-compose.yml
```

Do not commit confidential datasets, credentials, large model weights, or sensitive benchmark artifacts to Git.

### 21. Documentation and scientific report

Create a complete System Design Document containing:

- Executive summary.
- Functional requirements.
- Non-functional requirements.
- High-Level Design.
- Low-Level Design.
- Model architecture.
- Data processing architecture.
- ERD.
- Sequence diagrams.
- API contracts.
- Deployment architecture.
- Data lineage.
- Security architecture.
- Reliability architecture.
- Architectural Decision Records.
- Implementation roadmap.
- Acceptance criteria.

Create a scientific technical report using LaTeX and export it to PDF.

Suggested research title:

Design and Benchmarking of a Robust On-Premise Adaptive Multi-Model Intelligent Document Processing Architecture for Heterogeneous Scanned Documents

The report must include:

1. Abstract.
2. Introduction.
3. Problem statement.
4. Literature review.
5. Related work.
6. Research methodology.
7. Proposed architecture.
8. Model selection rationale.
9. Dataset construction.
10. Preprocessing methodology.
11. Experimental configurations.
12. Quantitative evaluation.
13. Qualitative evaluation.
14. Error analysis.
15. Ablation study.
16. Hardware and latency benchmarking.
17. Scalability analysis.
18. Security considerations.
19. Limitations.
20. Conclusions and future work.
21. References.
22. Appendices.

Use real experimental results only.

When results are unavailable, explicitly identify the experiment as not yet executed.

### 22. Official references

Study the following sources before implementation:

- <https://github.com/PaddlePaddle/PaddleOCR>
- <https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6>
- <https://arxiv.org/abs/2606.03264>
- <https://arxiv.org/abs/2601.21957>
- <https://github.com/docling-project/docling>
- <https://arxiv.org/abs/2501.17887>
- <https://github.com/QwenLM/Qwen3-VL>
- <https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct>
- <https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507>
- <https://github.com/opendatalab/MinerU>
- <https://github.com/opendatalab/OmniDocBench>
- <https://github.com/enoch3712/ExtractThinker>
- <https://github.com/Open-Source-Legal/OpenContracts>
- <https://arxiv.org/abs/2204.08387>

Use LayoutLMv3 as a research reference for multimodal document understanding and KIE.

Do not use non-commercial model checkpoints in the commercial deployment unless appropriate licensing rights have been obtained.

Use repositories as architectural and implementation references, not as justification to copy code without checking licenses.

Record all research sources, model revisions, and design decisions.

### 23. Implementation phases

Phase 1: Repository assessment, dependency verification, and architecture revision.

Phase 2: Minimal end-to-end vertical slice using secure ingestion, one parsing engine, canonical representation, extraction, validation, and export.

Phase 3: Additional OCR and parsing adapters.

Phase 4: Adaptive preprocessing, page routing, and fallback mechanisms.

Phase 5: Document classification, splitting, and unknown document extraction.

Phase 6: Evidence verification and human review.

Phase 7: Persistent jobs, retries, storage, and API hardening.

Phase 8: Enterprise web application.

Phase 9: Benchmark execution and performance optimization.

Phase 10: Security testing, deployment, and technical documentation.

Run tests after each implementation phase.

Prioritize working end-to-end functionality before adding optional infrastructure.

### 24. Acceptance criteria

The project is considered functionally complete when:

- Documents can be uploaded individually and in batches.
- Scanned and digital pages are processed appropriately.
- Original files and page provenance are preserved.
- Multiple document types in one file can be detected and separated.
- Known document schemas are supported.
- Unknown documents produce provisional generic structured output.
- Tables preserve row and column relationships.
- Extracted fields can be traced to source evidence.
- Unreadable and unsupported fields are explicitly identified.
- Human reviewers can correct and approve results.
- Approved results can be exported as JSON, CSV, and XLSX.
- Failed jobs can be retried without duplicate publication.
- Interrupted processing can resume from persisted checkpoints.
- All document inference can run without external AI APIs.
- The system exposes reproducible benchmark results.
- Automated tests and deployment documentation are available.

Define numerical accuracy and latency acceptance targets after initial baseline experiments and stakeholder requirements are established.

Do not claim production readiness until the relevant security, performance, and reliability tests have passed.

### 25. Engineering principles

Follow these principles throughout implementation:

- Accuracy before optimization.
- Evidence before inference.
- Configuration before hardcoding.
- Deterministic rules before unnecessary LLM calls.
- Modular adapters before vendor lock-in.
- Validation before publication.
- Human review before unsupported automation.
- Measured benchmarks before performance claims.
- Data privacy before external convenience.
- Maintainable architecture before unnecessary complexity.

Avoid AI-generated filler, unnecessary abstractions, fake implementations, placeholder metrics, and unsupported claims.

Provide clear explanations of important technical trade-offs.

Maintain a list of known limitations, failed experiments, unresolved dependencies, and implementation assumptions.

Begin by inspecting the existing repository, verifying the official model documentation, and producing an actionable implementation plan. Then implement and test the system incrementally.

The final deliverable must be a working, reproducible, extensible, fully local Intelligent Document Processing platform, not merely a research proposal.
