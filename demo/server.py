"""Minimal in-memory cart server on port 4123 (zero external dependencies)."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
PORT = 4123

_lock = threading.Lock()
orders = 0

HTML_PAGE = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Your cart</title>
    <style>
      :root {
        color-scheme: dark;
        --bg: #0f1117;
        --card: #171a23;
        --border: #262b38;
        --text: #e6e8ef;
        --muted: #9aa3b2;
        --accent: #6366f1;
        --accent-hover: #4f46e5;
        --success: #34d399;
      }
      * { box-sizing: border-box; }
      body {
        margin: 0;
        min-height: 100vh;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        background: var(--bg);
        color: var(--text);
        display: grid;
        place-items: center;
        padding: 24px;
      }
      main {
        width: 100%;
        max-width: 440px;
        background: var(--card);
        border: 1px solid var(--border);
        border-radius: 12px;
        padding: 24px;
        box-shadow: 0 12px 32px rgba(0, 0, 0, 0.35);
      }
      header {
        display: flex;
        justify-content: space-between;
        align-items: baseline;
        margin-bottom: 16px;
      }
      h1 {
        margin: 0;
        font-size: 1.5rem;
      }
      #meta {
        font-size: 0.85rem;
        color: var(--muted);
      }
      ul {
        list-style: none;
        padding: 0;
        margin: 0 0 16px;
        border-top: 1px solid var(--border);
      }
      li {
        padding: 10px 0;
        border-bottom: 1px solid var(--border);
        display: flex;
        justify-content: space-between;
      }
      .total-row {
        display: flex;
        justify-content: space-between;
        font-weight: 600;
        font-size: 1.05rem;
        margin-bottom: 16px;
      }
      .coupon-row {
        display: flex;
        flex-direction: column;
        gap: 6px;
        margin-bottom: 16px;
      }
      label {
        font-size: 0.85rem;
        color: var(--muted);
      }
      input {
        width: 100%;
        padding: 10px 12px;
        border-radius: 8px;
        border: 1px solid var(--border);
        background: var(--bg);
        color: var(--text);
        font-size: 0.95rem;
      }
      button {
        width: 100%;
        padding: 11px 16px;
        border: 0;
        border-radius: 8px;
        background: var(--accent);
        color: #fff;
        font-size: 0.95rem;
        font-weight: 600;
        cursor: pointer;
      }
      button:hover {
        background: var(--accent-hover);
      }
      #done {
        margin-top: 14px;
        color: var(--success);
        font-weight: 600;
      }
    </style>
  </head>
  <body>
    <main>
      <header>
        <h1>Your cart</h1>
        <span id="meta"></span>
      </header>

      <ul id="items"></ul>

      <div class="total-row">
        <span>Total</span>
        <span>$<span id="total">0.00</span></span>
      </div>

      <div class="coupon-row">
        <label for="coupon">Coupon code</label>
        <input id="coupon" type="text" placeholder="Enter coupon" />
      </div>

      <button id="checkout" type="button">Checkout</button>
      <div id="done" role="status" aria-live="polite"></div>
    </main>

    <script>
      async function load() {
        const [userRes, notifRes, cartRes] = await Promise.all([
          fetch("/api/user"),
          fetch("/api/notifications"),
          fetch("/api/cart"),
        ]);
        const [user, notif, cart] = await Promise.all([
          userRes.json(),
          notifRes.json(),
          cartRes.json(),
        ]);

        document.getElementById("meta").textContent =
          `${user.name} · ${notif.unread} unread`;

        const list = document.getElementById("items");
        list.innerHTML = "";
        for (const item of cart.items) {
          const li = document.createElement("li");
          li.textContent = `${item.name} (x${item.qty})`;
          list.appendChild(li);
        }

        document.getElementById("total").textContent =
          Number(cart.total).toFixed(2);
      }

      document.getElementById("checkout").addEventListener("click", async () => {
        const res = await fetch("/api/checkout", { method: "POST" });
        if (res.ok) {
          document.getElementById("done").textContent = "Order placed";
        }
      });

      load();
    </script>
  </body>
</html>
"""


class CartHandler(BaseHTTPRequestHandler):
    """HTTP request handler for the cart demo API and HTML page."""

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, html: str, status: int = 200) -> None:
        body = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/api/user":
            self._send_json({"name": "Asha", "id": 7})
        elif path == "/api/notifications":
            self._send_json({"unread": 3})
        elif path == "/api/cart":
            self._send_json(
                {
                    "items": [
                        {"name": "Beans", "qty": 2},
                        {"name": "Filter", "qty": 1},
                    ],
                    "total": 42,
                }
            )
        elif path == "/orders":
            with _lock:
                current = orders
            self._send_json({"orders": current})
        else:
            self._send_html(HTML_PAGE)

    def do_POST(self) -> None:
        global orders
        path = self.path.split("?", 1)[0]
        if path == "/api/checkout":
            with _lock:
                orders += 1
                current = orders
            self._send_json({"ok": True, "orders": current})
        else:
            self._send_json({"error": "Not found"}, status=404)

    def log_message(self, format: str, *args: object) -> None:
        # Keep stdout clean for demo/test runs.
        return


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def main() -> None:
    server = ReusableThreadingHTTPServer((HOST, PORT), CartHandler)
    print(f"Cart demo server listening on http://localhost:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
