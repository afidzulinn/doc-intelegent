import { ChangeEvent, FormEvent, KeyboardEvent, useEffect, useRef, useState } from "react";
import {
  ApiError,
  CitationItem,
  DocumentSummary,
  fetchDocuments,
  fetchLocalModels,
  LocalModels,
  streamQuery,
  submitFeedbackApi,
  uploadDocumentFile,
} from "../api/client";
import { EvidenceModal, EvidenceTarget } from "../components/EvidenceModal";

interface Props {
  token: string;
}

interface ExamplePrompt {
  id: string;
  category: string;
  question: string;
}

const EXAMPLE_PROMPTS: ExamplePrompt[] = [
  {
    id: "sop-tf",
    category: "SOP Trade Finance",
    question: "Apa dokumen wajib dan berapa batas SLA pemeriksaan permohonan pembiayaan ekspor L/C?",
  },
  {
    id: "kebijakan-baru",
    category: "Perubahan Kebijakan",
    question: "Berapa plafon maksimal pembiayaan modal kerja ekspor tanpa agunan fisik menurut kebijakan yang berlaku saat ini?",
  },
  {
    id: "banding-versi",
    category: "Perbandingan Versi",
    question: "Jelaskan perubahan ketentuan plafon dan agunan pada Kebijakan Pembiayaan Ekspor versi terbaru dibandingkan ketentuan awal.",
  },
  {
    id: "tanpa-bukti",
    category: "Pertanyaan Tanpa Bukti",
    question: "Berapa suku bunga pinjaman kripto derivatif luar negeri untuk nasabah ritel di cabang Kepulauan Cayman?",
  },
];

const UPLOAD_ACCEPT = ".pdf,.png,.jpg,.jpeg,.docx,.xlsx,application/pdf,image/png,image/jpeg";

type TurnPhase = "searching" | "writing" | "done" | "error";

interface ChatTurn {
  kind: "turn";
  id: number;
  question: string;
  phase: TurnPhase;
  stageNote: string | null;
  status: string | null;
  answer: string;
  error: string | null;
  citations: CitationItem[];
  retrievedCount: number | null;
  retrievalMs: number | null;
  ttftMs: number | null;
  totalMs: number | null;
  promptTokens: number | null;
  outputTokens: number | null;
  tokensPerSecond: number | null;
  tokensMeasured: boolean;
  model: string | null;
  feedbackNotice: string | null;
}

type UploadState = "uploading" | "queued" | "processing" | "ready" | "needs_review" | "failed";

interface UploadItem {
  kind: "upload";
  id: number;
  filename: string;
  documentId: string | null;
  state: UploadState;
  stage: string;
  docType: string | null;
  sensitivity: string | null;
  pageCount: number | null;
  ocrPages: number | null;
  processingMs: number | null;
  startedAt: number;
  wallMs: number | null;
  error: string | null;
}

type ThreadItem = ChatTurn | UploadItem;

function numberOrNull(value: unknown): number | null {
  return typeof value === "number" ? value : null;
}

function formatMs(value: number | null): string {
  if (value === null) return "-";
  return value >= 1000 ? `${(value / 1000).toFixed(2)} dtk` : `${Math.round(value)} ms`;
}

function percentile(values: number[], p: number): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.min(sorted.length - 1, Math.ceil((p / 100) * sorted.length) - 1)];
}

function average(values: number[]): number | null {
  return values.length === 0 ? null : values.reduce((a, b) => a + b, 0) / values.length;
}

function describeError(err: unknown): string {
  if (err instanceof ApiError && err.status === 503) {
    return `${err.message}. Pastikan server inferensi lokal aktif melalui perintah python -m scripts.run_demo.`;
  }
  if (err instanceof ApiError && err.status === 403) {
    return `${err.message}. Periksa akun yang sedang aktif atau pilih dokumen yang diizinkan pada tenant Anda.`;
  }
  return err instanceof Error ? err.message : "Permintaan tanya jawab gagal diproses.";
}

const TOKEN_TIP = "Token adalah potongan kata. Satu kata biasanya terdiri dari 1 sampai 3 token.";

const DOC_TYPE_LABEL: Record<string, string> = {
  ktp: "KTP",
  kk: "Kartu Keluarga",
  sertifikat: "Sertifikat",
  dokumen_umum: "Dokumen umum",
  unrecognized: "Belum dikenali",
};

const SENSITIVITY_LABEL: Record<string, string> = {
  general: "umum",
  confidential: "rahasia",
  sensitive_pii: "data pribadi",
};

export function ChatPage({ token }: Props) {
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [docsLoading, setDocsLoading] = useState(true);
  const [docsError, setDocsError] = useState<string | null>(null);

  const [scopeDocId, setScopeDocId] = useState<string>("");
  const [retrievalMode, setRetrievalMode] = useState<string>("hybrid");
  const [contextReduction, setContextReduction] = useState<string>("full");
  const [question, setQuestion] = useState<string>("");
  const [models, setModels] = useState<LocalModels | null>(null);
  const [llmChoice, setLlmChoice] = useState<string>("");

  const [items, setItems] = useState<ThreadItem[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [inputError, setInputError] = useState<string | null>(null);
  const [evidenceTarget, setEvidenceTarget] = useState<EvidenceTarget | null>(null);

  const nextItemId = useRef(1);
  const threadEndRef = useRef<HTMLParagraphElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const readyDocuments = documents.filter((d) => d.status === "ready");
  const hasPendingUploads = items.some(
    (it) => it.kind === "upload" && (it.state === "queued" || it.state === "processing")
  );

  useEffect(() => {
    let active = true;
    setDocsLoading(true);
    setDocsError(null);
    fetchDocuments(token)
      .then((docs) => {
        if (active) setDocuments(docs);
      })
      .catch((err) => {
        if (active) setDocsError(err instanceof Error ? err.message : "Gagal memuat daftar dokumen.");
      })
      .finally(() => {
        if (active) setDocsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [token]);

  useEffect(() => {
    let active = true;
    fetchLocalModels(token)
      .then((info) => {
        if (!active) return;
        setModels(info);
        setLlmChoice(info.active_llm || "");
      })
      .catch(() => {
        /* the pickers stay hidden when the list cannot be loaded */
      });
    return () => {
      active = false;
    };
  }, [token]);

  // While an upload is still being processed, follow its real status from the server
  useEffect(() => {
    if (!hasPendingUploads) return;
    let active = true;
    const timer = window.setInterval(() => {
      fetchDocuments(token)
        .then((docs) => {
          if (!active) return;
          setDocuments(docs);
          const byId = new Map(docs.map((d) => [d.document_id, d]));
          setItems((prev) =>
            prev.map((it) => {
              if (it.kind !== "upload" || !it.documentId || (it.state !== "queued" && it.state !== "processing")) return it;
              const doc = byId.get(it.documentId);
              if (!doc) return it;
              const finished = doc.status === "ready" || doc.status === "needs_review" || doc.status === "failed";
              return {
                ...it,
                state: doc.status as UploadState,
                stage: doc.current_stage,
                docType: doc.doc_type,
                sensitivity: doc.sensitivity,
                pageCount: doc.page_count,
                ocrPages: doc.ocr_pages_count,
                processingMs: typeof doc.processing_ms === "number" ? doc.processing_ms : null,
                wallMs: finished ? Date.now() - it.startedAt : null,
              };
            })
          );
        })
        .catch(() => {
          /* keep polling; a transient failure must not drop the upload card */
        });
    }, 1200);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [hasPendingUploads, token]);

  useEffect(() => {
    if (items.length > 0) threadEndRef.current?.scrollIntoView({ block: "end" });
  }, [items]);

  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [question]);

  function patchTurn(id: number, patch: Partial<ChatTurn> | ((turn: ChatTurn) => Partial<ChatTurn>)) {
    setItems((prev) =>
      prev.map((it) =>
        it.kind === "turn" && it.id === id ? { ...it, ...(typeof patch === "function" ? patch(it) : patch) } : it
      )
    );
  }

  function patchUpload(id: number, patch: Partial<UploadItem>) {
    setItems((prev) => prev.map((it) => (it.kind === "upload" && it.id === id ? { ...it, ...patch } : it)));
  }

  async function handleFiles(e: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    for (const file of files) {
      const id = nextItemId.current++;
      const startedAt = Date.now();
      setItems((prev) => [
        ...prev,
        {
          kind: "upload",
          id,
          filename: file.name,
          documentId: null,
          state: "uploading",
          stage: "Mengunggah dan mengenkripsi berkas...",
          docType: null,
          sensitivity: null,
          pageCount: null,
          ocrPages: null,
          processingMs: null,
          startedAt,
          wallMs: null,
          error: null,
        },
      ]);
      try {
        const res = await uploadDocumentFile(token, file, false);
        patchUpload(id, {
          documentId: res.document_id,
          filename: res.filename,
          state: "queued",
          stage: "Menunggu antrean",
          pageCount: res.page_count,
        });
      } catch (err) {
        patchUpload(id, {
          state: "failed",
          stage: "Unggahan ditolak",
          wallMs: Date.now() - startedAt,
          error: err instanceof Error ? err.message : "Unggahan gagal.",
        });
      }
    }
  }

  async function executeQuestion(qText: string) {
    const trimmed = qText.trim();
    if (!trimmed) {
      setInputError("Tulis pertanyaan terlebih dahulu.");
      return;
    }
    if (streaming) return;

    const id = nextItemId.current++;
    setInputError(null);
    setQuestion("");
    setStreaming(true);
    setItems((prev) => [
      ...prev,
      {
        kind: "turn",
        id,
        question: trimmed,
        phase: "searching",
        stageNote:
          models?.llm_switchable && llmChoice && llmChoice !== models.active_llm
            ? "Mengganti model di GPU, beberapa detik..."
            : "Mencari di dokumen yang diizinkan...",
        status: null,
        answer: "",
        error: null,
        citations: [],
        retrievedCount: null,
        retrievalMs: null,
        ttftMs: null,
        totalMs: null,
        promptTokens: null,
        outputTokens: null,
        tokensPerSecond: null,
        tokensMeasured: false,
        model: null,
        feedbackNotice: null,
      },
    ]);

    try {
      await streamQuery(
        token,
        {
          question: trimmed,
          document_id: scopeDocId || null,
          top_k: 5,
          retrieval_mode: retrievalMode,
          context_reduction: contextReduction,
          model: models?.llm_switchable && llmChoice ? llmChoice : null,
        },
        {
          onStage: (evt) => {
            if (evt.stage === "model_loaded") {
              patchTurn(id, { stageNote: `Model ${String(evt.model ?? "").replace(".gguf", "")} dimuat ke GPU. Mencari di dokumen...` });
            } else if (evt.stage === "retrieved") {
              patchTurn(id, {
                stageNote: `Menemukan ${String(evt.retrieved_count ?? 0)} potongan bukti. Menyusun jawaban...`,
              });
            }
          },
          onDelta: (delta) => {
            patchTurn(id, (turn) => ({ phase: "writing", answer: turn.answer + delta }));
          },
          onReset: () => {
            patchTurn(id, { answer: "", phase: "searching", stageNote: "Memeriksa dukungan bukti..." });
          },
          onResult: (res) => {
            if (typeof res.model === "string") {
              const loaded = res.model;
              setModels((prev) => (prev ? { ...prev, active_llm: loaded } : prev));
            }
            patchTurn(id, {
              phase: "done",
              stageNote: null,
              status: String(res.status || "ok"),
              answer: String(res.answer || ""),
              citations: Array.isArray(res.citations) ? (res.citations as CitationItem[]) : [],
              retrievedCount: numberOrNull(res.retrieved_count),
              retrievalMs: numberOrNull(res.retrieval_ms),
              ttftMs: numberOrNull(res.ttft_ms),
              totalMs: numberOrNull(res.total_ms),
              promptTokens: numberOrNull(res.prompt_tokens_est),
              outputTokens: numberOrNull(res.output_tokens_est),
              tokensPerSecond: numberOrNull(res.tokens_per_second),
              tokensMeasured: res.token_count_source === "llama_server",
              model: typeof res.model === "string" ? res.model : null,
            });
          },
        }
      );
      patchTurn(id, (turn) =>
        turn.phase === "done" ? {} : { phase: "error", answer: "", stageNote: null, error: "Koneksi terputus sebelum jawaban selesai." }
      );
    } catch (err) {
      patchTurn(id, { phase: "error", answer: "", stageNote: null, error: describeError(err) });
    } finally {
      setStreaming(false);
      inputRef.current?.focus();
    }
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    void executeQuestion(question);
  }

  function handleKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void executeQuestion(question);
    }
  }

  async function handleFeedback(turn: ChatTurn, verdict: "approved" | "rejected") {
    const chunkIds = turn.citations.map((c) => c.evidence_id);
    try {
      await submitFeedbackApi(token, {
        question: turn.question,
        system_answer: turn.answer,
        verdict,
        verified_chunk_ids: verdict === "approved" ? chunkIds : [],
        rejected_chunk_ids: verdict === "rejected" ? chunkIds : [],
      });
      patchTurn(turn.id, {
        feedbackNotice: verdict === "approved" ? "Tersimpan sebagai jawaban akurat." : "Laporan tersimpan untuk ditinjau.",
      });
    } catch (err) {
      patchTurn(turn.id, { feedbackNotice: err instanceof Error ? err.message : "Gagal menyimpan umpan balik." });
    }
  }

  const doneTurns = items.filter((it): it is ChatTurn => it.kind === "turn" && it.phase === "done");
  const totals = doneTurns.map((t) => t.totalMs).filter((v): v is number => v !== null);
  const generated = doneTurns.filter((t) => (t.promptTokens ?? 0) > 0);
  const ttfts = generated.map((t) => t.ttftMs).filter((v): v is number => v !== null);
  const speeds = generated.map((t) => t.tokensPerSecond).filter((v): v is number => v !== null);
  const retrievals = doneTurns.map((t) => t.retrievalMs).filter((v): v is number => v !== null);
  const answered = doneTurns.filter((t) => t.status === "ok").length;
  const avgSpeed = average(speeds);

  return (
    <div className="chat-shell">
      <div className="chat-topbar">
        <h1 className="chat-heading">Tanya Jawab Dokumen</h1>
        <button
          type="button"
          className="btn"
          disabled={streaming || items.length === 0}
          onClick={() => {
            setItems([]);
            setInputError(null);
          }}
        >
          Percakapan Baru
        </button>
      </div>

      {doneTurns.length > 0 && (
        <dl className="chat-stats" aria-label="Ringkasan kinerja percakapan ini">
          <div>
            <dt>Pertanyaan</dt>
            <dd className="mono-num">{doneTurns.length}</dd>
          </div>
          <div>
            <dt>Terjawab / tanpa bukti</dt>
            <dd className="mono-num">
              {answered} / {doneTurns.length - answered}
            </dd>
          </div>
          <div>
            <dt>Biasanya selesai dalam</dt>
            <dd className="mono-num">{formatMs(percentile(totals, 50))}</dd>
          </div>
          <div>
            <dt>Paling lambat sekitar</dt>
            <dd className="mono-num">{formatMs(percentile(totals, 95))}</dd>
          </div>
          <div>
            <dt>Mulai menjawab setelah</dt>
            <dd className="mono-num">{formatMs(average(ttfts))}</dd>
          </div>
          <div>
            <dt>Mencari dokumen</dt>
            <dd className="mono-num">{formatMs(average(retrievals))}</dd>
          </div>
          <div>
            <dt title={TOKEN_TIP}>Kecepatan menulis</dt>
            <dd className="mono-num">{avgSpeed === null ? "-" : `${Math.round(avgSpeed)} token per detik`}</dd>
          </div>
        </dl>
      )}

      {docsError && (
        <div className="state-box state-error" role="alert">
          {docsError}
        </div>
      )}

      {items.length === 0 ? (
        <div className="chat-empty">
          <p className="chat-empty-lead">
            Unggah dokumen Anda dengan tombol + di bawah, lalu tanyakan isinya. Jawaban hanya diambil dari dokumen yang boleh
            Anda akses dan selalu disertai kutipan halaman. Bila buktinya tidak ada, sistem menolak menjawab.
          </p>
          <div className="prompt-chips">
            {EXAMPLE_PROMPTS.map((item) => (
              <button
                key={item.id}
                type="button"
                className="prompt-chip"
                disabled={streaming}
                onClick={() => void executeQuestion(item.question)}
              >
                <strong style={{ display: "block", marginBottom: "2px" }}>{item.category}</strong>
                <span style={{ color: "var(--text-secondary)" }}>{item.question}</span>
              </button>
            ))}
          </div>
        </div>
      ) : (
        <div className="chat-thread" role="log" aria-live="polite" aria-label="Percakapan">
          {items.map((item) =>
            item.kind === "upload" ? (
              <div key={`u-${item.id}`} className="chat-row chat-row-user">
                <div className="chat-upload" data-state={item.state}>
                  <div className="chat-upload-head">
                    <strong className="chat-upload-name">{item.filename}</strong>
                    <span
                      className={`badge ${
                        item.state === "ready"
                          ? "badge-ready"
                          : item.state === "failed"
                            ? "badge-danger"
                            : item.state === "needs_review"
                              ? "badge-review"
                              : "badge-neutral"
                      }`}
                    >
                      {item.state === "ready"
                        ? "Siap ditanya"
                        : item.state === "failed"
                          ? "Gagal"
                          : item.state === "needs_review"
                            ? "Perlu review"
                            : "Diproses"}
                    </span>
                  </div>
                  {item.state !== "ready" && (
                    <div className="chat-upload-stage" role="status">
                      {item.error || item.stage}
                      {item.state === "needs_review" &&
                        ". Periksa field-nya di halaman Dokumen & OCR; dokumen baru bisa ditanya setelah review selesai."}
                    </div>
                  )}
                  {(item.state === "ready" || item.state === "needs_review") && (
                    <div className="chat-metrics">
                      <span className="chat-metric">
                        Jenis <b>{DOC_TYPE_LABEL[item.docType ?? ""] ?? item.docType ?? "-"}</b>
                      </span>
                      <span className="chat-metric">
                        Akses <b>{SENSITIVITY_LABEL[item.sensitivity ?? ""] ?? item.sensitivity ?? "-"}</b>
                      </span>
                      <span className="chat-metric">
                        Halaman <b className="mono-num">{item.pageCount ?? "-"}</b>
                      </span>
                      <span className="chat-metric">
                        Halaman pindaian <b className="mono-num">{item.ocrPages ?? 0}</b>
                      </span>
                      <span className="chat-metric">
                        Waktu membaca <b className="mono-num">{formatMs(item.processingMs)}</b>
                      </span>
                      <span className="chat-metric">
                        Siap dalam <b className="mono-num">{formatMs(item.wallMs)}</b>
                      </span>
                    </div>
                  )}
                  {item.state === "ready" && item.documentId && (
                    <button
                      type="button"
                      className="chat-link"
                      onClick={() => {
                        setScopeDocId(item.documentId || "");
                        inputRef.current?.focus();
                      }}
                    >
                      {scopeDocId === item.documentId ? "Pertanyaan dibatasi ke dokumen ini" : "Tanya dokumen ini saja"}
                    </button>
                  )}
                </div>
              </div>
            ) : (
              <div key={`t-${item.id}`} className="chat-turn">
                <div className="chat-row chat-row-user">
                  <div className="chat-bubble chat-bubble-user">
                    <span className="chat-text">{item.question}</span>
                    <span className="chat-avatar chat-avatar-user" aria-hidden="true">
                      A
                    </span>
                  </div>
                </div>

                <div className="chat-row chat-row-bot">
                  <div className="chat-bubble chat-bubble-bot" data-phase={item.phase} data-status={item.status ?? ""}>
                    <span className="chat-avatar chat-avatar-bot" aria-hidden="true">
                      D
                    </span>
                    <div className="chat-body">
                      {item.phase === "searching" && (
                        <div className="chat-pending" role="status">
                          {item.stageNote}
                        </div>
                      )}

                      {item.phase === "error" && (
                        <div className="chat-notice chat-notice-error" role="alert">
                          <strong>Permintaan tidak dapat diselesaikan.</strong> {item.error}
                        </div>
                      )}

                      {item.phase === "done" && item.status === "bukti_tidak_cukup" && (
                        <div className="chat-notice">
                          <strong>Bukti tidak cukup.</strong> Dokumen yang boleh Anda akses tidak memuat jawaban untuk
                          pertanyaan ini, jadi sistem tidak menebak.
                        </div>
                      )}

                      {item.phase === "done" && item.status === "pilihan_dokumen" && (
                        <div className="chat-notice">
                          <strong>Beberapa dokumen cocok.</strong> Pilih satu dokumen pada kolom cakupan di bawah, lalu kirim
                          ulang pertanyaannya.
                        </div>
                      )}

                      {item.answer && (
                        <div className="chat-text chat-answer">
                          {item.answer}
                          {item.phase === "writing" && <span className="chat-caret" aria-hidden="true" />}
                        </div>
                      )}

                      {item.phase === "done" && item.citations.length > 0 && (
                        <div className="chat-citations">
                          <span className="chat-citations-label">Sumber</span>
                          {item.citations.map((cit, idx) => (
                            <button
                              key={`${cit.evidence_id}-${idx}`}
                              type="button"
                              className="chat-citation"
                              title={cit.excerpt || undefined}
                              onClick={() =>
                                setEvidenceTarget({
                                  documentId: cit.document_id,
                                  filename: cit.filename,
                                  pageNum: cit.page_num,
                                  evidenceId: cit.evidence_id,
                                  version: cit.version,
                                })
                              }
                            >
                              [{idx + 1}] {cit.filename}
                              {cit.version ? ` v${cit.version}` : ""}, hal. {cit.page_num}
                            </button>
                          ))}
                        </div>
                      )}

                      {item.phase === "done" && (
                        <div className="chat-metrics" aria-label="Kinerja jawaban ini">
                          <span className="chat-metric">
                            Mencari dokumen <b className="mono-num">{formatMs(item.retrievalMs)}</b>
                          </span>
                          {item.retrievedCount !== null && (
                            <span className="chat-metric">
                              Dibaca <b className="mono-num">{item.retrievedCount} potongan dokumen</b>
                            </span>
                          )}
                          {(item.promptTokens ?? 0) > 0 && (
                            <>
                              <span className="chat-metric">
                                Mulai menjawab <b className="mono-num">{formatMs(item.ttftMs)}</b>
                              </span>
                              <span className="chat-metric" title={TOKEN_TIP}>
                                Model membaca{item.tokensMeasured ? "" : " kira-kira"}{" "}
                                <b className="mono-num">{item.promptTokens} token</b>, menulis{" "}
                                <b className="mono-num">
                                  {item.outputTokens ?? 0} token
                                </b>
                              </span>
                              {item.tokensPerSecond !== null && (
                                <span className="chat-metric">
                                  Menulis <b className="mono-num">{Math.round(item.tokensPerSecond)} token per detik</b>
                                </span>
                              )}
                            </>
                          )}
                          <span className="chat-metric">
                            Selesai dalam <b className="mono-num">{formatMs(item.totalMs)}</b>
                          </span>
                          {item.model && (
                            <span className="chat-metric">
                              Model <b>{item.model.replace(".gguf", "")}</b>
                            </span>
                          )}
                        </div>
                      )}

                      {item.phase === "done" && item.status === "ok" && (
                        <div className="chat-meta">
                          {item.feedbackNotice ? (
                            <span role="status">{item.feedbackNotice}</span>
                          ) : (
                            <span className="chat-feedback">
                              <button type="button" className="chat-link" onClick={() => void handleFeedback(item, "approved")}>
                                Jawaban akurat
                              </button>
                              <button type="button" className="chat-link" onClick={() => void handleFeedback(item, "rejected")}>
                                Laporkan keliru
                              </button>
                            </span>
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              </div>
            )
          )}
        </div>
      )}

      <form className="chat-composer" onSubmit={handleSubmit}>
        <label htmlFor="chat-question-input" className="visually-hidden">
          Pertanyaan Anda
        </label>
        <textarea
          id="chat-question-input"
          ref={inputRef}
          className="chat-input"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={handleKeyDown}
          rows={1}
          placeholder="Tanyakan sesuatu tentang dokumen Anda..."
          aria-describedby={inputError ? "chat-input-error" : "chat-composer-hint"}
        />
        {inputError && (
          <div id="chat-input-error" className="chat-input-error" role="alert">
            {inputError}
          </div>
        )}
        <div className="chat-controls">
          <input
            ref={fileRef}
            id="chat-file-input"
            type="file"
            multiple
            accept={UPLOAD_ACCEPT}
            hidden
            onChange={(e) => void handleFiles(e)}
          />
          <button
            type="button"
            className="chat-attach"
            aria-label="Unggah dokumen (PDF, PNG, JPEG, DOCX, XLSX)"
            title="Unggah dokumen (PDF, PNG, JPEG, DOCX, XLSX)"
            onClick={() => fileRef.current?.click()}
          >
            <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
              <path d="M12 5v14M5 12h14" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />
            </svg>
          </button>

          <label htmlFor="chat-doc-scope" className="visually-hidden">
            Cakupan dokumen
          </label>
          <select
            id="chat-doc-scope"
            className="chat-pill chat-pill-wide"
            value={scopeDocId}
            disabled={docsLoading}
            onChange={(e) => setScopeDocId(e.target.value)}
          >
            <option value="">{docsLoading ? "Memuat dokumen..." : `Semua dokumen (${readyDocuments.length})`}</option>
            {readyDocuments.map((d) => (
              <option key={d.document_id} value={d.document_id}>
                {d.filename} (v{d.version}) {d.is_demo_data ? "[DATA DEMO]" : ""}
              </option>
            ))}
          </select>

          <label htmlFor="chat-retrieval-mode" className="visually-hidden">
            Mode pencarian
          </label>
          <select
            id="chat-retrieval-mode"
            className="chat-pill"
            value={retrievalMode}
            onChange={(e) => setRetrievalMode(e.target.value)}
          >
            <option value="hybrid">Pencarian: Hybrid</option>
            <option value="dense">Pencarian: Vektor</option>
            <option value="keyword">Pencarian: Kata kunci</option>
          </select>

          <label htmlFor="chat-context-mode" className="visually-hidden">
            Ukuran konteks
          </label>
          <select
            id="chat-context-mode"
            className="chat-pill"
            value={contextReduction}
            onChange={(e) => setContextReduction(e.target.value)}
          >
            <option value="full">Konteks: Penuh</option>
            <option value="scr_medium">Konteks: Ringkas</option>
            <option value="scr_minimal">Konteks: Minimal</option>
          </select>

          {models && models.llm.length > 0 && (
            <>
              <label htmlFor="chat-llm" className="visually-hidden">
                Model bahasa
              </label>
              <select
                id="chat-llm"
                className="chat-pill"
                value={llmChoice}
                disabled={!models.llm_switchable || streaming}
                title={models.llm_switchable ? "Model yang menjawab. Mengganti model butuh beberapa detik dan berlaku untuk semua pengguna." : "Server berjalan tanpa model GPU (--no-llm)."}
                onChange={(e) => setLlmChoice(e.target.value)}
              >
                {!models.llm_switchable && <option value="">Model: tanpa GPU</option>}
                {models.llm.map((m) => (
                  <option key={m.id} value={m.id}>
                    Model: {m.label.replace("-Q4_K_M", "")}
                  </option>
                ))}
              </select>

              <label htmlFor="chat-ocr" className="visually-hidden">
                Pembaca gambar (OCR)
              </label>
              <select
                id="chat-ocr"
                className="chat-pill"
                value={models.ocr.find((o) => o.active)?.id ?? ""}
                title="Mesin pembaca gambar dan pindaian untuk berkas yang diunggah. Pilihan yang belum diunduh tidak bisa dipakai."
                onChange={() => undefined}
              >
                {models.ocr.map((o) => (
                  <option key={o.id} value={o.id} disabled={!o.installed}>
                    OCR: {o.label}
                    {o.installed ? "" : " (belum diunduh)"}
                  </option>
                ))}
              </select>
            </>
          )}

          <button type="submit" className="chat-send" disabled={streaming} aria-label={streaming ? "Menyusun jawaban" : "Kirim pertanyaan"}>
            <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
              <path d="M12 19V6M6 12l6-6 6 6" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </button>
        </div>
      </form>
      <p id="chat-composer-hint" className="chat-hint" ref={threadEndRef}>
        Enter untuk mengirim, Shift+Enter untuk baris baru. Tiap pertanyaan dijawab mandiri dari dokumen dan tidak mengingat
        pertanyaan sebelumnya.
      </p>

      <EvidenceModal token={token} target={evidenceTarget} onClose={() => setEvidenceTarget(null)} />
    </div>
  );
}
