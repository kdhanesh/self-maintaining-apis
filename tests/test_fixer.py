from __future__ import annotations

import ast
from pathlib import Path

import pytest

from selfmaintaining.differ.diff import diff_specs
from selfmaintaining.differ.loader import load_specs
from selfmaintaining.errors import FixValidationError
from selfmaintaining.fixer import edits as ed
from selfmaintaining.fixer.deterministic import generate_fixes
from selfmaintaining.models import BreakingChange, ChangeType, Impact, Severity
from selfmaintaining.scanner.scanner import load_repo_files, scan_repo

DEMO = Path(__file__).resolve().parent.parent / "demo"


# ------------------------------------------------------------------ primitives
def test_convert_expr_table() -> None:
    assert ed.convert_expr("x", "integer", "string", ".py") == "str(x)"
    assert ed.convert_expr("x", "integer", "string", ".js") == "String(x)"
    assert ed.convert_expr("x", "string", "integer", ".py") == "int(x)"
    assert ed.convert_expr("x", "string", "integer", ".ts") == "parseInt(x, 10)"
    assert ed.convert_expr("x", "string", "number", ".js") == "Number(x)"
    assert ed.convert_expr("x", "string", "array", ".py") == "[x]"
    assert ed.convert_expr("x", "array", "string", ".py") == "x[0]"
    assert ed.convert_expr("x", "boolean", "string", ".py") is None
    assert ed.convert_expr("x", "object", "integer", ".py") is None


@pytest.mark.parametrize(
    "type_name,py,js",
    [
        ("string", '""', '""'),
        ("integer", "0", "0"),
        ("boolean", "False", "false"),
        ("object", "{}", "{}"),
        ("weird", "None", "null"),
    ],
)
def test_placeholder_typing(type_name, py, js) -> None:
    assert ed.placeholder_for(type_name, ".py") == py
    assert ed.placeholder_for(type_name, ".js") == js


def test_rename_reads_python_forms_and_leaves_comments_and_writes() -> None:
    src = (
        'a = p["old"]\n'
        "b = p.get('old')\n"
        "c = p.old\n"
        'body = {"old": 1}  # old stays in comments, p["old"] too\n'
        "d = p.old()\n"
        "older = 1\n"
    )
    out = ed.rename_reads(src, ".py", "old", "new")
    assert 'a = p["new"]' in out and "b = p.get('new')" in out and "c = p.new\n" in out
    assert 'body = {"old": 1}  # old stays in comments, p["old"] too' in out
    assert "d = p.old()" in out and "older = 1" in out


def test_rename_writes_python_and_js() -> None:
    py = 'x = {"old": 1, "keep": 2}\nf(old=1, other=2)\nold = 5\nif a == old: pass\n'
    out = ed.rename_writes(py, ".py", "old", "new")
    assert '{"new": 1, "keep": 2}' in out and "f(new=1, other=2)" in out
    assert "\nold = 5\n" in out  # plain assignment untouched
    js = 'const o = { old: 1, "old": 2, other: 3 };\nconst p = x.old;\n'
    out = ed.rename_writes(js, ".js", "old", "new")
    assert 'const o = { new: 1, "new": 2, other: 3 };' in out and "x.old;" in out


def test_adapt_reads_wraps_once_and_skips_assignment_targets() -> None:
    src = 'a = p["n"]\nb = p.n\nc = p.get("n")\np["n"] = 3\nd = int(p["n"])\n'
    out = ed.adapt_reads(src, ".py", "n", "string", "integer")
    assert out.splitlines() == [
        'a = int(p["n"])',
        "b = int(p.n)",
        'c = int(p.get("n"))',
        'p["n"] = 3',
        'd = int(p["n"])',
    ]
    js = ed.adapt_reads("const t = pay.n;\n", ".js", "n", "string", "integer")
    assert js == "const t = parseInt(pay.n, 10);\n"


def test_adapt_writes_wraps_value_expression() -> None:
    src = 'body = {"n": compute(a, b), "m": 1}\ncall(n=x + 1, k=2)\n'
    out = ed.adapt_writes(src, ".py", "n", "integer", "string")
    assert 'body = {"n": str(compute(a, b)), "m": 1}' in out and "call(n=str(x + 1), k=2)" in out
    js = ed.adapt_writes("post(u, { n: v, k: 2 });\n", ".js", "n", "integer", "string")
    assert js == "post(u, { n: String(v), k: 2 });\n"
    assert ed.adapt_writes("n = 5\n", ".py", "n", "integer", "string") == "n = 5\n"


def test_insert_param_variants() -> None:
    py = 'r = requests.get(f"{B}/items", params={"limit": 1})\n'
    out, fixed, missing = ed.insert_param(py, ".py", "/items", "GET", "currency", "string")
    assert 'params={"currency": "", "limit": 1}' in out and fixed == 1 and missing == 0
    assert "TODO(selfmaintaining)" in out
    again, fixed2, _ = ed.insert_param(out, ".py", "/items", "GET", "currency", "string")
    assert again == out and fixed2 == 0  # idempotent
    empty, _, _ = ed.insert_param(
        'requests.get(f"{B}/items", params={})\n', ".py", "/items", "GET", "n", "integer"
    )
    assert 'params={"n": 0}' in empty
    nodict, fixed3, missing3 = ed.insert_param(
        'requests.get(f"{B}/items")\n', ".py", "/items", "GET", "n", "integer"
    )
    assert (fixed3, missing3) == (0, 1) and "params" not in nodict
    wrong_verb, f4, m4 = ed.insert_param(
        'requests.post(f"{B}/items", params={})\n', ".py", "/items", "GET", "n", "integer"
    )
    assert (f4, m4) == (0, 0)


def test_swap_header_python_and_js() -> None:
    assert (
        ed.swap_api_key_header('h = {"X-API-Key": key, "A": 1}\n', ".py", "X-API-Key")
        == 'h = {"Authorization": f"Bearer {key}", "A": 1}\n'
    )
    assert ed.swap_api_key_header(
        'const h = { "X-API-Key": process.env.K };\n', ".js", "X-API-Key"
    ) == ('const h = { "Authorization": `Bearer ${process.env.K}` };\n')


def test_validation_catches_broken_code() -> None:
    ed.validate("a.py", "x = 1\n")
    with pytest.raises(FixValidationError):
        ed.validate("a.py", "x = (1\n")
    ed.validate("a.js", "const a = { b: [1, `t${x}`] }; // ) comment\n")
    with pytest.raises(FixValidationError):
        ed.validate("a.js", "const a = { b: [1 };\n")
    with pytest.raises(FixValidationError):
        ed.validate("a.js", 'const a = "oops;\n')


# ------------------------------------------------------------------ generate_fixes
def _change(**kw) -> BreakingChange:
    base = dict(
        change_type=ChangeType.FIELD_RENAMED,
        severity=Severity.MAJOR,
        path="/a",
        method="GET",
        field="old",
        location="response",
        old_name="old",
        new_name="new",
    )
    base.update(kw)
    return BreakingChange(**base)


def _impact(file: str, change: BreakingChange) -> Impact:
    return Impact(file, 1, 1, (), (change.ref,))


def test_unsupported_type_pair_is_unfixable() -> None:
    ch = _change(
        change_type=ChangeType.TYPE_CHANGED,
        old_name=None,
        new_name=None,
        old_value="boolean",
        new_value="string",
    )
    files = {"a.py": 'x = p["old"]\n'}
    res = generate_fixes([ch], [_impact("a.py", ch)], files)
    assert not res.edits and len(res.unfixable) == 1
    assert "boolean" in res.unfixable[0].reason and res.unfixable[0].line_range == (1, 1)


def test_unrecognised_usage_is_reported_not_dropped() -> None:
    ch = _change()
    files = {"a.py": "const_old = old_value  # nothing matching a read shape\nold\n"}
    res = generate_fixes([ch], [_impact("a.py", ch)], files)
    assert not res.edits
    assert res.unfixable and "not recognised" in res.unfixable[0].reason


def test_edit_that_breaks_parsing_is_reverted_and_recorded(monkeypatch) -> None:
    ch = _change()
    files = {"a.py": 'x = p["old"]\n'}
    monkeypatch.setattr(ed, "rename_reads", lambda *a, **k: "x = (\n")
    res = generate_fixes([ch], [_impact("a.py", ch)], files)
    assert not res.edits
    assert "reverted" in res.unfixable[0].reason


def test_demo_fixes_are_valid_complete_and_deterministic() -> None:
    v1, v2 = load_specs(str(DEMO / "paymentsapi_v1.yaml"), str(DEMO / "paymentsapi_v2.yaml"))
    changes = diff_specs(v1, v2)
    impacts = scan_repo(DEMO / "sample_app", changes)
    files = load_repo_files(DEMO / "sample_app", [i.file_path for i in impacts])
    first = generate_fixes(changes, impacts, files)
    assert first == generate_fixes(changes, impacts, files)
    final = {}
    for e in first.edits:
        final[e.file_path] = e.new_text
    ast.parse(final["payments_client.py"])
    py = final["payments_client.py"]
    assert 'payment["customer_ref"]' in py and 'payment["created"]' in py
    assert 'int(payment["amount"])' in py and '"amount": str(amount_cents)' in py
    assert "Authorization" in py and "X-API-Key" not in py
    js = final["checkout.js"]
    assert "payment.customer_ref" in js and "payment.created}" in js and "String(amount)" in js
    assert "created_at" not in py + js
    assert {u.change_ref.split("|")[0] for u in first.unfixable} == {
        "endpoint-removed",
        "field-removed",
    }
    assert any(e.manual_review for e in first.edits)
