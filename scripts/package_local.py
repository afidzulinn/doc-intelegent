"""Make a portable source bundle for Docker. Never walk data, credentials or model directories."""
from __future__ import annotations

from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from scripts.build_workflow_atlas import ARCH, DIAGRAMS, ROOT

BUNDLE = ROOT / "dist" / "docintel-local.zip"
SLIDES = "docs/workflow/OCR-benchmark-datauji-Eximbank-V.3"
REQUIRED = (
    ".dockerignore", "Dockerfile", "pyproject.toml", "alembic.ini", "compose.local.yaml",
    "deploy/prepare_onnx.py", "deploy/runtime.py", "deploy/check_stack.py", "deploy/requirements.py",
    "web/index.html", "web/tsconfig.json", "web/vite.config.ts", "web/package.json", "web/package-lock.json",
    "swagger_portal/package.json", "swagger_portal/package-lock.json",
    "docs/workflow/index.html", "docs/workflow/studio.html", "docs/workflow/README.md",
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
            "Buka terminal di folder ini dan jalankan perintah berikut untuk instalasi baru.\n"
            "docker compose -f compose.local.yaml run --rm --no-deps models\n"
            "docker compose -f compose.local.yaml up -d --build --wait\n"
            "Buka http://127.0.0.1:8787/#/alur tanpa login. Gunakan hanya pada komputer tepercaya.\n"
            "Pilih Proses berkas, lalu Aturan untuk mengatur validasi dan tujuan lokal.\n"
            "Baca docs/workflow/README.md untuk pemasangan tanpa internet dan pemulihan.\n"
            "Buka docs/workflow/index.html untuk diagram, presentasi dan percobaan kanvas.\n"
            "Indeks menjelaskan repositori lengkap. Paket instalasi hanya memuat kode untuk menjalankan Docker.\n"
        ))
    print(BUNDLE.name, len(files) + 1, "files")


if __name__ == "__main__":
    main()
