"""Local Vision-Language Model adapter for PaddleOCR-VL-1.6 and PaddleOCR-VL-1.5 via llama-server.

Supports both full-text `OCR:` and structured `Table Recognition:` prompts, tracks inference
latency / TTFT / decode throughput / VRAM usage, detects runaway line-repetition loops, and
parses HTML or Markdown table responses into `canon-1` `CanonicalTable` objects.

Runs strictly over loopback (`127.0.0.1`) using locally provisioned GGUF weights under
`models/vlm/` and `bin/llama-cpp/llama-server.exe`.
"""

from __future__ import annotations

import base64
import json
import re
import subprocess
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterator, Literal

import cv2
import numpy as np

from app.canonical.models import BBox, CanonicalTable, CanonicalTableCell
from app.config import REPO_ROOT

VlmVersion = Literal["1.6", "1.5"]
VlmTask = Literal["ocr", "table"]

TASK_PROMPTS: dict[VlmTask, str] = {
    "ocr": "OCR:",
    "table": "Table Recognition:",
}

LLAMA_SERVER_EXE = REPO_ROOT / "bin" / "llama-cpp" / "llama-server.exe"
DEFAULT_MAX_SIDE = 1600
DEFAULT_CONTEXT_TOKENS = 8192
DEFAULT_MAX_TOKENS = 3000
REPEATED_LINES_THRESHOLD = 0.30
START_TIMEOUT_SECONDS = 180


@dataclass(frozen=True)
class VlmArtifacts:
    version: VlmVersion
    label: str
    model_path: Path
    mmproj_path: Path

    @property
    def installed(self) -> bool:
        return self.model_path.is_file() and self.mmproj_path.is_file()


@dataclass(frozen=True)
class VlmReadResult:
    version: VlmVersion
    task: VlmTask
    text: str
    seconds: float
    prompt_tokens: int | None = None
    prompt_ms: float | None = None
    output_tokens: int | None = None
    output_tokens_per_second: float | None = None
    repeated_line_share: float = 0.0
    looped: bool = False
    cut_off: bool = False
    tables: list[CanonicalTable] = field(default_factory=list)


def resolve_vlm_artifacts(version: VlmVersion = "1.6", repo_root: Path = REPO_ROOT) -> VlmArtifacts:
    vlm_dir = repo_root / "models" / "vlm"
    if version == "1.6":
        sub = vlm_dir / "PaddleOCR-VL-1.6"
        return VlmArtifacts(
            version="1.6",
            label="PaddleOCR-VL-1.6",
            model_path=sub / "PaddleOCR-VL-1.6-GGUF.gguf",
            mmproj_path=sub / "PaddleOCR-VL-1.6-GGUF-mmproj.gguf",
        )
    return VlmArtifacts(
        version="1.5",
        label="PaddleOCR-VL-1.5",
        model_path=vlm_dir / "PaddleOCR-VL-1.5.gguf",
        mmproj_path=vlm_dir / "PaddleOCR-VL-1.5-mmproj.gguf",
    )


def repeated_line_share(text: str) -> float:
    """Fraction of non-empty lines that duplicate an earlier line (detects VLM repetition loops)."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return 0.0
    return round(1.0 - (len(set(lines)) / float(len(lines))), 4)


def encode_image_data_url(bgr_image: np.ndarray, max_side: int = DEFAULT_MAX_SIDE) -> str:
    h, w = bgr_image.shape[:2]
    scale = min(1.0, float(max_side) / float(max(h, w, 1)))
    img = cv2.resize(bgr_image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1.0 else bgr_image
    ok, png = cv2.imencode(".png", img)
    if not ok:
        raise ValueError("Gagal mengodekan gambar ke PNG untuk VLM")
    return "data:image/png;base64," + base64.b64encode(png.tobytes()).decode("ascii")


class _HtmlTableExtractor(HTMLParser):
    """Minimal HTML table parser supporting colspan, rowspan, th/td, and multiple tables."""

    def __init__(self) -> None:
        super().__init__()
        self.tables: list[list[list[tuple[str, int, int, bool]]]] = []
        self._in_table = False
        self._cur_table: list[list[tuple[str, int, int, bool]]] = []
        self._in_row = False
        self._cur_row: list[tuple[str, int, int, bool]] = []
        self._in_cell = False
        self._cell_buf: list[str] = []
        self._cell_rowspan = 1
        self._cell_colspan = 1
        self._cell_header = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t == "table":
            self._in_table = True
            self._cur_table = []
        elif t == "tr" and self._in_table:
            self._in_row = True
            self._cur_row = []
        elif t in ("td", "th") and self._in_row:
            self._in_cell = True
            self._cell_buf = []
            self._cell_header = t == "th"
            try:
                self._cell_rowspan = max(1, int(attr_map.get("rowspan", "1") or "1"))
            except ValueError:
                self._cell_rowspan = 1
            try:
                self._cell_colspan = max(1, int(attr_map.get("colspan", "1") or "1"))
            except ValueError:
                self._cell_colspan = 1
        elif t == "br" and self._in_cell:
            self._cell_buf.append(" ")

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._cell_buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("td", "th") and self._in_cell:
            text = " ".join("".join(self._cell_buf).split())
            self._cur_row.append((text, self._cell_rowspan, self._cell_colspan, self._cell_header))
            self._in_cell = False
        elif t == "tr" and self._in_row:
            if self._cur_row:
                self._cur_table.append(self._cur_row)
            self._in_row = False
        elif t == "table" and self._in_table:
            if self._cur_table:
                self.tables.append(self._cur_table)
            self._in_table = False


_OTSL_TOKEN_RE = re.compile(r"(<fcel>|<ecel>|<lcel>|<ucel>|<xcel>|<nl>)")


def _parse_otsl_table(raw_text: str, *, page_num: int, full_box: BBox) -> list[CanonicalTable]:
    """Parse PaddleOCR-VL OTSL tokens (<fcel>, <ecel>, <lcel>, <ucel>, <xcel>, <nl>) into `canon-1`."""
    tokens = _OTSL_TOKEN_RE.split(raw_text)
    grid_rows: list[list[tuple[str, str]]] = []
    cur_row: list[tuple[str, str]] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "<nl>":
            if cur_row:
                grid_rows.append(cur_row)
                cur_row = []
            i += 1
        elif tok in ("<fcel>", "<ecel>", "<lcel>", "<ucel>", "<xcel>"):
            val = tokens[i + 1].strip() if (i + 1) < len(tokens) and not _OTSL_TOKEN_RE.fullmatch(tokens[i + 1]) else ""
            cur_row.append((tok, " ".join(val.split())))
            i += 2 if val or ((i + 1) < len(tokens) and not _OTSL_TOKEN_RE.fullmatch(tokens[i + 1])) else 1
        else:
            i += 1
    if cur_row:
        grid_rows.append(cur_row)

    if not grid_rows:
        return []

    n_rows = len(grid_rows)
    n_cols = max(len(r) for r in grid_rows)
    if n_cols < 1:
        return []

    # Pad ragged rows with <ecel> and compute row_span / col_span from <lcel>/<ucel>/<xcel>
    padded = [r + [("<ecel>", "")] * (n_cols - len(r)) for r in grid_rows]
    cells: list[CanonicalTableCell] = []
    for r in range(n_rows):
        for c in range(n_cols):
            tag, text = padded[r][c]
            if tag in ("<lcel>", "<ucel>", "<xcel>"):
                continue
            col_span = 1
            while (c + col_span) < n_cols and padded[r][c + col_span][0] == "<lcel>":
                col_span += 1
            row_span = 1
            while (r + row_span) < n_rows and padded[r + row_span][c][0] in ("<ucel>", "<xcel>"):
                row_span += 1
            cells.append(
                CanonicalTableCell(
                    row=r,
                    col=c,
                    row_span=row_span,
                    col_span=col_span,
                    text=text,
                    bbox=full_box,
                    confidence=1.0,
                    is_header=(r == 0),
                )
            )

    headers = [""] * n_cols
    for cell in cells:
        if cell.row == 0 and cell.col < n_cols:
            headers[cell.col] = cell.text

    return [
        CanonicalTable(
            table_id=f"p{page_num}_vlm_t1",
            page_num=page_num,
            bbox=full_box,
            n_rows=n_rows,
            n_cols=n_cols,
            cells=cells,
            headers=headers,
        )
    ]


def parse_vlm_tables(
    raw_text: str,
    *,
    page_num: int = 1,
    page_size: tuple[float, float] = (0.0, 0.0),
) -> list[CanonicalTable]:
    """Parse OTSL (`<fcel>...<nl>`), HTML (`<table>`), or Markdown tables from VLM output into `canon-1`."""
    w, h = float(page_size[0]), float(page_size[1])
    full_box = BBox.from_list([0.0, 0.0, w, h])
    out: list[CanonicalTable] = []

    if "<fcel>" in raw_text or "<ecel>" in raw_text:
        return _parse_otsl_table(raw_text, page_num=page_num, full_box=full_box)

    if "<table" in raw_text.lower():
        parser = _HtmlTableExtractor()
        parser.feed(raw_text)
        for tbl_idx, raw_rows in enumerate(parser.tables, 1):
            occupied: set[tuple[int, int]] = set()
            cells: list[CanonicalTableCell] = []
            max_col = 0
            for r_idx, row in enumerate(raw_rows):
                c_idx = 0
                for text, rspan, cspan, is_hdr in row:
                    while (r_idx, c_idx) in occupied:
                        c_idx += 1
                    for dr in range(rspan):
                        for dc in range(cspan):
                            occupied.add((r_idx + dr, c_idx + dc))
                    cells.append(
                        CanonicalTableCell(
                            row=r_idx,
                            col=c_idx,
                            row_span=rspan,
                            col_span=cspan,
                            text=text,
                            bbox=full_box,
                            confidence=1.0,
                            is_header=is_hdr or (r_idx == 0),
                        )
                    )
                    max_col = max(max_col, c_idx + cspan)
                    c_idx += cspan
            if cells and max_col >= 1:
                n_rows = max(c.row + c.row_span for c in cells)
                headers = [""] * max_col
                for cell in cells:
                    if cell.row == 0 and cell.col < max_col:
                        headers[cell.col] = cell.text
                out.append(
                    CanonicalTable(
                        table_id=f"p{page_num}_vlm_t{tbl_idx}",
                        page_num=page_num,
                        bbox=full_box,
                        n_rows=n_rows,
                        n_cols=max_col,
                        cells=cells,
                        headers=headers,
                    )
                )
        return out

    # Fallback: pipe-delimited Markdown tables
    md_lines = [ln.strip() for ln in raw_text.splitlines() if "|" in ln]
    md_rows: list[list[str]] = []
    for ln in md_lines:
        stripped = ln.strip("|").strip()
        parts = [p.strip() for p in stripped.split("|")]
        if not parts:
            continue
        if all(set(p) <= set("-: ") for p in parts):
            continue
        md_rows.append(parts)

    if len(md_rows) >= 2:
        n_cols = max(len(r) for r in md_rows)
        cells = []
        for r_idx, row in enumerate(md_rows):
            for c_idx, text in enumerate(row):
                cells.append(
                    CanonicalTableCell(
                        row=r_idx,
                        col=c_idx,
                        text=text,
                        bbox=full_box,
                        confidence=1.0,
                        is_header=(r_idx == 0),
                    )
                )
        headers = (md_rows[0] + [""] * n_cols)[:n_cols]
        out.append(
            CanonicalTable(
                table_id=f"p{page_num}_vlm_t1",
                page_num=page_num,
                bbox=full_box,
                n_rows=len(md_rows),
                n_cols=n_cols,
                cells=cells,
                headers=headers,
            )
        )
    return out


class PaddleOcrVlClient:
    """HTTP client targeting a local loopback `llama-server` running PaddleOCR-VL-1.6 / 1.5."""

    def __init__(
        self,
        base_url: str,
        *,
        version: VlmVersion = "1.6",
        load_seconds: float = 0.0,
        vram_mb_after_load: int | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.version = version
        self.load_seconds = load_seconds
        self.vram_mb_after_load = vram_mb_after_load

    def read_page(
        self,
        bgr_image: np.ndarray,
        *,
        task: VlmTask = "ocr",
        page_num: int = 1,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        max_side: int = DEFAULT_MAX_SIDE,
        timeout: float = 600,
        local_only: bool = False,
    ) -> VlmReadResult:
        prompt = TASK_PROMPTS[task]
        data_url = encode_image_data_url(bgr_image, max_side=max_side)
        body = {
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": data_url}},
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
            "temperature": 0,
            "max_tokens": max_tokens,
        }
        req = urllib.request.Request(
            f"{self.base_url}/v1/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        t0 = time.perf_counter()
        if local_only:
            import httpx
            from urllib.parse import urlsplit

            url = urlsplit(self.base_url)
            if url.scheme != "http" or url.hostname != "127.0.0.1" or url.username or url.path or not url.port:
                raise ValueError("Loopback endpoint required")
            with httpx.Client(trust_env=False, follow_redirects=False, timeout=timeout) as client:
                response = client.post(req.full_url, content=req.data, headers={"Content-Type": "application/json"})
                response.raise_for_status()
                reply = response.json()
        else:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                reply = json.load(resp)
        elapsed = time.perf_counter() - t0
        text = (reply["choices"][0]["message"]["content"] or "").strip()
        timings = reply.get("timings") or {}
        out_tokens = timings.get("predicted_n")
        rep = repeated_line_share(text)
        h, w = bgr_image.shape[:2]
        tables = parse_vlm_tables(text, page_num=page_num, page_size=(float(w), float(h))) if task == "table" else []
        return VlmReadResult(
            version=self.version,
            task=task,
            text=text,
            seconds=round(elapsed, 3),
            prompt_tokens=timings.get("prompt_n"),
            prompt_ms=round(float(timings["prompt_ms"]), 1) if timings.get("prompt_ms") is not None else None,
            output_tokens=out_tokens,
            output_tokens_per_second=(
                round(float(timings["predicted_per_second"]), 2)
                if timings.get("predicted_per_second") is not None
                else None
            ),
            repeated_line_share=rep,
            looped=rep >= REPEATED_LINES_THRESHOLD,
            cut_off=(out_tokens is not None and int(out_tokens) >= max_tokens),
            tables=tables,
        )


def _query_gpu_vram_mb() -> int | None:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if out.returncode == 0 and out.stdout.strip():
            return int(float(out.stdout.strip().splitlines()[0]))
    except (FileNotFoundError, subprocess.SubprocessError, ValueError):
        pass
    return None


@contextmanager
def start_paddleocr_vl_server(
    version: VlmVersion = "1.6",
    *,
    port: int = 8097,
    on_gpu: bool = True,
    context_tokens: int = DEFAULT_CONTEXT_TOKENS,
    repo_root: Path = REPO_ROOT,
) -> Iterator[PaddleOcrVlClient]:
    """Launch a private local `llama-server` for PaddleOCR-VL on `127.0.0.1:<port>` and tear it down cleanly."""
    artifacts = resolve_vlm_artifacts(version, repo_root=repo_root)
    if not artifacts.installed:
        raise FileNotFoundError(
            f"Berkas GGUF {artifacts.label} belum tersedia: {artifacts.model_path} / {artifacts.mmproj_path}"
        )
    server_exe = repo_root / "bin" / "llama-cpp" / "llama-server.exe"
    if not server_exe.is_file():
        raise FileNotFoundError(f"llama-server.exe belum tersedia di {server_exe}")

    cmd = [
        str(server_exe),
        "--model",
        str(artifacts.model_path),
        "--mmproj",
        str(artifacts.mmproj_path),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--n-gpu-layers",
        "99" if on_gpu else "0",
        "--ctx-size",
        str(context_tokens),
        "--parallel",
        "1",
        "--fit",
        "off",
        "--temp",
        "0",
    ]
    if not on_gpu:
        cmd += ["--device", "none", "--no-mmproj-offload"]

    baseline = _query_gpu_vram_mb()
    t0 = time.perf_counter()
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + START_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"llama-server gagal memuat {artifacts.label} (exit={proc.returncode})")
            try:
                with urllib.request.urlopen(f"{url}/health", timeout=2) as resp:
                    if json.load(resp).get("status") == "ok":
                        break
            except (urllib.error.URLError, OSError, ValueError):
                time.sleep(0.5)
        else:
            raise RuntimeError(f"llama-server {artifacts.label} tidak siap dalam {START_TIMEOUT_SECONDS} detik")

        after = _query_gpu_vram_mb()
        vram_delta = (after - baseline) if (after is not None and baseline is not None) else None
        yield PaddleOcrVlClient(
            url,
            version=version,
            load_seconds=round(time.perf_counter() - t0, 2),
            vram_mb_after_load=vram_delta,
        )
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
