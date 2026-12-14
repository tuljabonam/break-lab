"""Conservative OpenAPI 3.x and recorded-response compatibility analysis.

This prototype intentionally does not fetch remote references, call API servers,
or replay requests. Behavior comparison uses supplied sanitized fixtures.
"""
from __future__ import annotations

import copy
import json
from dataclasses import asdict, dataclass
from typing import Any

HTTP_METHODS = ("get", "post", "put", "patch", "delete", "head", "options", "trace")

@dataclass(frozen=True)
class Finding:
    severity: str
    code: str
    location: str
    explanation: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def _pointer(document: dict[str, Any], reference: str) -> Any:
    if not reference.startswith("#/"):
        raise ValueError("Remote or non-local $ref is not supported: " + reference)
    node: Any = document
    for raw in reference[2:].split("/"):
        key = raw.replace("~1", "/").replace("~0", "~")
        node = node[key]
    return node


def _resolve(node: Any, root: dict[str, Any]) -> Any:
    refs: set[str] = set()
    while isinstance(node, dict) and "$ref" in node:
        ref = node["$ref"]
        if ref in refs:
            raise ValueError("Cyclic schema $ref: " + ref)
        refs.add(ref)
        node = _pointer(root, ref)
    return node


def _params(path_item: dict, operation: dict, root: dict) -> dict[tuple[str, str], dict]:
    result: dict[tuple[str, str], dict] = {}
    for p in path_item.get("parameters", []) + operation.get("parameters", []):
        param = _resolve(p, root)
        result[(param.get("in", ""), param.get("name", ""))] = param
    return result


def _content_schema(content: dict, root: dict) -> Any:
    for key in ("application/json", "application/*+json"):
        if key in content:
            return _resolve(content[key].get("schema", {}), root)
    return None


def _schema_finding(old: Any, new: Any, oldroot: dict, newroot: dict, place: str, *, output: bool) -> list[Finding]:
    """Flag known breakages. Schema rules are deliberately incomplete."""
    findings: list[Finding] = []
    old = _resolve(old or {}, oldroot)
    new = _resolve(new or {}, newroot)
    if not isinstance(old, dict) or not isinstance(new, dict):
        return findings
    oldtype, newtype = old.get("type"), new.get("type")
    if oldtype and newtype and oldtype != newtype:
        findings.append(Finding("breaking", "schema.type_changed", place, f"Type changed: {oldtype} → {newtype}"))
    a, b = set(old.get("enum", [])), set(new.get("enum", []))
    if a and b:
        # Clients consuming responses can break when an unexpected new enum arrives;
        # producers handling requests can break if accepted values are removed.
        unsafe = (b - a) if output else (a - b)
        if unsafe:
            findings.append(Finding("breaking", "schema.enum_changed", place, f"Potentially incompatible enum values: {sorted(map(str, unsafe))}"))
    op, np = old.get("properties", {}), new.get("properties", {})
    for key in sorted(set(op) & set(np)):
        findings.extend(_schema_finding(op[key], np[key], oldroot, newroot, place + "/" + key, output=output))
    if output:
        for key in sorted(set(op) - set(np)):
            findings.append(Finding("breaking", "response.property_removed", place + "/" + key, "Response property removed"))
        for key in sorted(set(old.get("required", [])) - set(new.get("required", []))):
            findings.append(Finding("warning", "response.required_relaxed", place + "/" + key, "Previously guaranteed property is no longer required"))
    else:
        for key in sorted(set(new.get("required", [])) - set(old.get("required", []))):
            findings.append(Finding("breaking", "request.required_added", place + "/" + key, "New required request property"))
    return findings


def compare_specs(old: dict, new: dict) -> list[dict[str, str]]:
    if not isinstance(old, dict) or not isinstance(new, dict) or "openapi" not in old or "openapi" not in new:
        raise ValueError("Both files must be OpenAPI 3.x JSON documents")
    if not str(old["openapi"]).startswith("3.") or not str(new["openapi"]).startswith("3."):
        raise ValueError("Only OpenAPI 3.x supported")
    results: list[Finding] = []
    for path, old_path in sorted(old.get("paths", {}).items()):
        new_path = new.get("paths", {}).get(path)
        if new_path is None:
            results.append(Finding("breaking", "path.removed", path, "Path removed"))
            continue
        old_path = _resolve(old_path, old)
        new_path = _resolve(new_path, new)
        for method in HTTP_METHODS:
            if method not in old_path:
                continue
            loc = method.upper() + " " + path
            if method not in new_path:
                results.append(Finding("breaking", "operation.removed", loc, "HTTP operation removed"))
                continue
            old_op, new_op = old_path[method], new_path[method]
            old_params, new_params = _params(old_path, old_op, old), _params(new_path, new_op, new)
            for key, p in new_params.items():
                if p.get("required", False) and (key not in old_params or not old_params[key].get("required", False)):
                    results.append(Finding("breaking", "parameter.new_required", loc + "/" + key[0] + "/" + key[1], "Newly required parameter"))
            for key, p in old_params.items():
                if key in new_params:
                    a = p.get("schema", {})
                    b = new_params[key].get("schema", {})
                    results.extend(_schema_finding(a,b,old,new,loc + "/param/" + key[1],output=False))
            old_req, new_req = old_op.get("requestBody", {}), new_op.get("requestBody", {})
            old_req, new_req = _resolve(old_req, old), _resolve(new_req, new)
            if new_req.get("required", False) and not old_req.get("required", False):
                results.append(Finding("breaking", "request.body_newly_required", loc, "Request body became required"))
            s1, s2 = _content_schema(old_req.get("content", {}), old), _content_schema(new_req.get("content", {}), new)
            if s1 is not None and s2 is not None:
                results.extend(_schema_finding(s1,s2,old,new,loc+"/request",output=False))
            old_resps, new_resps = old_op.get("responses", {}), new_op.get("responses", {})
            for status, response in sorted(old_resps.items()):
                if status not in new_resps:
                    results.append(Finding("breaking", "response.status_removed", loc + "/" + status, "Previously documented response status removed"))
                    continue
                r1, r2 = _resolve(response, old), _resolve(new_resps[status], new)
                s1, s2 = _content_schema(r1.get("content", {}), old), _content_schema(r2.get("content", {}), new)
                if s1 is not None and s2 is not None:
                    results.extend(_schema_finding(s1,s2,old,new,loc+"/response/"+status,output=True))
    return [f.to_dict() for f in results]


def _strip_paths(obj: Any, paths: list[str]) -> Any:
    """Return a copy with explicitly ignored dotted paths removed from dictionaries."""
    result = copy.deepcopy(obj)
    for path in paths:
        keys = path.split(".")
        current = result
        for key in keys[:-1]:
            if not isinstance(current, dict):
                break
            current = current.get(key)
        else:
            if isinstance(current, dict):
                current.pop(keys[-1], None)
    return result


def _walk(old: Any, new: Any, place: str, out: list[Finding]) -> None:
    if type(old) is not type(new):
        out.append(Finding("breaking", "behavior.type_changed", place, f"{type(old).__name__} → {type(new).__name__}"))
    elif isinstance(old, dict):
        for k in sorted(old.keys() - new.keys()):
            out.append(Finding("breaking", "behavior.key_missing", place + "/" + str(k), "Response field missing"))
        for k in sorted(new.keys() - old.keys()):
            out.append(Finding("info", "behavior.key_added", place + "/" + str(k), "New response field"))
        for k in sorted(old.keys() & new.keys()):
            _walk(old[k],new[k],place + "/" + str(k),out)
    elif isinstance(old, list):
        if len(old) != len(new):
            out.append(Finding("breaking", "behavior.list_length_changed",place,f"List length {len(old)} → {len(new)} (check pagination)"))
        for i,(a,b) in enumerate(zip(old,new)):
            _walk(a,b,f"{place}/{i}",out)
    elif old != new:
        out.append(Finding("warning", "behavior.value_changed",place, "Response value changed (needs domain review)"))


def compare_recordings(recordings: list[dict], ignore_rules: list[dict] | None = None) -> list[dict[str,str]]:
    """Compare saved old/new response pairs; every ignore rule must carry a reason.

    Input: [{id, request:{method,path}, old:{status,body}, new:{status,body}}].
    No actual replay, IO, or requests are performed.
    """
    rules = ignore_rules or []
    for rule in rules:
        if not rule.get("path") or not rule.get("reason", "").strip():
            raise ValueError("Every ignore rule requires nonempty path and reason")
    ignore_paths = [rule["path"] for rule in rules]
    out: list[Finding] = []
    for case in recordings:
        name = str(case.get("id", "unnamed"))
        old, new = case["old"], case["new"]
        if old.get("status") != new.get("status"):
            out.append(Finding("breaking", "behavior.status_changed",name,"HTTP response status changed"))
        a = _strip_paths(old.get("body"),ignore_paths)
        b = _strip_paths(new.get("body"),ignore_paths)
        _walk(a,b,name+"/body",out)
    return [f.to_dict() for f in out]
