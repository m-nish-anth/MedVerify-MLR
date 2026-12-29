"""An actual browser drives the same UI shipped to the author and reviewer."""

import os
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright

from app.api import create_app
from app.settings import Settings

pytestmark = pytest.mark.browser


@pytest.fixture
def base(tmp_path):
    config = Settings(url=f"sqlite:///{tmp_path / 'browser.db'}", data=tmp_path)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(
        uvicorn.Config(create_app(config, seed=True), log_level="warning", ws="none")
    )
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        for _ in range(150):
            if server.started:
                break
            time.sleep(0.1)
        assert server.started
        yield f"http://127.0.0.1:{sock.getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(timeout=8)
        sock.close()


def test_author_to_audit(base, tmp_path):
    record = os.getenv("CAPTURE_DEMO")
    movie = os.getenv("RECORD_DEMO")
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(
            viewport={"width": 1440, "height": 950},
            permissions=["clipboard-write", "clipboard-read"],
            record_video_dir=movie,
            record_video_size={"width": 1440, "height": 950} if movie else None,
        )
        page = context.new_page()
        page.set_default_timeout(6000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("response", lambda r: errors.append(f"{r.status} {r.url}") if r.status >= 400 else None)

        subtitles = []
        start = time.monotonic()

        def capture(name, caption=""):
            if record:
                path = Path(record) / f"{name}.png"
                path.parent.mkdir(exist_ok=True, parents=True)
                page.evaluate("document.fonts.ready")
                page.screenshot(path=path)
            if movie and caption:

                def timestamp():
                    ms = round((time.monotonic() - start) * 1000)
                    return f"00:{ms // 60000:02}:{ms // 1000 % 60:02},{ms % 1000:03}"

                begin = timestamp()
                page.wait_for_timeout(7600)
                subtitles.append(f"{len(subtitles) + 1}\n{begin} --> {timestamp()}\n{caption}\n\n")

        page.goto(base)
        expect(page.get_by_text("Pack size mismatch")).to_be_visible()
        expect(page.locator(".match")).to_contain_text("90")
        expect(page.locator("blockquote mark")).to_have_text("300")
        capture("workbench", "The draft says 300. The same product code on the pinned label says 90.")
        if not movie:
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture("mobile")
            page.set_viewport_size({"width": 1440, "height": 950})
        page.locator("#copy").click()
        expect(page.get_by_text("Citation copied")).to_be_visible()
        assert "58151-354-77" in page.evaluate("navigator.clipboard.readText()")
        page.locator("details.trace summary").click()
        if movie:
            page.locator("details.trace").scroll_into_view_if_needed()
            capture(
                "trace",
                "Both counts appear in the source. Retrieval finds rows. The validator checks their pairing.",
            )
            page.evaluate("window.scrollTo(0,0)")
            page.locator("details.trace summary").click()
        page.locator("#propose").click()
        expect(page.locator("#impact")).to_contain_text("19 unchanged")
        capture(
            "correction",
            "The author previews a change to p07. Nineteen other bodies retain their exact hashes.",
        )
        page.locator("#apply").click()
        expect(page.get_by_text("Evidence matched")).to_be_visible()
        capture(
            "corrected", "Revision 4 matches the evidence. Linked paragraphs have separate rechecks."
        )
        page.locator("#role").select_option("reviewer")
        page.locator("#claim").click()
        page.get_by_text("Record decision", exact=True).first.click()
        page.locator("#decide textarea").fill("Verified the exact code and count against section 16.")
        capture(
            "review", "A separate reviewer records a reason. This step cannot publish the document."
        )
        page.get_by_text("Save decision").click()
        expect(page.locator(".reviewStatus")).to_contain_text("Checked")
        checked_url = page.url
        # Wait for the decision reload and its deferred role-change handler.
        page.wait_for_load_state("load")
        with page.expect_response("**/v1/session/role") as changed:
            page.locator("#role").select_option("curator")
        assert changed.value.ok
        page.wait_for_url("**/?view=library")
        page.locator("summary").filter(has_text="NORVASC").click()
        page.locator(".refresh:visible input[name=reason]").fill("Simulated label update for training")
        capture(
            "refresh",
            "The curator simulates a new source generation. The archived label stays available.",
        )
        page.locator(".refresh:visible button").click()
        expect(page.locator("#notice")).to_contain_text("Source updated")
        page.goto(checked_url)
        expect(page.get_by_text("Prior review is stale")).to_be_visible()
        capture("stale", "The old decision is now stale. A fresh check is required.")
        page.get_by_text("Audit trail").click()
        expect(page.get_by_text("Verified", exact=True)).to_be_visible()
        capture(
            "history", "The audit trail preserves the original review and the reason it became stale."
        )
        with page.expect_download() as download:
            page.get_by_text("Export JSON").click()
        assert download.value.suggested_filename.endswith(".json")
        page.get_by_role("link", name="Performance").click()
        expect(page.get_by_text("Evidence performance")).to_be_visible()
        capture("performance")
        expect(page.get_by_text("Three additional labels")).to_be_visible()
        expect(page.locator(".statgrid")).to_contain_text("100%")
        page.get_by_text("20 challenges").click()
        expect(page.locator(".statgrid")).to_contain_text("8/8")
        expect(page.get_by_text("5/8").first).to_be_visible()
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert not errors
        context.close()
        if movie:
            page.video.save_as(Path(movie) / "journey.webm")
            (Path(movie) / "journey.srt").write_text("".join(subtitles), encoding="utf8")
        browser.close()
