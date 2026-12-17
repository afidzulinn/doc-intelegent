"""Synthetic, in-memory upload checks for the isolated Docker QA instance only."""

from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import fitz
from PIL import Image
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:18787/"
EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".docx", ".xlsx"}
LINE = "Local document processing test for the shipping department and warehouse team."


def office_files():
    word = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    sheet = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    fixtures = {
        "docx": {"word/document.xml":
            f'<w:document xmlns:w="{word}"><w:body><w:p><w:r><w:t>{LINE}</w:t></w:r></w:p></w:body></w:document>'},
        "xlsx": {
            "xl/workbook.xml": f'<workbook xmlns="{sheet}"><sheets><sheet name="QA"/></sheets></workbook>',
            "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{sheet}"><sheetData><row><c r="A1" t="inlineStr">'
                f'<is><t>{LINE}</t></is></c></row></sheetData></worksheet>',
        },
    }
    for ext, parts in fixtures.items():
        buf = BytesIO()
        with ZipFile(buf, "w", compression=ZIP_DEFLATED) as files:
            for part, body in parts.items():
                files.writestr(part, body)
        yield ext, buf.getvalue(), ["text"]


def samples():
    yield from office_files()
    with fitz.open() as pdf:
        frames = []
        for n in range(2):
            page = pdf.new_page(width=600, height=290 + 60 * n)
            for line in range(3 + n):
                page.insert_text((36, 52 + 38 * line), LINE, fontsize=13)
            pix = page.get_pixmap(dpi=144, alpha=False)
            frames.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
        yield "pdf", pdf.tobytes(), ["text", "text"]
    for ext, codec in [("png", "PNG"), ("jpg", "JPEG"), ("webp", "WEBP")]:
        buf = BytesIO()
        frames[0].save(buf, format=codec)
        yield ext, buf.getvalue(), ["ocr"]
    buf = BytesIO()
    frames[0].save(buf, format="TIFF", compression="tiff_lzw", save_all=True, append_images=frames[1:])
    yield "tiff", buf.getvalue(), ["ocr", "ocr"]


def check():
    with sync_playwright() as pw:
        channel = None if Path(pw.chromium.executable_path).exists() else "chrome"
        browser = pw.chromium.launch(channel=channel, headless=True, args=["--disable-gpu"])
        page = browser.new_page(viewport={"width": 1440, "height": 860})
        page.set_default_timeout(20000)
        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(BASE) else route.abort())
        errors = []
        page.on("pageerror", lambda _: errors.append("exception"))

        def verify_picker(selector):
            accept = page.locator(selector).get_attribute("accept")
            assert EXTENSIONS.issubset(accept.split(","))

        def button(label):
            page.get_by_role("button", name=label, exact=True).click()

        try:
            page.goto(BASE)
            picker = '.wf-live input[type="file"]'
            verify_picker(picker)
            page.get_by_text("Supported formats", exact=True).click()
            assert page.get_by_text("DOCX and XLSX are converted", exact=False).is_visible()
            button("Bahasa Indonesia")
            assert page.get_by_text("Teks dan tabel DOCX", exact=False).is_visible()
            button("English")
            page.get_by_text("Supported formats", exact=True).click()

            for ext, content, expected in samples():
                name = "format-" + uuid4().hex[:8] + "." + ext
                with page.expect_response("**/api/v1/documents/batch") as upload:
                    page.locator(picker).set_input_files(
                        {"name": name, "mimeType": "application/octet-stream", "buffer": content})
                assert upload.value.status == 202, (ext, upload.value.status)
                meta = upload.value.json()["documents"][0]
                assert meta["page_count"] == len(expected)
                page.wait_for_function("""name => {
                    const selected = document.querySelector('.wf-live select option:checked');
                    return selected?.textContent.startsWith(name) && document.querySelector('.wf-live .wf-page');
                }""", arg=name, timeout=175000)
                rows = page.locator(".wf-page")
                assert rows.count() == len(expected)
                for i, lane in enumerate(expected):
                    row = rows.nth(i)
                    assert row.locator("b").inner_text().lower().startswith(lane), (ext, i + 1)
                    assert row.locator("span").first.inner_text().endswith(str(i + 1))
                    assert int(row.locator("span").last.inner_text().split()[0].replace(",", "")) > 0
                print("PASS", ext, "pages", len(expected), flush=True)

            # Invalid upload must show a localizable error without replacing the selected document.
            with page.expect_response("**/api/v1/documents/batch") as invalid:
                page.locator(picker).set_input_files(
                    {"name": "invalid.tif", "mimeType": "image/tiff", "buffer": b"II*\x00invalid"})
            assert invalid.value.status == 422
            page.get_by_text("The image is damaged or invalid.", exact=True).wait_for()
            button("Bahasa Indonesia")
            page.get_by_text("Gambar rusak atau tidak valid.", exact=True).wait_for()
            assert page.locator(".wf-page").count() == 2
            button("English")
            button("Document trace")
            verify_picker("#flow-upload")
            page.goto(BASE + "#/dokumen")
            verify_picker("#batch-upload-files")
            button("Preview pages")
            page.wait_for_function("document.querySelector('.evidence-preview-img')?.naturalHeight === 580")
            assert page.get_by_role("button", name="Previous page").is_disabled()
            with page.expect_response("**/pages/2/preview?version_id=*") as preview:
                button("Next page")
            assert preview.value.status == 200
            page.wait_for_function("document.querySelector('.evidence-preview-img')?.naturalHeight === 700")
            assert page.get_by_role("button", name="Next page").is_disabled()
            page.locator(".preview-navigation select").select_option("1")
            page.wait_for_function("document.querySelector('.evidence-preview-img')?.naturalHeight === 580")
            page.keyboard.press("Escape")
            button("Bahasa Indonesia")
            button("Pratinjau halaman")
            button("Halaman berikutnya")
            page.wait_for_function("document.querySelector('.evidence-preview-img')?.naturalHeight === 700")
            page.keyboard.press("Escape")
            button("English")
            button("Replace Version")
            verify_picker("#replace-version-file")
            assert not errors
            print("PASS bilingual rejection, versioned TIFF preview, document selection and four file pickers")
        finally:
            browser.close()


if __name__ == "__main__":
    check()
