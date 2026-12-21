"""Make a portable source bundle for Docker. Never walk data, credentials or model directories."""
from __future__ import annotations

from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from scripts.build_workflow_atlas import ARCH, DIAGRAMS, ROOT

BUNDLE = ROOT / "dist" / "docintel-local.zip"
SYSTEMS = ("windows", "linux", "macos")
SLIDES = "docs/workflow/OCR-benchmark-datauji-Eximbank-V.3"
REQUIRED = (
    ".dockerignore", "Dockerfile", "pyproject.toml", "alembic.ini", "compose.local.yaml",
    "compose.gpu.yaml", "compose.qwen.yaml", "deploy/prepare_qwen.py", "start.cmd", "start.sh", "deploy/gpu_probe.py",
    "deploy/prepare_onnx.py", "deploy/runtime.py", "deploy/check_stack.py", "deploy/requirements.py",
    "web/index.html", "web/tsconfig.json", "web/vite.config.ts", "web/package.json", "web/package-lock.json",
    "web/scripts/check_workspace.py", "web/scripts/check_studio.py", "web/scripts/check_formats.py",
    "swagger_portal/package.json", "swagger_portal/package-lock.json",
    "docs/workflow/index.html", "docs/workflow/studio.html", "docs/workflow/README.md", "docs/workflow/agentic-ocr.png",
    "docs/panduan/panduan-docintel.pdf", "docs/panduan/latihan-docintel.pdf", "docs/qwen-vl.md",
    "docs/agentic-ocr/alur-dokumen-umum.md", "docs/agentic-ocr/baca-ulang-vlm.md",
    "compose.vlm.yaml", "deploy/prepare_vlm.py",
    "docs/kolom-dokumen.csv", "docs/instalasi-gpu.md", "docs/panduan/instalasi-gpu.pdf",
    "docs/instalasi-luring.md",
    *(f"docs/instalasi-{system}.md" for system in SYSTEMS),
    *(f"docs/panduan/instalasi-{system}.pdf" for system in SYSTEMS),
    "setup-gpu.cmd", "setup-gpu.sh", "deploy/verify_gpu.py",
    SLIDES + ".pdf", SLIDES + ".pptx",
)


def bundle_files() -> list[Path]:
    files = [ROOT / path for path in REQUIRED]
    files.extend(ROOT / ARCH / (key + ".html") for key in DIAGRAMS)
    for folder, patterns in (("app", ("**/*.py",)), ("migrations", ("**/*.py",)),
                             ("web/src", ("**/*.ts", "**/*.tsx", "**/*.css")),
                             ("swagger_portal", ("*.js",))):
        for pattern in patterns:
            files.extend((ROOT / folder).glob(pattern))
    for file in files:
        if not file.is_file() or file.resolve() != file or not file.is_relative_to(ROOT):
            raise ValueError(f"Unsafe or missing file: {file.name}")
    return sorted(files)


def main() -> None:
    files = bundle_files()
    BUNDLE.parent.mkdir(exist_ok=True)
    with ZipFile(BUNDLE, "w", compression=ZIP_DEFLATED, compresslevel=8) as out:
        for path in files:
            out.write(path, "docintel-local/" + path.relative_to(ROOT).as_posix())
        out.writestr("docintel-local/MULAI.txt", (
            "DocIntel Lokal | Docker Compose\n\n"
            "Pilih panduan untuk sistem operasi Anda. PDF berisi langkah cepat dan Markdown memuat perintah lengkap.\n"
            "Windows 11    docs/panduan/instalasi-windows.pdf    docs/instalasi-windows.md\n"
            "Linux         docs/panduan/instalasi-linux.pdf      docs/instalasi-linux.md\n"
            "macOS         docs/panduan/instalasi-macos.pdf      docs/instalasi-macos.md\n"
            "Untuk pemasangan CPU tanpa internet, ikuti docs/instalasi-luring.md.\n\n"
            "Server Ubuntu atau PC Windows 11 dengan GPU NVIDIA\n"
            "Baca docs/panduan/instalasi-gpu.pdf dan docs/instalasi-gpu.md. Siapkan Docker dan driver.\n"
            "Dari folder ini, untuk instalasi baru dengan internet jalankan satu perintah sesuai OS.\n"
            "Windows PowerShell    .\\setup-gpu.cmd\n"
            "Ubuntu                sh ./setup-gpu.sh\n"
            "Tambahkan --check untuk memeriksa layanan aktif. Tambahkan --offline hanya jika semua image dan model tersedia.\n"
            "Mode ini mewajibkan GPU untuk OCR. Qwen3-VL memakai CPU. Setelah berhasil, buka http://127.0.0.1:8787/#/alur\n"
            "Jangan membuka port ke LAN atau internet. Gunakan terowongan SSH sesuai panduan untuk server.\n\n"
            "Alternatif jika OCR boleh berjalan di CPU\n"
            "Baca docs/panduan/panduan-docintel.pdf dan gunakan docs/panduan/latihan-docintel.pdf di ruang latihan.\n"
            "Untuk instalasi dengan internet, pilih satu perintah. Peluncur menyiapkan OCR, Qwen dan proyektor.\n"
            "Windows PowerShell    .\\start.cmd auto --setup-qwen\n"
            "Linux x86-64          sh ./start.sh auto --setup-qwen\n"
            "macOS dan Linux ARM64 sh ./start.sh cpu --setup-qwen\n"
            "Berkas model disiapkan di tiap PC. Untuk pemakaian selanjutnya ganti --setup-qwen dengan --offline.\n"
            "Periksa device, fallback_reason dan qwen.status di http://127.0.0.1:8787/ready. Baca docs/qwen-vl.md.\n"
            "Buka http://127.0.0.1:8787/#/alur tanpa login. Gunakan hanya pada komputer tepercaya.\n"
            "Bahasa awal dashboard adalah Indonesia. Pilih EN untuk bahasa Inggris atau ID untuk bahasa Indonesia.\n"
            "Di Proses dokumen, pilih berkas dan periksa hasil. Lihat docs/agentic-ocr/alur-dokumen-umum.md.\n"
            "Buka Studio alur, lalu Aturan untuk melihat status Qwen serta mengatur validasi dan tujuan lokal.\n"
            "Baca docs/workflow/README.md untuk pemasangan tanpa internet dan pemulihan.\n"
            "Buka docs/workflow/index.html untuk diagram, presentasi dan percobaan kanvas.\n"
            "Indeks menjelaskan repositori lengkap. Paket instalasi hanya memuat kode untuk menjalankan Docker.\n"
        ))
    print(BUNDLE.name, len(files) + 1, "files")


if __name__ == "__main__":
    main()
