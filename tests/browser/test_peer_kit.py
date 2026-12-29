"""Synthetic worksheet controls exercise only. No participant data or saved study results."""

import json
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

pytestmark = pytest.mark.browser


@pytest.fixture
def worksheet():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(offline=True, viewport={"width": 390, "height": 844})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda req: errors.append(req.url) if req.url.startswith("http") else None)
        page.set_default_timeout(4000)
        page.clock.install()
        page.goto((Path(__file__).parents[2] / "docs" / "peer-session.html").as_uri())
        yield page
        browser.close()
        assert not errors


def test_consent_pause_and_withdrawal(worksheet):
    page = worksheet
    start = page.locator("#start")
    expect(start).to_be_disabled()
    expect(page.locator("#session")).to_be_hidden()
    page.locator("#consent").check()
    start.click()
    expect(page.locator("#next")).to_be_disabled()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.clock.fast_forward(3000)
    page.locator("#pause").click()
    elapsed = page.locator("#clock").inner_text()
    expect(page.locator("#active")).to_be_hidden()
    page.clock.fast_forward(60000)
    expect(page.locator("#clock")).to_have_text(elapsed)
    page.get_by_role("button", name="Resume").click()
    page.clock.fast_forward(3000)
    expect(page.locator("#clock")).not_to_have_text(elapsed)
    page.locator("#outcome").select_option("Incorrect")
    page.locator("#difficulty").select_option("Repeated attempts")
    page.locator("#next").click()
    page.locator("#stop").click()
    expect(start).to_be_disabled()
    expect(page.locator("#consent")).not_to_be_checked()
    expect(page.locator("#save")).to_be_hidden()
    assert page.evaluate("!localStorage.length && !sessionStorage.length")


def test_anonymous_download_requires_retention_consent(worksheet):
    page = worksheet
    page.locator("#consent").check()
    page.locator("#start").click()
    for _ in range(6):
        expect(page.locator("#next")).to_be_disabled()
        page.locator("#outcome").select_option("Skipped")
        page.locator("#difficulty").select_option("Unobserved")
        page.locator("#next").click()
    page.locator("#priority").select_option("None stated")
    page.locator("#next").click()
    expect(page.locator("#save")).to_be_disabled()
    page.locator("#retain").check()
    with page.expect_download() as downloaded:
        page.locator("#save").click()
    data = json.loads(downloaded.value.path().read_bytes())
    assert set(data) == {"protocol", "observations", "priority", "debrief_seconds", "active_seconds"}
    assert len({row["task"] for row in data["observations"]}) == 6
    for row in data["observations"]:
        assert set(row) == {"task", "seconds", "outcome", "difficulty"}
        assert row["outcome"] == "Skipped"
    assert data["active_seconds"] == data["debrief_seconds"] + sum(
        row["seconds"] for row in data["observations"]
    )
    page.locator("#discard").click()
    expect(page.locator("#start")).to_be_disabled()
    expect(page.locator("#summary li")).to_have_count(0)
