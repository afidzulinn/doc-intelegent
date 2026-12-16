"""Browser test for an isolated disposable test workspace on 18787. Adds synthetic data only."""
from pathlib import Path
from uuid import uuid4

import fitz
from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:18787"


def sample() -> bytes:
    with fitz.open() as pdf:
        page = pdf.new_page()
        for n in range(4):
            page.insert_text((45, 80+n*32), "Dokumen uji untuk pemeriksaan sistem lokal dan antrean pemrosesan.", fontsize=14)
        page.insert_text((45, 245), "Departemen: Operasi", fontsize=14)
        raster = page.get_pixmap(dpi=140).tobytes("png")
        page = pdf.new_page()
        page.insert_image(page.rect, stream=raster)
        return pdf.tobytes()


def check():
    with sync_playwright() as playwright:
        channel = None if Path(playwright.chromium.executable_path).exists() else "chrome"
        browser = playwright.chromium.launch(channel=channel, headless=True, args=["--disable-gpu"])
        page = browser.new_page(viewport={"width":1440, "height":860})
        page.set_default_timeout(15000)
        errors = []
        page.on("pageerror", lambda _: errors.append("exception"))
        page.on("response", lambda r: errors.append(r.status) if r.status >= 400 else None)
        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(URL+"/") else route.abort())

        def click(name):
            page.get_by_role("button", name=name, exact=True).click()

        def verify_layout():
            page.locator(".wf-card").first.wait_for()
            page.wait_for_timeout(400)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not page.locator('input[type="password"]').count()

        def configure(manual):
            click("Aturan")
            page.locator('[name="team"]').fill("Operasi" if manual else "")
            page.locator('[name="queue"]').fill("operasi" if manual else "lokal")
            page.locator('[name="labels"]').fill("Departemen" if manual else "")
            page.locator('[name="manual"]').set_checked(manual)
            click("Simpan aturan")
            page.get_by_text("Tersimpan untuk pemrosesan berikutnya.").wait_for()
            click("Dokumen")

        try:
            page.goto(URL+"/")
            page.locator(".wf-live").wait_for()
            verify_layout()
            print("PASS direct access", flush=True)
            configure(True)
            name = "test-"+uuid4().hex[:8]+".pdf"
            page.locator('input[type="file"]').first.set_input_files(
                {"name":name, "mimeType":"application/pdf", "buffer": sample()})
            page.get_by_text("Menunggu tinjauan", exact=True).wait_for(timeout=175000)
            assert page.locator(".wf-page").count()==2
            assert page.locator('.wf-card[data-visited=true][data-stage="ocr"]').count()==1
            assert page.locator('.wf-card[data-visited=true][data-stage="text"]').count()==1
            assert page.locator('.wf-card[data-visited=true][data-stage="layout"]').count()==1
            assert page.locator('.wf-card[data-stopped=true][data-stage="review"]').count()==1
            assert page.get_by_text("Unduh JSON").count()==0
            click("Keluaran")
            assert not page.locator(".wf-add").filter(has_text=name).count()
            click("Dokumen")
            click("Periksa jejak dan bukti")
            page.locator("#flow-document").wait_for()
            page.locator(".flow-canvas").wait_for()
            click("Kembali ke kanvas")
            page.get_by_text("Menunggu tinjauan", exact=True).wait_for()
            page.get_by_label("Saya sudah memeriksa bukti sumber").check()
            click("Setujui dan teruskan")
            page.get_by_text("Disetujui petugas", exact=True).wait_for()
            assert page.locator('.wf-card[data-visited=true][data-stage="ready"]').count()==1
            assert page.get_by_text("Unduh JSON").count()==1
            click("Keluaran")
            page.locator(".wf-add").filter(has_text=name).filter(has_text="operasi").click()
            page.get_by_text("Disetujui petugas", exact=True).wait_for()
            print("PASS two page native + OCR, layout, rules, review, release and outbox", flush=True)
            configure(False)
            click("Simulasi")
            click("Uji alur")
            page.locator(".wf-record").first.wait_for()
            click("Proses berkas")
            page.get_by_text("Disetujui petugas", exact=True).wait_for()
            for width in (1280,1024,390):
                page.set_viewport_size({"width":width, "height":844})
                page.reload()
                verify_layout()
                if width < 780:
                    click("Proses berkas")
                page.locator(".wf-live").wait_for()
            assert not errors, errors
            print("PASS simulation separate from actual run, tablet and mobile")
        finally:
            browser.close()


if __name__ == "__main__":
    check()
