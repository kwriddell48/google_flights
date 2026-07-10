import time
from playwright.sync_api import Playwright, sync_playwright  # type: ignore[reportMissingImports]


def run(playwright: Playwright) -> None:
    browser = playwright.chromium.launch(headless=False)
    context = browser.new_context()
    page = context.new_page()
    #page.goto("https://www.emirates.com/us/english/")
    page.goto("https://www.emirates.com")
    page.get_by_role("button", name="Accept").click()
    page.get_by_role("link", name="Advanced search: multi-city,").click()
    page.locator("#auto-suggest_3_label").click()
    page.locator("#auto-suggest_3").fill("dubai")
    page.get_by_test_id("options_0").click()
    page.get_by_text("Departing").first.click()
    page.get_by_role("link", name="Move forward to switch to the").click()
    page.get_by_role("link", name="Move forward to switch to the").click()
    page.get_by_label("Sunday, September 13,").get_by_text("13").click()
    page.locator("#auto-suggest_5_label").click()
    page.locator("#auto-suggest_5").fill("cpt")
    page.get_by_test_id("options_0").click()
    page.get_by_label("Wednesday, September 16,").get_by_text("16").click()
    page.get_by_role("button", name="Add a flight").click()
    page.locator("#auto-suggest_6").fill("jnb")
    page.get_by_test_id("options_0").click()
    page.locator("#auto-suggest_7").click()
    page.locator("#auto-suggest_7").fill("chicago")
    page.get_by_test_id("options_0").click()
    page.get_by_label("Tuesday, September 29,").get_by_text("29").click()
    page.locator(".focusout-button.link.call-to-action-icon").click()
    page.get_by_role("button", name="Increase number of Adult").click()
    page.get_by_text("Class", exact=True).click()
    page.get_by_role("option", name="Business Class,").click()
    page.get_by_role("button", name="Search flights").click()

    # ---------------------
    time.sleep(20)
    context.close()
    browser.close()


with sync_playwright() as playwright:
    run(playwright)
