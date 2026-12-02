from __future__ import annotations

import copy
from pathlib import Path

from selfmaintaining.differ.diff import diff_specs
from selfmaintaining.differ.loader import load_spec
from selfmaintaining.models import ChangeType, Severity, Spec

DEMO = Path(__file__).resolve().parent.parent / "demo"


def _spec(paths=None, schemes=None, schemas=None) -> Spec:
    return Spec(
        "t",
        {
            "openapi": "3.0.3",
            "paths": paths or {},
            "components": {"securitySchemes": schemes or {}, "schemas": schemas or {}},
        },
    )


def _post(req=None, resp=None, params=None) -> dict:
    op: dict = {
        "responses": {
            "200": {
                "content": {
                    "application/json": {"schema": {"type": "object", "properties": resp or {}}}
                }
            }
        }
    }
    if req is not None:
        op["requestBody"] = {
            "content": {"application/json": {"schema": {"type": "object", "properties": req}}}
        }
    if params is not None:
        op["parameters"] = params
    return {"post": op}


def _types(changes):
    return [c.change_type for c in changes]


def test_endpoint_removed_is_critical() -> None:
    v1 = _spec({"/a": _post(), "/b": _post()})
    v2 = _spec({"/a": _post(), "/c": _post()})
    (c,) = diff_specs(v1, v2)
    assert (c.change_type, c.severity, c.path, c.method) == (
        ChangeType.ENDPOINT_REMOVED,
        Severity.CRITICAL,
        "/b",
        "POST",
    )


def test_field_removed_major_with_location() -> None:
    v1 = _spec({"/a": _post(resp={"x": {"type": "integer"}, "y": {"type": "string"}})})
    v2 = _spec({"/a": _post(resp={"y": {"type": "string"}})})
    (c,) = diff_specs(v1, v2)
    assert c.change_type is ChangeType.FIELD_REMOVED and c.severity is Severity.MAJOR
    assert (c.field, c.location, c.old_value) == ("x", "response", "integer")


def test_field_renamed_requires_same_type() -> None:
    same = diff_specs(
        _spec({"/a": _post(req={"old": {"type": "string"}})}),
        _spec({"/a": _post(req={"new": {"type": "string"}})}),
    )
    assert _types(same) == [ChangeType.FIELD_RENAMED]
    assert (same[0].old_name, same[0].new_name, same[0].location) == ("old", "new", "request")
    diff_type = diff_specs(
        _spec({"/a": _post(req={"old": {"type": "string"}})}),
        _spec({"/a": _post(req={"new": {"type": "integer"}})}),
    )
    assert _types(diff_type) == [ChangeType.FIELD_REMOVED]


def test_type_changed_and_widening_exemption() -> None:
    narrow = diff_specs(
        _spec({"/a": _post(resp={"n": {"type": "integer"}})}),
        _spec({"/a": _post(resp={"n": {"type": "string"}})}),
    )
    assert _types(narrow) == [ChangeType.TYPE_CHANGED]
    assert (narrow[0].old_value, narrow[0].new_value) == ("integer", "string")
    for widened in ({"type": "number"}, {"anyOf": [{"type": "integer"}, {"type": "string"}]}):
        assert not diff_specs(
            _spec({"/a": _post(resp={"n": {"type": "integer"}})}),
            _spec({"/a": _post(resp={"n": widened})}),
        )


def _p(required: bool) -> list:
    return [{"name": "q", "in": "query", "required": required, "schema": {"type": "string"}}]


def test_parameter_became_required_but_not_the_reverse() -> None:
    became = diff_specs(
        _spec({"/a": _post(params=_p(False))}), _spec({"/a": _post(params=_p(True))})
    )
    assert _types(became) == [ChangeType.PARAM_BECAME_REQUIRED]
    assert became[0].old_value == "optional"
    assert not diff_specs(
        _spec({"/a": _post(params=_p(True))}), _spec({"/a": _post(params=_p(False))})
    )


def test_new_required_parameter_is_breaking_new_optional_is_not() -> None:
    assert _types(diff_specs(_spec({"/a": _post()}), _spec({"/a": _post(params=_p(True))}))) == [
        ChangeType.PARAM_BECAME_REQUIRED
    ]
    assert not diff_specs(_spec({"/a": _post()}), _spec({"/a": _post(params=_p(False))}))


def test_auth_changes_are_critical() -> None:
    key = {"type": "apiKey", "in": "header", "name": "X-API-Key"}
    bearer = {"type": "http", "scheme": "bearer"}
    changes = diff_specs(_spec(schemes={"K": key}), _spec(schemes={"B": bearer}))
    assert [(c.field, c.severity) for c in changes] == [
        ("B", Severity.CRITICAL),
        ("K", Severity.CRITICAL),
    ]
    changed = diff_specs(_spec(schemes={"K": key}), _spec(schemes={"K": {**key, "name": "Other"}}))
    assert len(changed) == 1 and "X-API-Key" in (changed[0].old_value or "")


def test_additions_and_identical_specs_are_not_breaking() -> None:
    v1 = _spec({"/a": _post(req={"x": {"type": "string"}})})
    v2 = _spec(
        {"/a": _post(req={"x": {"type": "string"}, "extra": {"type": "string"}}), "/new": _post()}
    )
    assert not diff_specs(v1, v2)
    assert not diff_specs(v1, copy.deepcopy(v1))


def test_ref_resolution() -> None:
    schemas1 = {"P": {"type": "object", "properties": {"a": {"type": "string"}}}}
    schemas2 = {"P": {"type": "object", "properties": {"b": {"type": "string"}}}}
    ref = {
        "post": {
            "responses": {
                "200": {
                    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/P"}}}
                }
            }
        }
    }
    (c,) = diff_specs(_spec({"/a": ref}, schemas=schemas1), _spec({"/a": ref}, schemas=schemas2))
    assert c.change_type is ChangeType.FIELD_RENAMED


def test_output_is_deterministic_and_sorted() -> None:
    v1, v2 = (
        load_spec(str(DEMO / "paymentsapi_v1.yaml")),
        load_spec(str(DEMO / "paymentsapi_v2.yaml")),
    )
    first, second = diff_specs(v1, v2), diff_specs(v1, v2)
    assert first == second
    assert first == sorted(first, key=lambda c: c.sort_key)


def test_demo_specs_exercise_every_change_type() -> None:
    v1, v2 = (
        load_spec(str(DEMO / "paymentsapi_v1.yaml")),
        load_spec(str(DEMO / "paymentsapi_v2.yaml")),
    )
    changes = diff_specs(v1, v2)
    assert {c.change_type for c in changes} == set(ChangeType)
    summary = {(c.change_type.value, c.location, c.field) for c in changes}
    assert ("field-renamed", "response", "created_at") in summary
    assert ("field-renamed", "response", "customer_id") in summary
    assert ("field-removed", "response", "legacy_flag") in summary
    assert ("type-changed", "request", "amount") in summary
    assert ("parameter-became-required", "parameter", "currency") in summary
    assert any(
        c.change_type is ChangeType.ENDPOINT_REMOVED and c.path == "/payments/{id}/refund"
        for c in changes
    )
    assert not any(c.path == "/customers/{id}/cards" for c in changes)  # added field only
