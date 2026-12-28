# Cart Demo (Python + Playwright)

Minimal Python + `pytest-playwright` equivalent of `mustfail`'s `examples/cart` demo.

## 1. Start the server

```bash
python3 demo/server.py
```

The server listens on `http://localhost:4123`.

## 2. Run the Playwright tests

In another terminal (with `pytest-playwright` and Chromium installed):

```bash
pytest demo/test_cart.py
```
