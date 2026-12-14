"""Run read-only cursor pagination against TWO local test servers.

Intentionally restricted to literal loopback IPs (no DNS, redirects, credentials,
remote URLs or write requests). NOT a production traffic capture tool.
"""
from __future__ import annotations

import ipaddress
import json
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .workflows import _get, workflow_report


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = build_opener(ProxyHandler({}), _NoRedirect())


def _base_url(base: str) -> tuple[str, str, int]:
    parsed = urlsplit(base)
    if parsed.scheme != "http" or parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment:
        raise ValueError("Base URL must be http://<loopback IP>:<port> with no credentials or query")
    try:
        host = parsed.hostname
        if host is None or not ipaddress.ip_address(host).is_loopback:
            raise ValueError("Only literal loopback IP addresses are allowed")
        port = parsed.port
    except (ValueError, TypeError) as err:
        raise ValueError("Only valid loopback IP addresses and ports are allowed") from err
    if not port or parsed.path not in ("", "/"):
        raise ValueError("Base URL must contain an explicit port and no path")
    return parsed.scheme, parsed.netloc, port


def _url(base: str, path: str, query: dict[str, str]) -> str:
    scheme, netloc, _ = _base_url(base)
    if not isinstance(path, str) or not path.startswith("/") or path.startswith("//") or "?" in path or "#" in path or "\\" in path:
        raise ValueError("Only a literal relative API path beginning with a single / is supported")
    if any(part in (".", "..") for part in path.split("/")):
        raise ValueError("Path traversal is not supported")
    return urlunsplit((scheme, netloc, path, urlencode(query), ""))


def _fetch(url: str, timeout: float) -> tuple[int, dict[str, Any]]:
    req = Request(url, method="GET", headers={"Accept": "application/json", "User-Agent": "BreakLab/0.3"})
    try:
        with _OPENER.open(req, timeout=timeout) as response:
            status = response.status
            data = response.read(1_048_577)
    except HTTPError as err:
        status = err.code
        data = err.read(1_048_577)
    if len(data) > 1_048_576:
        raise ValueError("Response exceeds 1 MiB cap")
    try:
        body = json.loads(data)
    except (UnicodeDecodeError, json.JSONDecodeError):
        # A bad response is captured as a status/body error, without leaking raw content.
        body = {}
    return status, body if isinstance(body, dict) else {}


def capture_run(base: str, path: str, *, cursor_query: str, items_path: str,
                cursor_path: str, max_pages: int, timeout: float) -> list[dict[str, Any]]:
    _base_url(base)
    if not isinstance(cursor_query, str) or not cursor_query.isidentifier():
        raise ValueError("cursor_query must be a simple query parameter name")
    if type(max_pages) is not int or not 1 <= max_pages <= 100:
        raise ValueError("max_pages must be 1..100")
    if not isinstance(timeout, (float, int)) or isinstance(timeout, bool) or not 0 < timeout <= 20:
        raise ValueError("timeout must be within (0,20] seconds")
    cursor: str | None = None
    seen: set[str] = set()
    pages: list[dict[str, Any]] = []
    for _ in range(max_pages):
        query = {} if cursor is None else {cursor_query: cursor}
        status, body = _fetch(_url(base, path, query), timeout)
        pages.append({"request_cursor": cursor, "status": status, "body": body})
        if status != 200:
            return pages
        try:
            next_cursor = _get(body, cursor_path)
        except ValueError:
            return pages
        if next_cursor is None or not isinstance(next_cursor, str) or next_cursor == "" or next_cursor in seen:
            return pages
        seen.add(next_cursor)
        cursor = next_cursor
    return pages


def compare_local_servers(old_base: str, new_base: str, configuration: dict[str, Any]) -> dict[str, Any]:
    """Run identical GET cursor chains sequentially against two local API versions.

    Both servers must serve the same seed dataset. Reports must NOT be interpreted
    as regressions if the underlying data differs or changes while testing.
    """
    _base_url(old_base)
    _base_url(new_base)
    if not isinstance(configuration, dict):
        raise ValueError("Config must be an object")
    scenarios = configuration.get("scenarios")
    if not isinstance(scenarios, list) or not scenarios:
        raise ValueError("Config requires a nonempty scenarios list")
    captures = []
    for scen in scenarios:
        if not isinstance(scen, dict) or not isinstance(scen.get("settings", {}), dict):
            raise ValueError("Scenario and settings must be objects")
        settings = scen.get("settings", {})
        path = scen["path"]
        params = dict(cursor_query=settings.get("cursor_query", "cursor"),
                      items_path=settings.get("items_path", "items"),
                      cursor_path=settings.get("cursor_path", "next_cursor"),
                      max_pages=settings.get("max_pages", 20),
                      timeout=settings.get("timeout", 3.0))
        old = capture_run(old_base, path, **params)
        new = capture_run(new_base, path, **params)
        captures.append({"id": scen["id"], "settings": settings,
                         "old": {"pages": old}, "new": {"pages": new}})
    report = workflow_report({"scenarios": captures})
    report["warning"] = "Local read-only comparison; use identical seeded, stable data."
    return report
