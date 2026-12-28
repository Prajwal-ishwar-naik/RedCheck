"""Playwright tests for the cart demo (matching examples/cart/tests/cart.spec.ts)."""

from playwright.sync_api import Page, expect

BASE_URL = "http://localhost:4123"


def test_cart_page_loads(page: Page) -> None:
    page.goto(BASE_URL)
    expect(page.get_by_role("heading", name="Your cart")).to_be_visible()


def test_shows_cart_items(page: Page) -> None:
    page.goto(BASE_URL)
    expect(page.get_by_role("listitem").first).to_be_visible()


def test_shows_correct_total(page: Page) -> None:
    page.goto(BASE_URL)
    expect(page.get_by_role("listitem")).to_have_count(2)
    expect(page.locator("#total")).to_have_text("42.00")


def test_checkout_works(page: Page) -> None:
    page.goto(BASE_URL)
    page.get_by_role("button", name="Checkout").click()
    expect(page.locator("#done")).to_have_text("Order placed")


def test_coupon_can_be_entered(page: Page) -> None:
    page.goto(BASE_URL)
    page.locator("#coupon").fill("SAVE10")
    expect(page.locator("#coupon")).to_have_value("SAVE10")


def test_no_assertion_at_all(page: Page) -> None:
    page.goto(BASE_URL)
    page.get_by_role("button", name="Checkout").click()
