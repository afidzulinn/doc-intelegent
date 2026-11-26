"""Render the local documentation login, Swagger UI, and Swagger Editor shell."""

from html import escape

from fastapi import Request
from fastapi.responses import HTMLResponse

STYLE = """
body { margin: 0; background: #fafafa; color: #202936; font: 16px/1.5 system-ui, sans-serif; }
.portal-header { background: #142232; color: white; padding: 12px 24px; }
.portal-header nav { display: flex; align-items: center; flex-wrap: wrap; gap: 18px; }
.portal-header a { color: #cae6ff; }
.portal-header form { margin: 0 0 0 auto; }
.portal-note { margin: 0; padding: 10px 24px; background: #e9f1f8; }
.login { max-width: 380px; margin: 72px auto; padding: 24px; }
.login label { display: block; margin: 14px 0 4px; }
.login input { box-sizing: border-box; display: block; width: 100%; padding: 8px; font: inherit; }
.login button { margin-top: 18px; }
button.portal-button { border: 1px solid #8eabc8; background: #eef6ff; border-radius: 4px; padding: 6px 12px; cursor: pointer; }
.login-error { color: #9e1d29; }
"""


def path_for(request: Request, name: str, **params: str) -> str:
    return escape(request.url_for(name, **params).path, quote=True)


def _page(title: str, content: str, *, assets: str = "", status_code: int = 200) -> HTMLResponse:
    return HTMLResponse(
        f"""<!doctype html>
<html lang="id">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title} · DocIntel</title>
  <style>{STYLE}</style>
</head>
<body>{content}{assets}</body>
</html>""",
        status_code=status_code,
    )


def login_page(request: Request, *, error: str = "", status_code: int = 200) -> HTMLResponse:
    message = f'<p class="login-error" role="alert">{escape(error)}</p>' if error else ""
    return _page("Masuk Swagger", f"""
<main class="login">
  <h1>Masuk ke Swagger</h1>
  <p>Gunakan akun lokal yang diberi akses dokumentasi.</p>
  {message}
  <form method="post" action="{path_for(request, 'docs_sign_in')}">
    <label for="username">Username</label>
    <input id="username" name="username" autocomplete="username" required>
    <label for="password">Password</label>
    <input id="password" name="password" type="password" autocomplete="current-password" required>
    <button class="portal-button" type="submit">Masuk</button>
  </form>
</main>""", status_code=status_code)


def swagger_page(request: Request, *, editor: bool, can_edit: bool) -> HTMLResponse:
    spec_url = path_for(request, "docs_schema")
    title = "Swagger Editor" if editor else "Swagger UI"
    edit_link = f'<a href="{path_for(request, "docs_editor")}">Swagger Editor</a>' if can_edit and not editor else ""
    header = f"""
<header class="portal-header">
  <nav aria-label="Dokumentasi">
    <strong>DocIntel</strong>
    <a href="{path_for(request, 'docs_viewer')}">Swagger UI</a>
    {edit_link}
    <a href="{spec_url}">OpenAPI JSON</a>
    <form method="post" action="{path_for(request, 'docs_sign_out')}">
      <button class="portal-button" type="submit">Keluar</button>
    </form>
  </nav>
</header>"""

    asset_route = "docs_editor_asset" if editor else "docs_asset"
    if editor:
        styles = ("swagger-editor.css",)
        scripts = (
            "react.production.min.js", "react-dom.production.min.js", "editor-compat.js",
            "swagger-editor.js", "editor.js",
        )
        panel = f'<div id="swagger-editor" data-spec-url="{spec_url}"></div>'
        note = "Edit draf di browser dan ekspor melalui menu File. Skema API aktif berasal dari kode aplikasi."
    else:
        styles = ("swagger-ui.css",)
        scripts = ("swagger-ui-bundle.js", "viewer.js")
        interactive = str(can_edit).lower()
        panel = f'<div id="swagger-root" data-spec-url="{spec_url}" data-interactive="{interactive}"></div>'
        note = (
            "Untuk menjalankan endpoint, ambil token dari autentikasi API dan tempel di Authorize."
            if can_edit else "Anda memiliki akses viewer untuk membaca spesifikasi."
        )

    assets = "".join(
        f'<link rel="stylesheet" href="{path_for(request, asset_route, asset=name)}">' for name in styles
    ) + "".join(
        f'<script src="{path_for(request, asset_route, asset=name)}"></script>' for name in scripts
    )
    return _page(title, f'{header}<p class="portal-note">{note}</p><main>{panel}</main>', assets=assets)
