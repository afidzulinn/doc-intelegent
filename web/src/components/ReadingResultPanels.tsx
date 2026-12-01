import { useState } from "react";
import { DetectedTableItem, DocumentDetail, DocumentPageItem, GenericPairItem } from "../api/client";

const ENGINE_LABELS: Record<string, string> = {
  ppocrv5_mobile: "PP-OCRv5 mobile",
  ppocrv6_small: "PP-OCRv6 small",
  ppocrv6_medium: "PP-OCRv6 medium",
  ocria_nano: "OCRia-nano-1",
  pdf_text_layer: "Teks asli PDF",
};

const DEVICE_LABELS: Record<string, string> = {
  gpu: "GPU",
  cpu: "CPU",
  digital: "Digital",
};

export function formatDurationParts(ms: number | null | undefined): { seconds: string; msText: string; short: string } {
  if (ms === null || ms === undefined || Number.isNaN(ms) || ms <= 0) {
    return { seconds: "-", msText: "-", short: "-" };
  }
  const sec = ms / 1000;
  const secStr = sec.toLocaleString("id-ID", {
    minimumFractionDigits: sec < 10 ? 2 : 1,
    maximumFractionDigits: sec < 10 ? 2 : 1,
  });
  const msStr = Math.round(ms).toLocaleString("id-ID");
  return {
    seconds: `${secStr} detik`,
    msText: `${msStr} ms`,
    short: ms < 1000 ? `${msStr} ms` : `${secStr} dtk`,
  };
}

export function engineLabel(engine?: string | null): string {
  if (!engine) return "OCR lokal";
  return ENGINE_LABELS[engine] ?? engine;
}

export function deviceLabel(device?: string | null): string {
  if (!device) return "GPU";
  return DEVICE_LABELS[device.toLowerCase()] ?? device.toUpperCase();
}

export function SpeedSummaryBar({
  detail,
  liveElapsedMs,
}: {
  detail: DocumentDetail;
  liveElapsedMs: number | null;
}) {
  const isBusy = detail.status === "queued" || detail.status === "processing";
  const measuredMs = detail.processing_ms ?? 0;
  const displayMs = isBusy && liveElapsedMs !== null ? liveElapsedMs : measuredMs;
  const speed = formatDurationParts(displayMs);
  const perPageMs = detail.page_count > 0 && measuredMs > 0 ? measuredMs / detail.page_count : null;
  const perPage = formatDurationParts(perPageMs);

  return (
    <div className="speed-banner" role="region" aria-label="Kecepatan baca dan mesin OCR">
      <div className="speed-metric speed-metric-primary">
        <span className="meta-label">{isBusy ? "Sedang memproses" : "Kecepatan baca"}</span>
        <div className="speed-value-row">
          <strong className="speed-main">{isBusy ? `${speed.seconds}...` : speed.seconds}</strong>
          <span className="speed-ms mono-num">{speed.msText}</span>
        </div>
        {!isBusy && detail.page_count > 1 && perPageMs !== null && (
          <span className="speed-sub mono-num">{perPage.msText} per halaman</span>
        )}
      </div>

      <div className="speed-metric">
        <span className="meta-label">Mesin & Perangkat</span>
        <span className="meta-value">{engineLabel(detail.ocr_engine)}</span>
        <span className="speed-sub">
          <span className={detail.ocr_device === "gpu" ? "device-pill device-pill-gpu" : "device-pill"}>
            {deviceLabel(detail.ocr_device)}
          </span>
        </span>
      </div>

      <div className="speed-metric">
        <span className="meta-label">Isi terbaca</span>
        <span className="meta-value mono-num">{(detail.word_count ?? 0).toLocaleString("id-ID")} kata</span>
        <span className="speed-sub">
          {detail.page_count} halaman
          {detail.ocr_pages_count > 0 ? " (pindaian)" : " (digital)"}
        </span>
      </div>
    </div>
  );
}

export function GenericPairsSection({ pairs }: { pairs: GenericPairItem[] }) {
  if (pairs.length === 0) return null;
  return (
    <div>
      <div className="section-header-inline">
        <h3 className="panel-title" style={{ margin: 0 }}>
          Pasangan label dan nilai terdeteksi ({pairs.length})
        </h3>
        <span className="section-caption">Ekstraksi otomatis dokumen umum</span>
      </div>
      <div className="table-scroll">
        <table className="data-table">
          <thead>
            <tr>
              <th>Label</th>
              <th>Nilai</th>
              <th className="num-right">Hal.</th>
            </tr>
          </thead>
          <tbody>
            {pairs.map((item, idx) => (
              <tr key={`${item.label}-${idx}`}>
                <td style={{ fontWeight: 600 }}>{item.label}</td>
                <td>{item.value}</td>
                <td className="num-right mono-num">{item.page_num}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function DetectedTablesSection({ tables }: { tables: DetectedTableItem[] }) {
  if (tables.length === 0) return null;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
      <div className="section-header-inline">
        <h3 className="panel-title" style={{ margin: 0 }}>
          Tabel terdeteksi ({tables.length})
        </h3>
      </div>
      {tables.map((tbl) => (
        <div key={tbl.table_id} className="panel-subtle">
          <div className="section-header-inline" style={{ marginBottom: "8px" }}>
            <strong style={{ fontSize: "0.86rem" }}>
              Tabel halaman {tbl.page_num}
            </strong>
            <span className="section-caption mono-num">
              {tbl.n_rows} baris x {tbl.n_cols} kolom
            </span>
          </div>
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  {(tbl.rows[0] || tbl.headers).map((cell, ci) => (
                    <th key={ci}>{cell || `Kolom ${ci + 1}`}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {tbl.rows.slice(1).map((row, ri) => (
                  <tr key={ri}>
                    {row.map((cell, ci) => (
                      <td key={ci}>{cell || "-"}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ))}
    </div>
  );
}

export function ExtractedTextViewer({
  pages,
  compact = false,
}: {
  pages: DocumentPageItem[];
  compact?: boolean;
}) {
  const [copiedPage, setCopiedPage] = useState<number | "all" | null>(null);

  const combinedText = pages
    .map((p) => (p.text ? `--- Halaman ${p.page_num} ---\n${p.text}` : ""))
    .filter(Boolean)
    .join("\n\n");

  async function copyText(text: string, target: number | "all") {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedPage(target);
      window.setTimeout(() => setCopiedPage((cur) => (cur === target ? null : cur)), 1600);
    } catch {
      /* clipboard blocked */
    }
  }

  if (pages.length === 0) {
    return <div className="state-box">Belum ada teks halaman yang tersedia.</div>;
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
      <div className="section-header-inline">
        <h3 className="panel-title" style={{ margin: 0 }}>
          {compact ? "Teks hasil baca" : `Teks lengkap hasil baca (${pages.length} halaman)`}
        </h3>
        {combinedText && (
          <button type="button" className="btn btn-sm" onClick={() => void copyText(combinedText, "all")}>
            {copiedPage === "all" ? "Tersalin" : "Salin semua teks"}
          </button>
        )}
      </div>

      {pages.map((p) => {
        const dur = formatDurationParts(p.processing_ms);
        return (
          <div key={p.page_num} className="extracted-page-card">
            <div className="extracted-page-head">
              <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
                <strong>Halaman {p.page_num}</strong>
                <span className="section-caption mono-num">
                  {dur.seconds} ({dur.msText})
                </span>
                {typeof p.word_count === "number" && (
                  <span className="section-caption mono-num">{p.word_count} kata</span>
                )}
              </div>
              {p.text && !p.redacted && (
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => void copyText(p.text || "", p.page_num)}>
                  {copiedPage === p.page_num ? "Tersalin" : "Salin"}
                </button>
              )}
            </div>
            {p.redacted ? (
              <p className="extracted-text-empty">
                Teks mentah dokumen identitas (KTP/KK) disembunyikan karena akun tidak memiliki izin pii:read_unmasked.
              </p>
            ) : p.text && p.text.trim().length > 0 ? (
              <pre className={compact ? "extracted-text-pre extracted-text-pre-compact" : "extracted-text-pre"}>
                {p.text}
              </pre>
            ) : (
              <p className="extracted-text-empty">
                {p.status === "completed" || p.status === "done"
                  ? "Tidak ada teks yang terbaca pada halaman ini."
                  : "Menunggu hasil baca halaman..."}
              </p>
            )}
          </div>
        );
      })}
    </div>
  );
}

export function StructuredJsonPanel({ detail }: { detail: DocumentDetail }) {
  const [copied, setCopied] = useState(false);

  const exportPayload = {
    document_id: detail.document_id,
    filename: detail.filename,
    doc_type: detail.doc_type,
    status: detail.status,
    ocr_engine: detail.ocr_engine,
    ocr_device: detail.ocr_device,
    processing_ms: detail.processing_ms ?? 0,
    processing_seconds: Number(((detail.processing_ms ?? 0) / 1000).toFixed(3)),
    word_count: detail.word_count ?? 0,
    fields: detail.fields.map((f) => ({
      field_name: f.field_name,
      value: f.field_value,
      status: f.status,
      confidence: f.confidence,
      page_num: f.page_num,
    })),
    kk_members: detail.kk_members,
    generic_pairs: detail.generic_pairs ?? [],
    detected_tables: detail.detected_tables ?? [],
    pages: detail.pages.map((p) => ({
      page_num: p.page_num,
      extraction_method: p.extraction_method,
      processing_ms: p.processing_ms,
      word_count: p.word_count,
      text: p.text,
    })),
  };

  const jsonString = JSON.stringify(exportPayload, null, 2);

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(jsonString);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      /* ignore */
    }
  }

  function handleDownload() {
    const blob = new Blob([jsonString], { type: "application/json;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${detail.filename.replace(/\.[^.]+$/, "")}-ekstraksi.json`;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
      <div className="section-header-inline">
        <h3 className="panel-title" style={{ margin: 0 }}>
          Keluaran JSON terstruktur
        </h3>
        <div style={{ display: "flex", gap: "6px" }}>
          <button type="button" className="btn btn-sm" onClick={() => void handleCopy()}>
            {copied ? "Tersalin" : "Salin JSON"}
          </button>
          <button type="button" className="btn btn-primary btn-sm" onClick={handleDownload}>
            Unduh JSON
          </button>
        </div>
      </div>
      <pre className="extracted-text-pre">{jsonString}</pre>
    </div>
  );
}
