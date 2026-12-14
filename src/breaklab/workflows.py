"""Offline, deterministic comparison of COMPLETE cursor-based API workflows.

This is a prototype for semantic compatibility evaluation. It performs no network
I/O and does NOT claim to prove that a new API version is safe for release.
"""
from __future__ import annotations

from collections import Counter
from typing import Any

from .core import Finding


def _get(value: Any, path: str) -> Any:
    """Read a dotted path from nested dicts; missing values are an error."""
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            raise ValueError(f"Path '{path}' not found at '{part}'")
        value = value[part]
    return value


def _identity(value: Any) -> str:
    """Type-stable, JSON-like ID representation to avoid 1 == True collisions."""
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        raise ValueError("Item identity must be a string or integer, not a boolean")
    return f"{type(value).__name__}:{value}"


def _analyze(pages: list[dict[str, Any]], *, run: str, items_path: str,
             cursor_path: str, id_path: str, max_pages: int) -> tuple[list[str], list[Finding]]:
    out: list[Finding] = []
    items: list[str] = []
    seen_cursors: set[str] = set()
    if not pages:
        raise ValueError(f"{run}: at least one page is required")
    if len(pages) > max_pages:
        raise ValueError(f"{run}: exceeded max_pages={max_pages}")
    expected_cursor: str | None = None
    for i, page in enumerate(pages):
        loc = f"{run}/page/{i + 1}"
        incoming = page.get("request_cursor")
        if incoming != expected_cursor:
            out.append(Finding("breaking", "workflow.cursor_chain_mismatch", loc,
                               "Recorded request cursor does not match previous next cursor"))
        if page.get("status") != 200:
            out.append(Finding("breaking", "workflow.page_status", loc,
                               f"Expected HTTP 200; got {page.get('status')}"))
            break
        body = page.get("body")
        if not isinstance(body, dict):
            out.append(Finding("breaking", "workflow.body_missing", loc, "Expected JSON object response"))
            break
        try:
            records = _get(body, items_path)
            next_cursor = _get(body, cursor_path)
        except ValueError as exc:
            out.append(Finding("breaking", "workflow.path_missing", loc, str(exc)))
            break
        if not isinstance(records, list):
            out.append(Finding("breaking", "workflow.items_not_array", loc, "Items path did not contain a list"))
            break
        for j, item in enumerate(records):
            try:
                items.append(_identity(_get(item, id_path)))
            except ValueError as exc:
                out.append(Finding("breaking", "workflow.invalid_item_id", f"{loc}/items/{j}", str(exc)))
        if next_cursor is not None and not isinstance(next_cursor, str):
            out.append(Finding("breaking", "workflow.invalid_next_cursor", loc,
                               "next cursor must be a string or null"))
            break
        if next_cursor is not None:
            if next_cursor == "":
                out.append(Finding("breaking", "workflow.empty_next_cursor", loc,
                                   "Empty next cursor is ambiguous"))
                break
            if next_cursor in seen_cursors:
                out.append(Finding("breaking", "workflow.cursor_cycle", loc,
                                   "A next cursor was repeated, indicating a potential pagination loop"))
                break
            seen_cursors.add(next_cursor)
        expected_cursor = next_cursor
        if next_cursor is None and i < len(pages) - 1:
            out.append(Finding("breaking", "workflow.pages_after_end", loc,
                               "Additional pages were recorded after the server indicated end of pagination"))
    if expected_cursor is not None and pages[-1].get("status") == 200:
        out.append(Finding("breaking", "workflow.truncated_capture", run,
                           "The last recorded page has a next cursor; capture is incomplete"))
    count = Counter(items)
    duplicates = sum(n - 1 for n in count.values() if n > 1)
    if duplicates:
        out.append(Finding("breaking", "workflow.duplicate_ids", run,
                           f"Found {duplicates} repeated item IDs across recorded pages"))
    return items, out


def workflow_report(document: dict[str, Any]) -> dict[str, Any]:
    """Compare whole saved cursor chains using stable item IDs and invariants.

    Format: {"scenarios": [{"id":"...", "old":{"pages":[...]}, "new":{"pages":[...]},
    "settings":{"items_path":"items","cursor_path":"next_cursor","item_id_path":"id",
    "order_sensitive":false,"max_pages":100}}]}. Each page includes request_cursor,
    status, body. A null request_cursor starts the chain.

    The comparison intentionally avoids echoing raw IDs to reduce accidental data leaks.
    """
    if not isinstance(document, dict) or not isinstance(document.get("scenarios"), list) or not document["scenarios"]:
        raise ValueError("Expected object with a nonempty scenarios array")
    findings: list[Finding] = []
    summaries = []
    names: set[str] = set()
    for scenario in document["scenarios"]:
        if not isinstance(scenario, dict):
            raise ValueError("Each scenario must be an object")
        name = scenario.get("id")
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError("Each scenario needs a unique, nonempty string id")
        names.add(name)
        settings = scenario.get("settings", {})
        if not isinstance(settings, dict):
            raise ValueError("Scenario settings must be an object")
        order_sensitive = settings.get("order_sensitive", False)
        if not isinstance(order_sensitive, bool):
            raise ValueError("order_sensitive must be a boolean")
        max_pages = settings.get("max_pages", 100)
        if not isinstance(max_pages, int) or isinstance(max_pages, bool) or max_pages < 1 or max_pages > 10000:
            raise ValueError("max_pages must be an integer from 1 to 10000")
        opts = dict(items_path=settings.get("items_path", "items"),
                    cursor_path=settings.get("cursor_path", "next_cursor"),
                    id_path=settings.get("item_id_path", "id"), max_pages=max_pages)
        if not all(isinstance(v, str) and v for k, v in opts.items() if k != "max_pages"):
            raise ValueError("Path settings must be nonempty dotted paths")
        old_pages, new_pages = (_pages(scenario.get(side)) for side in ("old", "new"))
        old, old_findings = _analyze(old_pages, run=f"{name}/old", **opts)
        new, new_findings = _analyze(new_pages, run=f"{name}/new", **opts)
        summary = {
            "id": name,
            "old": {"pages": len(old_pages), "valid_item_occurrences": len(old), "valid": not old_findings},
            "new": {"pages": len(new_pages), "valid_item_occurrences": len(new), "valid": not new_findings},
            "comparison_performed": not (old_findings or new_findings),
            "missing_item_occurrences": None,
            "added_item_occurrences": None,
        }
        summaries.append(summary)
        findings.extend(old_findings + new_findings)
        # Differences in capture quality are distinct from changes in service behavior.
        if old_findings or new_findings:
            findings.append(Finding("warning", "workflow.comparison_partial", name,
                                    "Invalid or incomplete captures; cross-version results may be unreliable"))
            continue
        old_counts, new_counts = Counter(old), Counter(new)
        missing = sum((old_counts - new_counts).values())
        added = sum((new_counts - old_counts).values())
        summary.update(missing_item_occurrences=missing, added_item_occurrences=added)
        if missing:
            findings.append(Finding("breaking", "workflow.items_missing", name,
                                    f"{missing} item occurrences from the old version are missing in the new version"))
        if added:
            findings.append(Finding("warning", "workflow.items_added", name,
                                    f"{added} additional item occurrences observed in the new version; review data stability"))
        if order_sensitive and not missing and not added and old != new:
            findings.append(Finding("breaking", "workflow.order_changed", name,
                                    "Item ordering changed across pages despite equal item membership"))
    return {
        "report_version": 1,
        "scenarios_checked": len(summaries),
        "scenarios": summaries,
        "breaking_count": sum(f.severity == "breaking" for f in findings),
        "findings": [f.to_dict() for f in findings],
    }


def _pages(run: Any) -> list[dict[str, Any]]:
    if not isinstance(run, dict) or not isinstance(run.get("pages"), list):
        raise ValueError("Each run requires a pages array")
    pages = run["pages"]
    if not all(isinstance(page, dict) for page in pages):
        raise ValueError("Each page must be an object")
    for page in pages:
        cursor = page.get("request_cursor")
        status = page.get("status")
        if "request_cursor" not in page or (cursor is not None and not isinstance(cursor, str)):
            raise ValueError("Each page requires a string or null request_cursor")
        if type(status) is not int or not 100 <= status <= 599:
            raise ValueError("Each page requires a valid integer HTTP status")
    return pages


def compare_workflows(document: dict[str, Any]) -> list[dict[str, str]]:
    """Return workflow findings without report metadata."""
    return workflow_report(document)["findings"]
