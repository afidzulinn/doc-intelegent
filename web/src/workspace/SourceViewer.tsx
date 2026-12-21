import { useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, FileText, Focus, Maximize2, Scan, ZoomIn, ZoomOut } from "lucide-react";
import { ApiError, type ExtractedFieldItem } from "../api/client";
import { fetchSourcePage, type SourcePage } from "../api/regions";
import { t } from "../i18n";

interface Props {
  token: string;
  documentId: string;
  versionId: string;
  page: number;
  pages: number;
  field?: ExtractedFieldItem;
  /** Lines no field covers, outlined so a reviewer can see what is still unread. */
  unread?: number[][];
  /** Box of the selected family member row, drawn as the row mark. */
  row?: number[] | null;
  setPage: (page: number) => void;
  onLoaded: (page: number) => void;
}

function marker(source: SourcePage | null, field: Props["field"], page: number) {
  if (!source || !field || field.page_num !== page || field.ocr_engine === "conflict") return;
  return place(source, field.bbox);
}

function place(source: SourcePage | null, box: number[] | null | undefined) {
  if (!source) return;
  const {width, height} = source;
  if (!box || box.length !== 4 || ![width, height, ...box].every(Number.isFinite)) return;
  const [x, y, right, bottom] = box;
  if (x < 0 || y < 0 || x >= right || y >= bottom || right > width || bottom > height) return;
  return {left: x / width * 100 + "%", top: y / height * 100 + "%",
    width: (right - x) / width * 100 + "%", height: (bottom - y) / height * 100 + "%"};
}

export function SourceViewer({token, documentId, versionId, page, pages, field, unread, row, setPage, onLoaded}: Props) {
  const [source, setSource] = useState<SourcePage | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [zoom, setZoom] = useState(100);
  const [fullPage, setFullPage] = useState(false);
  const viewport = useRef<HTMLDivElement>(null);
  const highlight = useRef<HTMLSpanElement>(null);
  const box = marker(source, field, page);
  const rowBox = place(source, row);
  const unreadBoxes = (unread ?? []).map(b => place(source, b)).filter(Boolean);

  useEffect(() => {
    const controller = new AbortController();
    let url: string | undefined;
    onLoaded(0);
    setSource(null);
    setError("");
    fetchSourcePage(token, documentId, page, versionId, controller.signal).then(data => {
      if (controller.signal.aborted) return URL.revokeObjectURL(data.url);
      url = data.url;
      setSource(data);
    }).catch(e => {
      if (!controller.signal.aborted) setError(e instanceof ApiError ? e.message : t("Source page unavailable."));
    });
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [token, documentId, versionId, page, attempt, onLoaded]);

  function center() {
    const mark = highlight.current;
    const frame = viewport.current;
    if (!mark || !frame) return;
    frame.scrollTo({top: mark.offsetTop + (mark.offsetHeight - frame.clientHeight) / 2,
      left: mark.offsetLeft + (mark.offsetWidth - frame.clientWidth) / 2});
  }

  useEffect(() => {
    if (fullPage) viewport.current?.scrollTo(0, 0);
    else {
      center();
      const observer = new ResizeObserver(center);
      if (viewport.current) observer.observe(viewport.current);
      return () => observer.disconnect();
    }
  }, [zoom, field?.id, source, fullPage, row]);
  useEffect(() => {
    setFullPage(false);
    if (window.matchMedia("(max-width: 699px)").matches) setZoom(box ? 150 : 100);
  }, [field?.id, source]);

  return <section className="cw-view" data-focus={!!box && !fullPage} aria-labelledby="cw-view-title">
    <div className="cw-tools">
      <h2 id="cw-view-title"><FileText size={18} aria-hidden="true"/>{t("Source document")}</h2>
      <button className="cw-link cw-zoom" disabled={!source || zoom <= 75} aria-label={t("Zoom out")}
        onClick={() => setZoom(zoom - 25)}><ZoomOut size={19}/></button>
      <span>{zoom}%</span>
      <button className="cw-link" disabled={!source || zoom >= 300} aria-label={t("Zoom in")}
        onClick={() => setZoom(zoom + 25)}><ZoomIn size={19}/></button>
      <button className="cw-link" disabled={!source || zoom === 100} aria-label={t("Fit page")}
        onClick={() => { setFullPage(false); setZoom(100); }}><Scan size={18}/></button>
    </div>
    <div className="cw-viewport" ref={viewport} tabIndex={0} role="region" aria-label={t("Source page")}>
      {error ? <div className="cw-empty" role="alert">{error}
        <button className="btn" onClick={() => setAttempt(n => n + 1)}>{t("Retry")}</button></div>
        : !source ? <p role="status" className="cw-empty">{t("Loading source page...")}</p>
        : <div className="cw-picture" style={{width: zoom + "%"}}>
          <img src={source.url} alt={t("Source page {0}", page)}
            onLoad={() => { onLoaded(page); center(); }} onError={() => setError(t("Source page unavailable."))}/>
          {unreadBoxes.map((style, i) => <span key={i} className="cw-unread" aria-hidden="true" style={style}/>)}
          {rowBox && <span className="cw-rowmark" ref={box ? undefined : highlight} aria-hidden="true" style={rowBox}/>}
          {box && <span className="cw-highlight" ref={highlight} aria-hidden="true" style={box}/>}
        </div>}
    </div>
    <div className="cw-caption cw-legend">
      {rowBox && <span><i className="cw-key" aria-hidden="true"/>{t("Member row")}</span>}
      {box && <span><i className="cw-key cw-key-gold" aria-hidden="true"/>{t("Active field")}</span>}
      {unreadBoxes.length > 0 && <span><i className="cw-key cw-key-dash" aria-hidden="true"/>{t("Not yet in any field")}</span>}
      {field && source && !error && (page !== field.page_num
        ? <button className="cw-link" onClick={() => setPage(field.page_num)}>{t("Return to page {0}", field.page_num)}</button>
        : box ? <button className="cw-link cw-expand" onClick={() => { setZoom(fullPage ? 150 : 100); setFullPage(!fullPage); }}>
            {fullPage ? <Focus size={16} aria-hidden="true"/> : <Maximize2 size={16} aria-hidden="true"/>}
            {fullPage ? t("Focus on this field") : t("Full page")}
          </button>
          : <span>{t("No precise location. Check the full page.")}</span>)}
      <span className="cw-pager">
        {pages > 1 && <button className="cw-link" disabled={page <= 1} aria-label={t("Previous page")}
          onClick={() => setPage(page - 1)}><ChevronLeft size={18}/></button>}
        {t("Page {0} of {1}", page, pages)}
        {pages > 1 && <button className="cw-link" disabled={page >= pages} aria-label={t("Next page")}
          onClick={() => setPage(page + 1)}><ChevronRight size={18}/></button>}
      </span>
    </div>
  </section>;
}
