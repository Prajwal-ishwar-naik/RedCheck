"""Shared URL, key-classification, and JSON-shape utilities (1:1 port of lib/shared.js)."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

AUTH_PATH_RE = re.compile(
    r"(?:^|/)(?:login|logout|signin|sign-in|signout|sign-out|token|oauth2?|auth|authorize|sessions?|sso|saml|refresh|me)(?:/|$)",
    re.IGNORECASE,
)

TELEMETRY_HOST_RE = re.compile(
    r"(?:^|\.)(?:"
    r"google-analytics\.com|googletagmanager\.com|analytics\.google\.com|"
    r"segment\.io|segment\.com|sentry\.io|"
    r"datadoghq\.com|browser-intake-datadoghq\.com|"
    r"hotjar\.com|mixpanel\.com|amplitude\.com|fullstory\.com|"
    r"newrelic\.com|nr-data\.net|"
    r"intercom\.io|intercomcdn\.com|"
    r"clarity\.ms|posthog\.com|"
    r"logrocket\.com|logr-ingest\.com|"
    r"bugsnag\.com|rollbar\.com|launchdarkly\.com|pusher\.com"
    r")$",
    re.IGNORECASE,
)

SKIP_KEY: frozenset[str] = frozenset(
    {
        "__typename",
        "etag",
        "token",
        "cursor",
        "createdAt",
        "updatedAt",
        "created_at",
        "updated_at",
        "timestamp",
    }
)

DATA_WORDS: frozenset[str] = frozenset(
    {"paid", "valid", "grid", "bid", "aid", "lid", "mid", "wid"}
)

PERSIST_WORD_RE = re.compile(
    r"(?:^|[/_.-]|(?<=[a-z0-9])(?=[A-Z]))"
    r"(?i:save|create|update|delete|checkout|submit|order|purchase|pay|confirm|"
    r"archive|restore|publish|send|assign|approve|reject|cancel)"
    r"(?:$|[/_.-]|(?=[A-Z]))"
)


def is_auth_url(url: str) -> bool:
    """Return True if the URL path looks like an authentication/session endpoint."""
    path = urlparse(url).path or ""
    return AUTH_PATH_RE.search(path) is not None


def is_telemetry_url(url: str) -> bool:
    """Return True if the URL host belongs to a known analytics/telemetry provider."""
    host = urlparse(url).hostname or ""
    return TELEMETRY_HOST_RE.search(host) is not None


def is_id_name(key: str) -> bool:
    """Detect identifier field names (`id`, `*_id`, `*Id`), excluding `DATA_WORDS`."""
    if not key or key.lower() in DATA_WORDS:
        return False
    if key.lower() == "id":
        return True
    return key.endswith("_id") or key.endswith("Id") or key.endswith("ID")


def endpoint_key(method: str, url: str, graphql_op: str | None = None) -> str:
    """Normalize an HTTP request into `METHOD origin/path` (or `#GraphQLOp`)."""
    method_upper = (method or "GET").upper()
    parsed = urlparse(url)
    if parsed.scheme and parsed.netloc:
        origin_path = f"{parsed.scheme}://{parsed.netloc}{parsed.path or '/'}"
    else:
        origin_path = parsed.path or url
    if graphql_op:
        return f"{method_upper} {origin_path}#{graphql_op}"
    return f"{method_upper} {origin_path}"


def is_persisting_write(
    method: str,
    url: str,
    status: int = 0,
    graphql_op: str | None = None,
) -> bool:
    """Return True when a request represents a state-persisting write operation."""
    method_upper = (method or "GET").upper()
    if method_upper in {"GET", "HEAD", "OPTIONS"}:
        return False
    if method_upper in {"PUT", "PATCH", "DELETE"}:
        return True
    if status == 201:
        return True
    path = urlparse(url).path or ""
    if PERSIST_WORD_RE.search(path):
        return True
    if graphql_op and PERSIST_WORD_RE.search(graphql_op):
        return True
    return False


def _value_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    return type(value).__name__


def shape_of(data: Any, max_array_items: int = 5) -> dict[str, list[dict[str, Any]]]:
    """Extract leaf values and array lengths from JSON-like data, skipping metadata/IDs."""
    leaves: list[dict[str, Any]] = []
    arrays: list[dict[str, Any]] = []

    def walk(node: Any, path: list[str | int]) -> None:
        if isinstance(node, dict):
            for key, val in node.items():
                if key in SKIP_KEY:
                    continue
                if is_id_name(key) and not isinstance(val, bool):
                    continue
                walk(val, [*path, key])
        elif isinstance(node, list):
            arrays.append({"path": list(path), "length": len(node)})
            for idx, item in enumerate(node[:max_array_items]):
                walk(item, [*path, idx])
        else:
            leaves.append(
                {
                    "path": list(path),
                    "value": node,
                    "type": _value_type(node),
                }
            )

    walk(data, [])
    return {"leaves": leaves, "arrays": arrays}
