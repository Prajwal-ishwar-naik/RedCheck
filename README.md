# RedCheck

<div align="center">

**Find the tests that look green but are not really protecting anything.**

RedCheck is a mutation-testing CLI for Playwright and pytest.  
It quietly breaks your app's API responses, write operations, and UI behavior, then tells you which tests actually notice.

[Quick start](#-quick-start) · [How it works](#-how-it-works) · [Test grades](#-test-grades) · [CLI reference](#-cli-reference) · [Example output](#-example-output)

</div>

---

## Why RedCheck?

A passing test suite is reassuring. It is even better when the tests mean something.

A conventional test suite can miss:

- assertions that never check server-backed data
- tests that survive an API outage
- tests that pass when a list becomes empty or a total changes
- checkout tests that do not verify a failed write
- UI tests that replace real feedback with decorative checks
- stale mocks that no longer match the application's response shape

RedCheck adds a practical second opinion. It runs your Playwright tests against controlled faults and assigns each test a clear grade.

> The key idea is simple: a strong test should fail when an important application behavior is wrong.

## What RedCheck does

RedCheck is an end-to-end mutation-testing pipeline. It:

1. **Runs a clean baseline**
   - Executes each test multiple times.
   - Records API endpoints, response shapes, assertions, page text, and browser errors.
   - Ignores static assets, telemetry, HTML pages, and authentication URLs.

2. **Plans focused faults**
   - Finds unstable or failed baseline tests.
   - Identifies API values connected to assertions.
   - Targets the most important response fields and list shapes.
   - Adds outages and failed write operations where they are meaningful.
   - Avoids repeating mutations across the same endpoint and response area.

3. **Injects faults during test runs**
   - Changes API values.
   - Empties or shrinks lists.
   - Flips boolean values.
   - Mutates row data.
   - Blackouts API responses.
   - Converts persisting writes into HTTP 500 responses.

4. **Retries and confirms suspicious kills**
   - Lost runs are retried.
   - Strong faults receive a second-look confirmation.
   - This reduces false conclusions caused by timing or setup issues.

5. **Grades every test**
   - Explains why a test survived or failed.
   - Reports killed, survived, and lost fault runs.
   - Separates useful checks from setup and environment problems.

6. **Produces actionable reports**
   - JSON for automation.
   - Markdown for pull requests and GitHub job summaries.
   - HTML for a visual review.
   - Assertion diffs you can copy into the test suite.

## Quick start

### 1. Requirements

- Python 3.9 or newer
- pytest
- Playwright for Python
- Chromium

### 2. Install dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate

python3 -m pip install --upgrade pip
python3 -m pip install pytest pytest-playwright playwright
python3 -m playwright install chromium
```

If Chromium is already available through `pytest-playwright`, you may not need the last command, but it is the most reliable setup for a new machine.

### 3. Start the demo server

The repository includes a small cart application with no third-party server dependencies.

In terminal 1:

```bash
python3 demo/server.py
```

You should see:

```text
Cart demo server listening on http://localhost:4123
```

Keep that terminal open while RedCheck runs.

### 4. Run the complete mutation-testing pipeline

In terminal 2:

```bash
python3 -m redcheck.cli run demo/test_cart.py
```

The command runs baseline tests, builds a fault plan, executes faults, confirms the results, grades tests, and writes reports to `output/`.

To keep output in a separate directory:

```bash
python3 -m redcheck.cli run demo/test_cart.py --out-dir .redcheck
```

## Demo walkthrough

The demo Playwright suite has six tests:

- page load
- cart item visibility
- correct cart total
- working checkout
- coupon input
- a test with no assertion

The demo server exposes:

| Endpoint | Method | Purpose |
| --- | --- | --- |
| `/api/user` | `GET` | User name |
| `/api/notifications` | `GET` | Unread notification count |
| `/api/cart` | `GET` | Cart items and total |
| `/api/checkout` | `POST` | Places an order |

When you run RedCheck, you can expect it to catch meaningful behavior such as:

- a changed cart total
- a failed checkout write
- missing cart data
- a test that survives every injected fault

The exact grades depend on the current test code and mutation runs, so treat the output as a fresh assessment rather than a static score.

## How it works

```text
Playwright tests
      |
      v
Baseline runs ----------------> API traffic, response shapes,
      |                          assertions, visible text
      v
Fault planner
      |
      v
Targeted mutations ----------> value, list, boolean, write, outage
      |
      v
Fault runs + confirmation
      |
      v
Eight-grade classifier
      |
      v
JSON, Markdown, HTML, diffs
```

### Baseline capture

RedCheck starts with clean runs. The pytest plugin records:

- test status
- test duration
- API method and URL
- HTTP status
- response JSON shape
- Playwright assertions
- visible page text
- browser JavaScript errors

The default baseline repeats a test twice. You can change that with:

```bash
python3 -m redcheck.cli run demo/test_cart.py --repeats 3
```

More repeats make baseline stability easier to evaluate, but they also increase runtime.

### Fault planning

For each stable test, RedCheck creates faults around the API data it observed. The planner:

- excludes tests that fail or flake in the baseline
- excludes tests that made no usable API calls
- prioritizes response fields that are directly linked to assertions
- gives count assertions special priority for the main list
- selects faults across multiple endpoint areas instead of stacking unrelated mutations

By default, the plan includes up to three targeted faults per test, plus an outage:

```bash
python3 -m redcheck.cli run demo/test_cart.py --max-targeted 5
```

The outage is always useful for learning which tests actually fail under degraded API behavior.

### Fault types

| Fault | What it changes |
| --- | --- |
| `blackout` | Returns an HTTP 500 outage for API calls |
| `change-value` | Mutates a response JSON leaf |
| `change-rows` | Mutates rows in the main response list |
| `empty-list` | Replaces a non-empty list with an empty list |
| `flip-booleans` | Flips boolean values in the response |
| `fail-write` | Returns HTTP 500 for a persisting write operation |
| `change-sent` | Mutates an outgoing request payload |

## Test grades

RedCheck sorts tests from weakest to strongest. A grade describes the behavior observed during mutation runs, not whether the original test passed or failed in the baseline.

| Grade | Meaning | Fixable? |
| --- | --- | --- |
| `decorative` | Survived the outage and every targeted fault | Yes |
| `weak` | Caught an outage but missed wrong data or failed writes | Yes |
| `no data check` | Failed during an outage but has no assertion tied to server data | Yes |
| `unproven` | Some failures appeared, but the evidence is incomplete or ambiguous | Yes |
| `not measurable` | Baseline failed or flaked, no API calls were captured, or setup was lost | No |
| `request check` | Only responded to outgoing request mutation | No |
| `write-gated` | Stopped on a failed write through timeout rather than an assertion | No |
| `strong` | An assertion failed when server data or a write was mutated | No |

### What counts as strong?

A strong test usually checks a specific server-backed result. For example:

```python
expect(page.locator("#total")).to_have_text("42.00")
```

If RedCheck changes `total` and this assertion fails, the test has a direct, measurable link to the response data.

### What is a decorative test?

This kind of test is more visual than protective:

```python
def test_coupon_can_be_entered(page):
    page.goto("http://localhost:4123")
    page.locator("#coupon").fill("SAVE10")
    expect(page.locator("#coupon")).to_have_value("SAVE10")
```

The assertion only verifies that the browser accepted input. It does not prove that cart data, checkout behavior, or server state is correct.

RedCheck is not saying that every decorative test should be removed. A test can be valuable for UI interaction, accessibility, navigation, or smoke coverage. It is also useful to know which behavior that test is not protecting.

## CLI reference

RedCheck exposes one module entry point:

```bash
python3 -m redcheck.cli <command> [options]
```

### Run the full pipeline

```bash
python3 -m redcheck.cli run [target] [options]
```

| Option | Default | Description |
| --- | --- | --- |
| `target` | `demo/test_cart.py` | Pytest test file or test selector |
| `--out-dir` | `output` | Directory for all generated artifacts |
| `--repeats` | `2` | Number of clean baseline repetitions |
| `--max-targeted` | `3` | Maximum targeted faults per test |
| `--changed` | disabled | Only run test files changed since a base Git ref |
| `--base-ref` | `HEAD~1` | Git ref used with `--changed` |
| `--fail-on` | empty | Comma-separated quality gates: `weaker,decorative` |
| `--saved-path` | `redcheck-grades.json` | Saved grade snapshot used by quality gates |
| `--skip-confirm` | disabled | Skip second-look confirmation of fault kills |

### Run only changed test files

```bash
python3 -m redcheck.cli run --changed --base-ref main
```

This selects changed test files using Git and runs the first changed file found.

### Save a baseline grade snapshot

```bash
python3 -m redcheck.cli save
```

The default snapshot is `redcheck-grades.json`. It can be compared with a later report.

Use custom paths if needed:

```bash
python3 -m redcheck.cli save \
  --report output/report.json \
  --out snapshots/pr-123.json
```

### Enforce quality gates

```bash
python3 -m redcheck.cli run demo/test_cart.py \
  --fail-on weaker,decorative \
  --saved-path redcheck-grades.json
```

RedCheck exits with status `1` when it detects tests that became weaker or newly decorative compared with the saved snapshot.

Supported gate names:

- `weaker`
- `decorative`

### Send or preview a UiPath webhook

```bash
python3 -m redcheck.cli webhook
```

Without `UIPATH_WEBHOOK_URL`, the CLI prints a dry-run payload.

With an endpoint:

```bash
export UIPATH_WEBHOOK_URL="https://example.com/redcheck"
python3 -m redcheck.cli webhook
```

You can override the environment variable for one run:

```bash
python3 -m redcheck.cli webhook \
  --report output/report.json \
  --url "https://example.com/redcheck"
```

The webhook payload contains only:

- a summary
- decorative tests
- weak tests
- page breaks

## Output files

After a normal run, `output/` contains:

| File | Purpose |
| --- | --- |
| `baseline.json` | Clean-run traffic and assertion evidence |
| `plan.json` | Planned faults and excluded tests |
| `faults.json` | Fault-run outcomes |
| `grades.json` | Canonical grade for every test |
| `analysis.json` | Evidence, fix suggestions, breaks, and stale mocks |
| `report.json` | Machine-readable final report |
| `report.md` | Pull-request-friendly Markdown report |
| `report.html` | Visual HTML report |

Baseline, plan, and fault data are ignored by Git when output generation creates `.gitignore`.

## Example output

A demo run can produce a table like this:

```text
TEST                         GRADE        K/S/L  WHY
test_cart_page_loads         decorative   0/4/0  Survived blackout and all injected faults.
test_coupon_can_be_entered   decorative   0/4/0  Survived blackout and all injected faults.
test_shows_cart_items        unproven     2/2/0  Failed on empty-list but survived row mutations.
test_shows_correct_total     strong       3/1/0  Assertion failed when the total was mutated.
test_checkout_works          strong       2/2/0  Assertion failed when the checkout write returned 500.

Total: 6 tests | Fixable: 4
```

The final counts vary with your environment, browser timing, and selected faults.

## Using RedCheck in CI

RedCheck works well for pull-request checks because all reports are local files and the CLI is explicit about failure gates.

A basic GitHub Actions workflow could look like this:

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

      - name: Start cart demo
        run: |
          python3 demo/server.py > /tmp/redcheck-server.log 2>&1 &

      - name: Run RedCheck
        run: |
          python3 -m redcheck.cli run demo/test_cart.py \
            --fail-on weaker,decorative

      - name: Upload reports
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: redcheck-reports
          path: output/
```

For GitHub Step Summaries, set `GITHUB_STEP_SUMMARY` in the job environment. The CLI automatically writes `output/report.json` as a Markdown summary.

To compare against an established snapshot:

```bash
python3 -m redcheck.cli save --report output/report.json --out snapshots/main.json
```

Commit the approved snapshot, then run:

```bash
python3 -m redcheck.cli run demo/test_cart.py \
  --fail-on weaker,decorative \
  --saved-path snapshots/main.json
```

## Repository layout

```text
redcheck/
  cli.py                 Unified command-line interface
  changed.py             Finds changed test files
  capture/
    baseline.py          Traffic and UI baseline recorder
    expect_wrap.py       Playwright assertion instrumentation
    pytest_plugin.py     Baseline and fault pytest hooks
  core/
    breaks.py            Detects page failures
    evidence.py          Collects grading evidence
    grader.py            Canonical test grader
    grades.py            Grade definitions
    mocks.py             Stale mock detection
    report.py             Legacy report builder
    reporter.py          HTML and Markdown report generation
    suggest.py           Assertion fix suggestions
  faults/
    confirm.py           Second-look fault confirmation
    lost.py              Lost-run retries
    planner.py           Targeted fault planning
    runner.py            Fault execution
  saved.py               Saved grade snapshots
  webhook.py             UiPath webhook integration

demo/
  server.py              Local cart demo
  test_cart.py           Sample Playwright tests

output/
  report.json            Machine-readable report
  report.md              Markdown report
  report.html            Visual report
```

## Configuration

Most behavior is controlled by CLI arguments. RedCheck also supports these environment variables:

| Variable | Used by |
| --- | --- |
| `REDCHECK_MODE` | pytest plugin: `baseline` or `fault` |
| `REDCHECK_REPEAT` | Current baseline or fault repeat |
| `REDCHECK_RESULTS` | Baseline JSON destination |
| `REDCHECK_APPEND` | Append baseline rows instead of starting a new file |
| `REDCHECK_PLAN` | Fault plan path |
| `REDCHECK_RESULTS_FAULTS` | Fault JSON destination |
| `UIPATH_WEBHOOK_URL` | UiPath webhook destination |
| `GITHUB_STEP_SUMMARY` | Enable GitHub Markdown summary generation |

You normally do not need to set these manually. The CLI sets the internal variables for you.

## A few things worth knowing

- Fault evidence is only as good as the baseline traffic. Use real API calls and meaningful Playwright assertions.
- Authentication URLs, telemetry calls, static assets, and HTML responses are excluded from usable API faults.
- A test can pass in the baseline while still being classified as `decorative`; the mutation outcome determines the grade.
- Confirmation is enabled by default for stronger evidence and can be skipped with `--skip-confirm`.
- A lost run does not prove that a test is strong or weak. RedCheck distinguishes setup loss from an actual fault kill.
- The HTML, Markdown, and JSON reports are designed to complement the test output, not replace pytest.

## Contributing

Good contributions are small, tested, and easy to reason about.

Before submitting a change:

1. Run the existing test suite.
2. Exercise the demo pipeline end to end.
3. Check the JSON and HTML report shapes.
4. Keep grade definitions and report behavior aligned.
5. Avoid changing the public CLI unless the change is intentional and documented.

Useful validation commands:

```bash
python3 -m pytest demo/test_cart.py -q
python3 -m redcheck.cli run demo/test_cart.py
python3 -m redcheck.cli webhook
```

## License

License information is not currently included in this repository. Add a license file before publishing or distributing the project publicly.
