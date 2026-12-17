"""Build the offline project atlas. No source bodies or private files go into the page."""
from __future__ import annotations

import ast
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs" / "workflow"
ARCH = ".archify/architecture-docintel-20261216-101344"
AREAS = ("app", "scripts", "web", "swagger_portal", "migrations", "tests", "deploy")
TYPES = (".py", ".ts", ".tsx", ".mjs", ".js", ".css", ".html", ".mako")
CONFIG = ("Dockerfile", ".dockerignore", "compose.local.yaml", "docker-compose.yml",
          "compose.gpu.yaml", "start.cmd", "start.sh",
          "alembic.ini", "pyproject.toml", "web/package.json", "web/tsconfig.json",
          "swagger_portal/package.json")

# File references used by launchers, templates and build tools outside import statements.
WIRING = {
    "Dockerfile": ["deploy/requirements.py", "pyproject.toml", "web/package.json",
                   "swagger_portal/package.json", "deploy/runtime.py", "deploy/gpu_probe.py", ".dockerignore"],
    "compose.local.yaml": ["Dockerfile", "deploy/prepare_onnx.py", "deploy/runtime.py"],
    "compose.gpu.yaml": ["compose.local.yaml", "Dockerfile", "deploy/gpu_probe.py"],
    "start.cmd": ["compose.local.yaml", "compose.gpu.yaml"],
    "start.sh": ["compose.local.yaml", "compose.gpu.yaml"],
    "alembic.ini": ["migrations/env.py"],
    "web/package.json": ["web/vite.config.ts", "web/tsconfig.json", "web/scripts/preview.mjs"],
    "web/scripts/preview.mjs": ["web/src/workflow/preview.tsx"],
    "app/routes/swagger.py": ["swagger_portal/" + f for f in ("editor.js", "editor-compat.js", "viewer.js")],
    "app/db.py": ["alembic.ini"],
    "scripts/build_workflow_atlas.py": ["scripts/workflow_atlas.html"],
    "scripts/package_local.py": ["compose.local.yaml", "compose.gpu.yaml", "start.cmd", "start.sh", "Dockerfile"],
}
WEB_IMPORT = re.compile(r"""(?:\bfrom\s*|\bimport\s*(?:\(\s*)?|@import\s+|src\s*=\s*)["']([./][^"']+)["']""")
DIAGRAMS = {"dokumen": "Dari unggahan ke data", "mutu": "Tinjauan dan rilis",
            "antarmuka": "Kanvas dan API", "adaptif": "OCR adaptif", "benchmark": "Pengukuran"}


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, encoding="utf-8")


def inventory() -> list[str]:
    paths = git("ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *AREAS, *CONFIG)
    return sorted({path for path in paths.split("\0")
                   if (path in CONFIG or path.endswith(TYPES))
                   and not path.startswith("app/web_static/")
                   and "node_modules" not in PurePosixPath(path).parts
                   and (ROOT / path).is_file() and not (ROOT / path).is_symlink()})


def python_refs(path: str, source: str, modules: dict[str, str]):
    package = path.split("/")[:-1]
    for node in ast.walk(ast.parse(source, filename=path)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            parts = package[:len(package) - node.level + 1] if node.level else []
            if node.module:
                parts += node.module.split(".")
            names = [".".join(parts)] + [".".join(parts + [alias.name]) for alias in node.names]
        else:
            continue
        for name in names:
            if name in modules:
                yield modules[name], node.lineno


def web_refs(path: str, source: str, paths: set[str]):
    for match in WEB_IMPORT.finditer(source):
        raw = match[1]
        rel = "web/" + raw.lstrip("/") if raw.startswith("/") else posixpath.join(posixpath.dirname(path), raw)
        base = posixpath.normpath(rel)
        for suffix in ("", ".ts", ".tsx", ".js", ".css", "/index.ts", "/index.tsx"):
            if base + suffix in paths:
                yield base + suffix, source.count("\n", 0, match.start()) + 1
                break


def index() -> dict:
    paths = set(inventory())
    modules = {path[:-3].replace("/", ".").removesuffix(".__init__"): path for path in paths if path.endswith(".py")}
    changed = set(git("diff", "--name-only", "-z", "HEAD", "--", *AREAS, *CONFIG).split("\0"))
    changed.update(git("ls-files", "-z", "--others", "--exclude-standard", "--", *AREAS, *CONFIG).split("\0"))
    nodes = {}
    for path in sorted(paths):
        source = (ROOT / path).read_text("utf-8-sig")
        if path.endswith(".py"):
            refs = python_refs(path, source, modules)
        elif path.endswith((".ts", ".tsx", ".js", ".css", ".mjs", ".html")):
            refs = web_refs(path, source, paths)
        else:
            refs = ()
        edges = {}
        for target, line in refs:
            if target != path:
                edges[target] = min(edges.get(target, line), line)
        for target in WIRING.get(path, ()):
            if target not in paths:
                raise ValueError(f"Missing launch reference {target}")
            edges.setdefault(target, None)
        nodes[path] = {"lines": len(source.splitlines()), "local": path in changed, "out": dict(sorted(edges.items()))}
    diagrams = []
    for key, title in DIAGRAMS.items():
        base = ROOT / ARCH / key
        spec = json.loads(base.with_suffix(".json").read_text("utf-8"))
        if not base.with_suffix(".html").is_file():
            raise FileNotFoundError(key)
        diagrams.append([title, "../../" + ARCH + "/" + key + ".html", spec["meta"]["repository"]["revision"][:7]])
    return {"files": nodes, "revision": git("rev-parse", "--short", "HEAD").strip(), "diagrams": diagrams}


def main() -> None:
    data = index()
    template = Path(__file__).with_name("workflow_atlas.html").read_text("utf-8")
    payload = json.dumps(data, ensure_ascii=True, separators=(",", ":")).replace("<", r"\u003c")
    OUTPUT.mkdir(exist_ok=True, parents=True)
    (OUTPUT / "index.html").write_text(template.replace("/*ATLAS_DATA*/", payload), "utf-8")
    print(len(data["files"]), "files", sum(len(n["out"]) for n in data["files"].values()), "links")


if __name__ == "__main__":
    main()
