"""Breaking-change detection between two OpenAPI 3.x documents.

Pure and deterministic: no I/O, sorted iteration, stable output order.
Covers the six rules from the requirements: endpoint removed, field removed,
field renamed, type changed (widening exempt), parameter became required, and
authentication scheme changed. A changed server base URL is covered in `base_url.py`.
"""

from __future__ import annotations

from typing import Any

from selfmaintaining.differ.base_url import diff_server_base_url
from selfmaintaining.models import BreakingChange, ChangeType, Severity, Spec

HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
_MAX_REF_DEPTH = 16

TypeSet = frozenset[str]


# --------------------------------------------------------------------------- helpers
def _resolve(doc: dict[str, Any], node: Any) -> Any:
    """Follow local `$ref` pointers (e.g. '#/components/schemas/Payment')."""
    depth = 0
    while isinstance(node, dict) and "$ref" in node and depth < _MAX_REF_DEPTH:
        ref = node["$ref"]
        if not isinstance(ref, str) or not ref.startswith("#/"):
            return {}
        target: Any = doc
        for part in ref[2:].split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            if not isinstance(target, dict) or part not in target:
                return {}
            target = target[part]
        node = target
        depth += 1
    return node


def _type_set(doc: dict[str, Any], schema: Any) -> TypeSet:
    schema = _resolve(doc, schema)
    if not isinstance(schema, dict):
        return frozenset()
    declared = schema.get("type")
    if isinstance(declared, str):
        return frozenset({declared})
    if isinstance(declared, list):
        return frozenset(str(t) for t in declared)
    for key in ("anyOf", "oneOf"):
        if isinstance(schema.get(key), list):
            out: set[str] = set()
            for sub in schema[key]:
                out |= _type_set(doc, sub)
            return frozenset(out)
    if "properties" in schema:
        return frozenset({"object"})
    if "items" in schema:
        return frozenset({"array"})
    return frozenset()


def _fmt(types: TypeSet) -> str:
    return "|".join(sorted(types)) if types else "any"


def _is_widening(old: TypeSet, new: TypeSet) -> bool:
    """True when `new` accepts everything `old` did (strict superset, int -> number)."""
    if old == new:
        return False
    return all(t in new or (t == "integer" and "number" in new) for t in old)


def _properties(doc: dict[str, Any], schema: Any) -> dict[str, Any]:
    """Top-level properties of an object schema (array items and allOf are unwrapped)."""
    schema = _resolve(doc, schema)
    if not isinstance(schema, dict):
        return {}
    if schema.get("type") == "array" or ("items" in schema and "properties" not in schema):
        return _properties(doc, schema.get("items"))
    props: dict[str, Any] = {}
    for sub in schema.get("allOf", []) or []:
        props.update(_properties(doc, sub))
    own = schema.get("properties")
    if isinstance(own, dict):
        props.update(own)
    return props


def _json_schema(doc: dict[str, Any], container: Any) -> Any:
    container = _resolve(doc, container)
    content = container.get("content") if isinstance(container, dict) else None
    if not isinstance(content, dict) or not content:
        return None
    media = "application/json" if "application/json" in content else sorted(content)[0]
    entry = content.get(media)
    return entry.get("schema") if isinstance(entry, dict) else None


def _fields(doc: dict[str, Any], op: dict[str, Any], location: str) -> dict[str, TypeSet]:
    if location == "request":
        schema = _json_schema(doc, op.get("requestBody"))
    else:
        responses = op.get("responses") or {}
        ok = sorted(str(c) for c in responses if str(c).startswith("2"))
        schema = _json_schema(doc, responses.get(ok[0])) if ok else None
        if schema is None and ok:
            schema = _json_schema(doc, responses.get(int(ok[0]))) if ok[0].isdigit() else None
    return {name: _type_set(doc, sub) for name, sub in _properties(doc, schema).items()}


def _params(
    doc: dict[str, Any], path_item: dict[str, Any], op: dict[str, Any]
) -> dict[tuple[str, str], tuple[TypeSet, bool]]:
    merged: dict[tuple[str, str], tuple[TypeSet, bool]] = {}
    for raw in list(path_item.get("parameters") or []) + list(op.get("parameters") or []):
        param = _resolve(doc, raw)
        if not isinstance(param, dict) or "name" not in param:
            continue
        key = (str(param["name"]), str(param.get("in", "query")))
        required = bool(param.get("required", False)) or key[1] == "path"
        merged[key] = (_type_set(doc, param.get("schema")), required)
    return merged


def _operations(
    doc: dict[str, Any],
) -> dict[tuple[str, str], tuple[dict[str, Any], dict[str, Any]]]:
    ops: dict[tuple[str, str], tuple[dict[str, Any], dict[str, Any]]] = {}
    paths = doc.get("paths") or {}
    for path, item in paths.items():
        if not isinstance(item, dict):
            continue
        for method in HTTP_METHODS:
            op = item.get(method)
            if isinstance(op, dict):
                ops[(str(path), method.upper())] = (item, op)
    return ops


def _scheme_descriptor(scheme: Any) -> str:
    if not isinstance(scheme, dict):
        return "unknown"
    kind = str(scheme.get("type", "unknown"))
    if kind == "apiKey":
        return f"apiKey({scheme.get('in', '?')}:{scheme.get('name', '?')})"
    if kind == "http":
        return f"http({scheme.get('scheme', '?')})"
    return kind


def _schemes(doc: dict[str, Any]) -> dict[str, str]:
    raw = (doc.get("components") or {}).get("securitySchemes") or {}
    return {str(name): _scheme_descriptor(_resolve(doc, s)) for name, s in raw.items()}


def _last_static(path: str) -> str:
    segs = [x for x in path.split("/") if x and not x.startswith("{")]
    return segs[-1].lower().rstrip("s") if segs else ""


def _replacement_hint(
    path: str,
    method: str,
    old_ops: dict[tuple[str, str], Any],
    new_ops: dict[tuple[str, str], Any],
) -> str | None:
    """Single v2-only endpoint with the same method and last path word (refund ~ refunds)."""
    stem = _last_static(path)
    if not stem:
        return None
    found = [
        f"{m} {p}"
        for (p, m) in sorted(new_ops)
        if (p, m) not in old_ops and m == method and _last_static(p) == stem
    ]
    return found[0] if len(found) == 1 else None


# --------------------------------------------------------------------------- rules
def _diff_fields(
    path: str, method: str, location: str, old: dict[str, TypeSet], new: dict[str, TypeSet]
) -> list[BreakingChange]:
    out: list[BreakingChange] = []
    removed = sorted(set(old) - set(new))
    added = sorted(set(new) - set(old))
    unused = list(added)
    for name in removed:
        match = next((a for a in unused if new[a] == old[name] and old[name]), None)
        if match is not None:
            unused.remove(match)
            out.append(
                BreakingChange(
                    ChangeType.FIELD_RENAMED,
                    Severity.MAJOR,
                    path,
                    method,
                    field=name,
                    location=location,
                    old_name=name,
                    new_name=match,
                    old_value=_fmt(old[name]),
                    new_value=_fmt(new[match]),
                    replacement=match,
                )
            )
        else:
            out.append(
                BreakingChange(
                    ChangeType.FIELD_REMOVED,
                    Severity.MAJOR,
                    path,
                    method,
                    field=name,
                    location=location,
                    old_name=name,
                    old_value=_fmt(old[name]),
                )
            )
    for name in sorted(set(old) & set(new)):
        o, n = old[name], new[name]
        if o and n and o != n and not _is_widening(o, n):
            out.append(
                BreakingChange(
                    ChangeType.TYPE_CHANGED,
                    Severity.MAJOR,
                    path,
                    method,
                    field=name,
                    location=location,
                    old_value=_fmt(o),
                    new_value=_fmt(n),
                )
            )
    return out


def _diff_params(
    path: str,
    method: str,
    old: dict[tuple[str, str], tuple[TypeSet, bool]],
    new: dict[tuple[str, str], tuple[TypeSet, bool]],
) -> list[BreakingChange]:
    out: list[BreakingChange] = []
    for key in sorted(new):
        name, where = key
        n_types, n_req = new[key]
        if key not in old:
            if n_req and where != "path":
                out.append(
                    BreakingChange(
                        ChangeType.PARAM_BECAME_REQUIRED,
                        Severity.MAJOR,
                        path,
                        method,
                        field=name,
                        location="parameter",
                        old_value="absent",
                        new_value=f"required {where} parameter ({_fmt(n_types)})",
                    )
                )
            continue
        o_types, o_req = old[key]
        if n_req and not o_req:
            out.append(
                BreakingChange(
                    ChangeType.PARAM_BECAME_REQUIRED,
                    Severity.MAJOR,
                    path,
                    method,
                    field=name,
                    location="parameter",
                    old_value="optional",
                    new_value=f"required {where} parameter ({_fmt(n_types)})",
                )
            )
        if o_types and n_types and o_types != n_types and not _is_widening(o_types, n_types):
            out.append(
                BreakingChange(
                    ChangeType.TYPE_CHANGED,
                    Severity.MAJOR,
                    path,
                    method,
                    field=name,
                    location="parameter",
                    old_value=_fmt(o_types),
                    new_value=_fmt(n_types),
                )
            )
    return out


def _diff_auth(v1: dict[str, Any], v2: dict[str, Any]) -> list[BreakingChange]:
    old, new = _schemes(v1), _schemes(v2)
    out: list[BreakingChange] = []
    for name in sorted(set(old) | set(new)):
        o, n = old.get(name), new.get(name)
        if o != n:
            out.append(
                BreakingChange(
                    ChangeType.AUTH_CHANGED,
                    Severity.CRITICAL,
                    field=name,
                    old_value=o,
                    new_value=n,
                )
            )
    return out


def diff_specs(v1: Spec, v2: Spec) -> list[BreakingChange]:
    """Compute breaking changes from v1 to v2, deterministically ordered."""
    d1, d2 = v1.document, v2.document
    ops1, ops2 = _operations(d1), _operations(d2)
    changes: list[BreakingChange] = []
    for key in sorted(ops1):
        path, method = key
        if key not in ops2:
            changes.append(
                BreakingChange(
                    ChangeType.ENDPOINT_REMOVED,
                    Severity.CRITICAL,
                    path,
                    method,
                    replacement=_replacement_hint(path, method, ops1, ops2),
                )
            )
            continue
        (item1, op1), (item2, op2) = ops1[key], ops2[key]
        for location in ("request", "response"):
            changes += _diff_fields(
                path, method, location, _fields(d1, op1, location), _fields(d2, op2, location)
            )
        changes += _diff_params(path, method, _params(d1, item1, op1), _params(d2, item2, op2))
    changes += _diff_auth(d1, d2)
    changes += diff_server_base_url(d1, d2)
    return sorted(changes, key=lambda c: c.sort_key)
