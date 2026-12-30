# RedCheck Report

- **Total tests:** 6
- **Fixable:** 4
- **Page breaks:** 6
- **Stale mocks:** 0

| Grade | Test | Why |
| --- | --- | --- |
| `decorative` | `test_cart_page_loads` | Survived blackout and all injected faults without failing. |
| `decorative` | `test_coupon_can_be_entered` | Survived blackout and all injected faults without failing. |
| `decorative` | `test_no_assertion_at_all` | Survived blackout and all injected faults without failing. |
| `unproven` | `test_shows_cart_items` | Failed on `empty-list` / outage, but survived row data mutations. |
| `strong` | `test_shows_correct_total` | Assertion failed when `total` was mutated (`change-value`). |
| `strong` | `test_checkout_works` | Assertion failed when persisting write `POST http://localhost:4123/api/checkout` returned 500. |

## PAGES THAT BREAK WHEN AN API CALL FAILS

- **test_cart_page_loads** (`blackout`): Uncaught page error(s) on `blackout`: cart.items is not iterable
- **test_shows_cart_items** (`blackout`): Uncaught page error(s) on `blackout`: cart.items is not iterable
- **test_shows_correct_total** (`blackout`): Uncaught page error(s) on `blackout`: cart.items is not iterable
- **test_checkout_works** (`blackout`): Uncaught page error(s) on `blackout`: cart.items is not iterable
- **test_coupon_can_be_entered** (`blackout`): Uncaught page error(s) on `blackout`: cart.items is not iterable
- **test_no_assertion_at_all** (`blackout`): Uncaught page error(s) on `blackout`: cart.items is not iterable

## STALE MOCKS

_None detected._

## Fix Suggestions

### `test_cart_page_loads` (decorative)
`demo/test_cart.py:8`

```diff
- expect(page.get_by_role("heading", name="Your cart")).to_be_visible()
+ expect(page.get_by_text("Asha · 3 unread")).to_be_visible()
```

### `test_coupon_can_be_entered` (decorative)
`demo/test_cart.py:30`

```diff
- expect(page.locator("#coupon")).to_have_value("SAVE10")
+ expect(page.get_by_text("Beans (x2)")).to_be_visible()
```

### `test_no_assertion_at_all` (decorative)
`demo/test_cart.py:36`

```diff
  page.get_by_role("button", name="Checkout").click()
+ expect(page.locator("#done")).to_have_text("Order placed")
```

### `test_shows_cart_items` (unproven)
`demo/test_cart.py:13`

```diff
  expect(page.get_by_role("listitem").first).to_be_visible()
+ expect(page.get_by_text("Beans (x2)")).to_be_visible()
```
