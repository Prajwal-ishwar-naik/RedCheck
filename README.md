# RedCheck

<div align="center">

**Find the Playwright tests that look green in CI, but wouldn't catch a real bug if your backend caught fire.**

RedCheck is a mutation-testing CLI for **Playwright + pytest**.  
It quietly breaks your app's API responses, lists, booleans, and write endpoints underneath your tests—then tells you which tests actually noticed, which ones slept right through it, and how to fix the weak ones.

[Why RedCheck?](#why-redcheck) · [Quick start](#quick-start) · [Step-by-step walkthrough](#step-by-step-walkthrough-steps-0--9) · [Inside `report.html`](#inside-outputreporthtml) · [The 8 test grades](#the-8-test-grades) · [CLI reference](#cli-reference) · [Repository layout](#repository-layout)

</div>

---

## Why RedCheck?

Everyone loves a green test suite. The problem is that Playwright makes it very easy to write tests that *always* pass—even when the backend is returning `500`, the shopping cart is empty, or the total price is completely wrong.

Think about a test that just checks:

```python
expect(page.get_by_role("heading", name="Your cart")).to_be_visible()
```

Or a test that fills in a coupon box and checks that the input still holds what it just typed:

```python
page.locator("#coupon").fill("SAVE10")
expect(page.locator("#coupon")).to_have_value("SAVE10")
```

Neither test proves your app works. Both will stay happily green if `/api/cart` returns `500` or your checkout endpoint silently drops orders.

**RedCheck flips the question around:** instead of asking *"Did the test pass on a healthy app?"*, it asks *"Does the test fail when the app is broken?"*

> **The core rule:** A RedCheck test only earns a `strong` grade when it **fails** on a broken response or failed write. If it stays green while the API is broken, it isn't protecting anything.

---

## Quick start

You can try the entire pipeline locally in two minutes using the built-in cart demo (`demo/server.py` + `demo/test_cart.py`).

### 1. Set up Python & Playwright

Requires **Python 3.10+**, **pytest**, and **Playwright** with Chromium:

```bash
python3 -m venv .venv
source .venv/bin/activate

python3 -m pip install --upgrade pip
python3 -m pip install pytest pytest-playwright playwright
python3 -m playwright install chromium
```

### 2. Start the demo app

In **Terminal 1**, start the zero-dependency Python cart server on port `4123`:

```bash
python3 demo/server.py
```

Leave it running—you should see:

```text
Cart demo server listening on http://localhost:4123
```

### 3. Run RedCheck

In **Terminal 2**, run the full pipeline against the 6 sample tests:

```bash
python3 -m redcheck.cli run demo/test_cart.py
```

That single command runs the baseline, plans targeted faults, injects them, retries any setup glitches, confirms kills, grades every test, generates fix diffs, and writes `report.json`, `report.md`, and `report.html` into `output/`.

### 4. Open the visual report

```bash
open output/report.html        # macOS
xdg-open output/report.html    # Linux
```

---

## How the pipeline works

```text
  Your Playwright tests (untouched)
         │
         ▼
  1. Baseline Capture (2×) ──▶ Records API calls, JSON shapes, expect() calls,
         │                     visible UI text, and browser console errors.
         ▼
  2. Smart Fault Planner   ──▶ Links assertions to API fields, picks diverse
         │                     mutations (plus a full API blackout).
         ▼
  3. Fault Runner          ──▶ Intercepts browser traffic with context.route()
         │                     and mutates responses / fails writes in flight.
         ▼
  4. Retry & Confirm       ──▶ Retries lost setup runs; re-runs kills once
         │                     more to rule out random flakiness.
         ▼
  5. 8-Grade Classifier    ──▶ Assigns each test a grade + one-line reason.
         ▼
  6. Evidence & Reports    ──▶ Extracts diffs, page breaks, stale mocks, and
                               writes report.json / report.md / report.html.
```

### Step-by-step walkthrough (Steps 0 → 9)

Here is how the entire project is structured and what each step does:

- **Step 0 — Demo App & Test Suite (`demo/server.py`, `demo/test_cart.py`):**  
  A tiny, zero-dependency Python cart server on port `4123` (`/api/user`, `/api/notifications`, `/api/cart`, `/api/checkout`) paired with 6 Playwright tests—intentionally mixing strong tests (`test_shows_correct_total`, `test_checkout_works`), a partial test (`test_shows_cart_items`), and decorative tests (`test_cart_page_loads`, `test_coupon_can_be_entered`, `test_no_assertion_at_all`).

- **Step 1 — Core Rules & Grade Schema (`redcheck/core/shared.py`, `grades.py`, `runs.py`):**  
  Shared helpers that filter out auth/telemetry URLs, detect persisting write endpoints, extract clean JSON response shapes (`shape_of`), define the canonical 8 grades (`decorative` → `strong`), and provide run predicates (`killed`, `assertion_failed`, `is_lost`, `new_page_errors`).

- **Step 2 — 2× Baseline Recorder (`redcheck/capture/expect_wrap.py`, `baseline.py`, `pytest_plugin.py`):**  
  Hooks Playwright's `expect()` and `context.on("response")` via `-p redcheck.capture.pytest_plugin`. It runs your suite twice without editing any test file, recording API calls, JSON shapes, assertions, visible UI text, and browser `pageerror`s into `output/baseline.json`.

- **Step 3 — Smart Fault Planner (`redcheck/faults/planner.py`):**  
  Reads `output/baseline.json`, excludes unstable or zero-API tests, links assertions to specific JSON fields (`link_strength`), and schedules `blackout` plus up to 3 diverse targeted faults per test (`change-value`, `empty-list`, `change-rows`, `flip-booleans`, `fail-write`) in `output/plan.json`.

- **Step 4 — Fault Runner & Injection (`redcheck/faults/runner.py`, `pytest_plugin.py`):**  
  Intercepts browser network traffic with `context.route("**/*")`, returns `500` on `blackout` / `fail-write`, or fetches real responses and mutates JSON in flight (`apply_fault_to_json`), saving every outcome to `output/faults.json`.

- **Step 5 — Lost-Run Retry & Second-Look Confirmation (`redcheck/faults/lost.py`, `confirm.py`):**  
  `lost.py` retries any run that crashed in setup before the test body started (`bodyStarted == False`, `applied == 0`). `confirm.py` re-runs every killed fault once more (`confirmed: True/False`) to rule out random flakiness.

- **Step 6 — 8-Grade Engine (`redcheck/core/grader.py`, `report.py`):**  
  Applies the canonical 8-grade priority rules to `baseline.json`, `plan.json`, and `faults.json`, producing `output/grades.json` with `grade`, `rank`, `why`, `deciding_run`, and `K/S/L` counts.

- **Step 7 — Evidence, Fix Suggestions, Breaks & Stale Mocks (`evidence.py`, `suggest.py`, `breaks.py`, `mocks.py`):**  
  Builds per-test evidence, generates copy-paste `- / +` `expect(...)` diffs for fixable tests, flags uncaught frontend JS errors during outages (`PAGES THAT BREAK`), and compares recorded mocks against real API shapes (`output/analysis.json`).

- **Step 8 — HTML, Markdown, JSON & CI Summary (`reporter.py`, `summary.py`):**  
  Renders `output/report.json`, `output/report.md`, the interactive dark Orange & White `output/report.html` dashboard, and appends a compact Markdown summary to `GITHUB_STEP_SUMMARY`.

- **Step 9 — Unified CLI, Snapshots & UiPath Webhook (`cli.py`, `saved.py`, `changed.py`, `webhook.py`):**  
  Ties everything together under `python3 -m redcheck.cli` (`run`, `save`, `webhook`), supports `--changed` for Git-changed tests, `--fail-on weaker,decorative` for CI gates, and sends filtered `decorative`/`weak`/`breaks` alerts to UiPath Maestro.

---

## Inside `output/report.html`

`output/report.html` is a **self-contained, zero-CDN, dark glassmorphic Orange & White dashboard** designed so you can inspect an entire test suite in seconds.

![RedCheck Interactive HTML Report](docs/report.png)

Here is what you are looking at in the screenshot above (`6 tests · 4 fixable` from the cart demo):

### 1. The 8 Click-to-Filter KPI Cards

At the top of the page, 8 summary cards show how many tests landed in each grade (`Not Measurable`, `Decorative`, `Strong`, `Write-Gated`, `Weak`, `Unproven`, `No Data Check`, `Request Check`).

- **Click any card** to filter the test table down to just that grade (click again to clear).
- **Use the live search bar** right below the cards to filter tests in real time by test name or failure reason.

### 2. The `Grade | Test | Why` Table & Expandable Diagnostics

Every test gets one row showing its color-coded grade pill, test name, and a single-sentence explanation of what happened under mutation:

| Grade | Test | Kills | Why it earned that grade |
| --- | --- | --- | --- |
| `decorative` | `test_cart_page_loads` | `0/4` | Survived `blackout` and all injected faults—it only checked the static `"Your cart"` heading. |
| `decorative` | `test_coupon_can_be_entered` | `0/4` | Survived `blackout`—it only checked that typing `"SAVE10"` stayed in the local `<input>`. |
| `decorative` | `test_no_assertion_at_all` | `0/4` | Clicked Checkout and exited with zero assertions, so it never noticed `POST /api/checkout` returning `500`. |
| `unproven` | `test_shows_cart_items` | `2/4` | Caught `empty-list` on `GET /api/cart`, but stayed green when item contents changed because it only checked `.first.to_be_visible()`. |
| `strong` | `test_shows_correct_total` | `2/4` | **Failed with `AssertionError`** (`1041.00` vs `42.00`) when `total` was mutated (`[via:helper]`). |
| `strong` | `test_checkout_works` | `2/4` | **Failed with `AssertionError`** (`Order placed` missing) when `POST /api/checkout` returned `500` (`[via:helper]`). |

**Click any test name** (as shown expanded for `test_cart_page_loads` in the screenshot) to reveal:
- **File & line number** plus exact `killed / survived / lost` counts.
- **Deciding run:** the exact JSON fault (`op`, `endpoint`, `path`, `status`, `errorKind`, `confirmed`) that sealed its grade.
- **New page errors:** any uncaught frontend exceptions thrown during the fault run.
- **Suggested fix (`- / +` diff):** a ready-to-paste Playwright `expect(...)` assertion built from real API fields and visible UI text—for example:

```diff
# test_no_assertion_at_all (demo/test_cart.py:36)
  page.get_by_role("button", name="Checkout").click()
+ expect(page.locator("#done")).to_have_text("Order placed")
```

### 3. `PAGES THAT BREAK WHEN AN API CALL FAILS`

This section surfaces **silent frontend crashes**. Even when a decorative test passes green, the browser may have thrown an uncaught `pageerror`. In the cart demo, all 6 tests trigger:

```text
cart.items is not iterable
```

during `blackout`, immediately flagging that the UI crashes instead of handling a `500` response gracefully.

### 4. `STALE MOCKS`

If your suite records mocked responses alongside real API traffic, this panel compares the mock's JSON structure against the real baseline API shape and flags missing keys, extra keys, or type mismatches.

---

## The 8 test grades

| Rank | Grade | Fixable? | What it means in plain English |
| --- | --- | --- | --- |
| `0` | `decorative` | Yes | Stays green even when the app is completely broken. |
| `1` | `weak` | Yes | Fails during a total outage, but misses corrupted data or failed writes. |
| `2` | `no data check` | Yes | Fails on outage, but has no assertion tied to server data. |
| `3` | `unproven` | Yes | Needs data to render (e.g., catches an empty list), but didn't prove values are right. |
| `4` | `not measurable` | No | Failed or flaked in the baseline, made no API calls, or lost all fault runs in setup. |
| `5` | `request check` | No | Only caught mutations to outgoing request payloads (`change-sent`). |
| `6` | `write-gated` | No | Stopped on a failed write via timeout rather than a real assertion. |
| `7` | `strong` | No | Caught corrupted server data or a failed write with a real `AssertionError`. |

---

## CLI reference

RedCheck exposes one unified CLI via `python3 -m redcheck.cli`:

### Run the full pipeline

```bash
python3 -m redcheck.cli run [target] [options]
```

| Flag | Default | What it does |
| --- | --- | --- |
| `target` | `demo/test_cart.py` | Pytest file or node ID to test |
| `--out-dir` | `output` | Directory for generated JSON, Markdown, and HTML files |
| `--repeats` | `2` | Number of clean baseline runs |
| `--max-targeted` | `3` | Maximum targeted faults per test (in addition to `blackout`) |
| `--changed` | `False` | Only run test files changed in Git compared to `--base-ref` |
| `--base-ref` | `HEAD~1` | Git ref used with `--changed` |
| `--fail-on` | `""` | Comma-separated CI gates (`weaker,decorative`) that exit with code `1` |
| `--saved-path` | `redcheck-grades.json` | Snapshot file used when checking `--fail-on weaker` |
| `--skip-confirm` | `False` | Skip second-look confirmation of killed faults |

### Save a grade snapshot & enforce CI gates

```bash
python3 -m redcheck.cli save --report output/report.json --out redcheck-grades.json
python3 -m redcheck.cli run demo/test_cart.py --fail-on weaker,decorative
```

### Send (or preview) a UiPath Maestro webhook

```bash
# Dry-run preview (no URL set)
python3 -m redcheck.cli webhook

# Live POST
UIPATH_WEBHOOK_URL="https://example.com/redcheck" python3 -m redcheck.cli webhook
```

---

## Using RedCheck in GitHub Actions

```yaml
name: RedCheck

on:
  pull_request:

jobs:
  redcheck:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"

      - name: Install dependencies
        run: |
          python3 -m pip install --upgrade pip
          python3 -m pip install pytest pytest-playwright playwright
          python3 -m playwright install --with-deps chromium

      - name: Start app server
        run: python3 demo/server.py > /tmp/server.log 2>&1 &

      - name: Run RedCheck
        run: |
          python3 -m redcheck.cli run demo/test_cart.py --fail-on weaker,decorative

      - name: Upload report artifacts
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: redcheck-reports
          path: output/
```

---

## Repository layout

```text
redcheck/
  cli.py                 Unified CLI (`run`, `save`, `webhook`)
  changed.py             Git diff helper for `--changed`
  saved.py               Grade snapshot & regression comparison
  webhook.py             UiPath Maestro webhook sender & dry-run
  capture/
    baseline.py          2× traffic & UI baseline recorder
    expect_wrap.py       Playwright `expect()` hook
    pytest_plugin.py     Pytest plugin for baseline & fault modes
  core/
    shared.py            URL filters, write detection, JSON shape extractor
    grades.py            Canonical 8-grade definitions & rank helpers
    runs.py              Fault-run predicates (`killed`, `is_lost`, etc.)
    grader.py            8-grade classification engine (`output/grades.json`)
    evidence.py          Per-test evidence builder
    breaks.py            Uncaught frontend page-error detector
    mocks.py             Stale-mock shape comparator
    suggest.py           `- / +` assertion diff generator (`output/analysis.json`)
    report.py            Terminal table & summary builder
    reporter.py          Generates `report.json`, `report.md`, and `report.html`
    summary.py           GitHub Actions `GITHUB_STEP_SUMMARY` formatter
  faults/
    planner.py           Smart targeted fault planner (`output/plan.json`)
    runner.py            JSON mutator & Playwright route injector (`output/faults.json`)
    lost.py              Retries lost setup runs
    confirm.py           Second-look confirmation for killed faults

demo/
  server.py              Minimal Python cart server on port 4123
  test_cart.py           6 sample Playwright tests (strong, unproven, decorative)

docs/
  report.png             Screenshot of the interactive Orange & White HTML report

output/
  report.json            Machine-readable final report
  report.md              Pull-request Markdown report
  report.html            Interactive dark Orange & White HTML dashboard
```
