"""Offline acceptance checks against npm run studio. No credentials, GPU, API or model."""
import argparse
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]


def check(output: Path) -> None:
    with sync_playwright() as playwright:
        channel = None if Path(playwright.chromium.executable_path).exists() else "chrome"
        browser = playwright.chromium.launch(channel=channel, headless=True, args=["--disable-gpu"])
        page = browser.new_page(viewport={"width": 1440, "height": 860}, offline=True)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.set_default_timeout(5000)
        page.goto((ROOT / "docs/workflow/studio.html").as_uri())
        def button(label):
            return page.get_by_role("button", name=label, exact=True)
        def click(label):
            button(label).click()
        def capture(label):
            page.wait_for_timeout(350)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.screenshot(path=str(output/(label+".png")))
        def run(verdict):
            click("Uji alur")
            assert page.get_by_role("status").filter(has_text=verdict).first.is_visible()
        def node(key):
            return page.locator(f'.react-flow__node[data-id="{key}"]')
        try:
            node("input").wait_for()
            assert page.locator("html").get_attribute("lang") == "en"
            assert button("English").get_attribute("aria-pressed") == "true"
            assert "Orchestrator" in node("input").inner_text()
            capture("studio")
            click("Bahasa Indonesia")
            assert "Orkestrator" in node("input").inner_text()
            assert node("input").get_attribute("aria-label") == "Orkestrator"
            assert "Studio alur" in page.title()
            run("Menunggu tinjauan")
            assert page.locator(".wf-record").count() == 8
            click("English")
            assert page.locator(".wf-record").count() == 8
            assert page.get_by_text("Awaiting review", exact=True).first.is_visible()
            click("Bahasa Indonesia")
            capture("trace")
            click("Skenario")
            click("Digital")
            page.locator("select").first.select_option("pass")
            run("Siap digunakan")
            assert page.locator(".wf-record").count() == 7
            capture("ready")
            click("Skenario")
            click("Pindai")
            page.get_by_label("Model OCR tersedia").uncheck()
            run("Proses terhenti")
            capture("blocked")
            click("Tambah tahap")
            page.locator(".wf-add").first.click()
            node("adaptive").wait_for()
            capture("adaptive")
            click("Urungkan")
            node("adaptive").wait_for(state="hidden")
            click("Ulangi")
            node("adaptive").wait_for()
            click("Tambah tahap")
            page.locator(".wf-add").last.drag_to(page.locator(".wf-board"),target_position={"x":735,"y":90})
            node("export").wait_for()
            click("Rapikan dan hubungkan")
            page.wait_for_timeout(350)
            box = node("text").bounding_box()
            page.mouse.move(box["x"]+42,box["y"]+25)
            page.mouse.down()
            page.mouse.move(box["x"]+80,box["y"]+75,steps=10)
            page.mouse.up()
            page.wait_for_timeout(250)
            assert abs(node("text").bounding_box()["y"]-box["y"])>10
            node("input").click()
            page.locator(".wf-check input").first.uncheck()
            run("Proses terhenti")
            click("Pulihkan sambungan")
            page.reload()
            node("export").wait_for()
            assert page.locator(".wf-card").count()==11
            assert button("Bahasa Indonesia").get_attribute("aria-pressed") == "true"
            click("Mode gelap")
            capture("dark")
            with page.expect_download() as download:
                click("Unduh rancangan JSON")
            assert download.value.suggested_filename.endswith(".json")
            page.set_viewport_size({"width":390,"height":844})
            page.evaluate("localStorage.clear()")
            page.reload()
            node("input").wait_for()
            assert button("English").get_attribute("aria-pressed") == "true"
            capture("mobile")
            click("Bahasa Indonesia")
            click("Buka skenario")
            click("Digital")
            run("Menunggu tinjauan")
            capture("mobile-result")
            assert not errors, errors
            print("PASS desktop, branches, drag, connections, history, offline save, download, dark and mobile")
        except Exception:
            print("page errors", errors)
            capture("failure")
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT/".venv"/"studio-qa")
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    check(args.output)
