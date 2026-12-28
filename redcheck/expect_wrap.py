"""Playwright expect() instrumentation for recording test assertions."""

from __future__ import annotations

import inspect
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any

VISIBILITY_MATCHERS: frozenset[str] = frozenset(
    {"to_be_visible", "to_be_hidden", "to_be_attached"}
)

BOOL_MATCHERS: frozenset[str] = frozenset(
    {"to_be_checked", "to_be_enabled", "to_be_disabled", "to_be_editable"}
)

_ACTIVE_RECORDER: ExpectRecorder | None = None
_PATCHED = False
_ORIG_EXPECT_CALL: Any = None
_ORIG_EXPECT_FUNC: Any = None


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, re.Pattern):
        return value.pattern
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    return str(value)


def _format_locator(actual: Any) -> str:
    selector = getattr(actual, "_selector", None)
    if selector:
        return str(selector)
    impl = getattr(actual, "_impl_obj", None)
    if impl is not None:
        impl_sel = getattr(impl, "_selector", None)
        if impl_sel:
            return str(impl_sel)
    text = str(actual)
    match = re.search(r"selector='([^']+)'", text)
    if match:
        return match.group(1)
    return text[:120]


def _caller_location() -> str:
    cwd = os.getcwd()
    for frame_info in inspect.stack()[2:]:
        filename = frame_info.filename
        if "expect_wrap.py" in filename or "playwright" in filename:
            continue
        try:
            rel = os.path.relpath(filename, cwd)
        except ValueError:
            rel = filename
        return f"{rel}:{frame_info.lineno}"
    return ""


@dataclass
class ExpectRecorder:
    """Collects assertion records during a single test execution."""

    expects: list[dict[str, Any]] = field(default_factory=list)

    @property
    def visibility_only(self) -> bool:
        """True when at least one assertion ran and all are visibility/existence matchers."""
        return bool(self.expects) and all(
            entry["matcher"] in VISIBILITY_MATCHERS for entry in self.expects
        )

    def record(self, entry: dict[str, Any]) -> None:
        self.expects.append(entry)


class _ExpectProxy:
    """Wraps Playwright's LocatorAssertions/PageAssertions to record matcher calls."""

    def __init__(
        self,
        target: Any,
        recorder: ExpectRecorder,
        loc: str,
        at: str,
    ) -> None:
        self._target = target
        self._recorder = recorder
        self._loc = loc
        self._at = at

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._target, name)
        if not (name.startswith("to_") or name.startswith("not_to_")) or not callable(attr):
            return attr

        negated = name.startswith("not_to_")
        matcher = name[4:] if negated else name

        def wrapper(*args: Any, **kwargs: Any) -> Any:
            expected: Any = None
            if len(args) == 1:
                expected = _json_safe(args[0])
            elif len(args) > 1:
                expected = _json_safe(args)

            t0 = time.monotonic()
            failed = False
            try:
                return attr(*args, **kwargs)
            except Exception:
                failed = True
                raise
            finally:
                ms = round((time.monotonic() - t0) * 1000, 1)
                self._recorder.record(
                    {
                        "matcher": matcher,
                        "expected": expected,
                        "negated": negated,
                        "ms": ms,
                        "failed": failed,
                        "loc": self._loc,
                        "at": self._at,
                    }
                )

        return wrapper


def _ensure_patched() -> None:
    global _PATCHED, _ORIG_EXPECT_CALL, _ORIG_EXPECT_FUNC
    if _PATCHED:
        return

    import playwright.sync_api as sync_api

    orig_expect = sync_api.expect
    expect_cls = type(orig_expect)

    if hasattr(expect_cls, "__call__") and expect_cls.__name__ == "Expect":
        _ORIG_EXPECT_CALL = expect_cls.__call__

        def hooked_call(self: Any, actual: Any, message: str | None = None) -> Any:
            assertions = _ORIG_EXPECT_CALL(self, actual, message)
            rec = _ACTIVE_RECORDER
            if rec is None:
                return assertions
            return _ExpectProxy(
                assertions,
                rec,
                loc=_format_locator(actual),
                at=_caller_location(),
            )

        expect_cls.__call__ = hooked_call  # type: ignore[method-assign]
    else:
        _ORIG_EXPECT_FUNC = orig_expect

        def hooked_expect(actual: Any, message: str | None = None) -> Any:
            assertions = _ORIG_EXPECT_FUNC(actual, message)
            rec = _ACTIVE_RECORDER
            if rec is None:
                return assertions
            return _ExpectProxy(
                assertions,
                rec,
                loc=_format_locator(actual),
                at=_caller_location(),
            )

        sync_api.expect = hooked_expect  # type: ignore[assignment]

    _PATCHED = True


def install_expect_hook(recorder: ExpectRecorder) -> None:
    """Install the expect() hook and route assertion records to `recorder`."""
    global _ACTIVE_RECORDER
    _ensure_patched()
    _ACTIVE_RECORDER = recorder


def uninstall_expect_hook() -> None:
    """Stop recording expect() assertions for the current test."""
    global _ACTIVE_RECORDER
    _ACTIVE_RECORDER = None
