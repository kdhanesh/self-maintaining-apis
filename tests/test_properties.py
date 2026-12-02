"""Hypothesis property tests. Feature: self-maintaining-apis."""

from __future__ import annotations

import ast
import keyword
import re

from hypothesis import given, settings
from hypothesis import strategies as st

from selfmaintaining.differ.diff import diff_specs
from selfmaintaining.fixer import edits as ed
from selfmaintaining.fixer.deterministic import generate_fixes
from selfmaintaining.models import ChangeType, Impact, Spec
from selfmaintaining.patcher.patcher import build_patch
from selfmaintaining.scanner.patterns import field_regex

SETTINGS = settings(max_examples=150, deadline=None)
TYPES = ["string", "integer", "number", "boolean", "array", "object"]
NAMES = st.sampled_from(["alpha", "beta", "gamma", "delta", "eps", "zeta", "eta", "theta"])
FIELDS = st.dictionaries(NAMES, st.sampled_from(TYPES), max_size=6)


def _spec(req: dict[str, str], resp: dict[str, str], extra_paths: dict | None = None) -> Spec:
    def props(d: dict[str, str]) -> dict:
        return {k: {"type": v} for k, v in d.items()}

    op = {
        "requestBody": {
            "content": {
                "application/json": {"schema": {"type": "object", "properties": props(req)}}
            }
        },
        "responses": {
            "200": {
                "content": {
                    "application/json": {"schema": {"type": "object", "properties": props(resp)}}
                }
            }
        },
    }
    paths = {"/x": {"post": op}, **(extra_paths or {})}
    return Spec("t", {"openapi": "3.0.3", "paths": paths})


def _widening(old: str, new: str) -> bool:
    return old == "integer" and new == "number"


@SETTINGS
@given(req1=FIELDS, req2=FIELDS, resp1=FIELDS, resp2=FIELDS)
def test_property_1_diff_soundness(req1, req2, resp1, resp2) -> None:
    """Feature: self-maintaining-apis, Property 1: every reported change is a real v1->v2 difference."""
    for c in diff_specs(_spec(req1, resp1), _spec(req2, resp2)):
        old, new = (req1, req2) if c.location == "request" else (resp1, resp2)
        if c.change_type is ChangeType.FIELD_REMOVED:
            assert c.field in old and c.field not in new
        elif c.change_type is ChangeType.FIELD_RENAMED:
            assert c.old_name in old and c.old_name not in new
            assert c.new_name in new and c.new_name not in old
            assert old[c.old_name] == new[c.new_name]
        elif c.change_type is ChangeType.TYPE_CHANGED:
            assert c.field in old and c.field in new and old[c.field] != new[c.field]
            assert not _widening(old[c.field], new[c.field])
        else:
            raise AssertionError(f"unexpected change type {c.change_type}")


@SETTINGS
@given(req=FIELDS, resp=FIELDS, added_req=FIELDS, added_resp=FIELDS)
def test_property_1b_diff_completeness_for_removals(req, resp, added_req, added_resp) -> None:
    """Every removed field is reported (as removed or renamed)."""
    v2_req = {k: v for k, v in req.items() if k != "alpha"}
    changes = diff_specs(_spec(req, resp), _spec(v2_req, resp))
    if "alpha" in req:
        assert any(c.location == "request" and "alpha" in (c.field, c.old_name) for c in changes)
    else:
        assert not changes


@SETTINGS
@given(req=FIELDS, resp=FIELDS, extra_req=FIELDS, extra_resp=FIELDS)
def test_property_2_v2_additions_never_breaking(req, resp, extra_req, extra_resp) -> None:
    """Feature: self-maintaining-apis, Property 2: v2 additions (fields, endpoints, optional params) are not breaking."""
    v2_req = {**{f"new_{k}": v for k, v in extra_req.items()}, **req}
    v2_resp = {**{f"new_{k}": v for k, v in extra_resp.items()}, **resp}
    new_endpoint = {
        "/brand-new": {
            "get": {
                "responses": {"200": {}},
                "parameters": [
                    {"name": "opt", "in": "query", "required": False, "schema": {"type": "string"}}
                ],
            }
        }
    }
    assert diff_specs(_spec(req, resp), _spec(v2_req, v2_resp, new_endpoint)) == []


_IDENT = st.from_regex(r"[a-z][a-z0-9_]{0,8}", fullmatch=True).filter(
    lambda s: s not in {"old", "new"} and not keyword.iskeyword(s) and not keyword.issoftkeyword(s)
)
_TEMPLATES = [
    '{v} = {o}["old"]',
    '{v} = {o}.get("old")',
    "{v} = {o}.old",
    'print({o}["old"], {o}["keep"])',
    '{v} = {{"old": 1}}',
    "{v} = 1  # {o}['old'] in comment",
    "def {v}({o}):\n    return {o}['old']",
]


@SETTINGS
@given(idents=st.lists(st.tuples(_IDENT, _IDENT), min_size=1, max_size=6), picks=st.data())
def test_property_3_fix_safety_rename_reads(idents, picks) -> None:
    """Feature: self-maintaining-apis, Property 3: after a rename the file parses and no read of the old name remains."""
    lines = [picks.draw(st.sampled_from(_TEMPLATES)).format(v=v, o=o) for v, o in idents]
    src = "\n".join(lines) + "\n"
    try:
        ast.parse(src)
    except SyntaxError:
        return  # generator produced invalid source; nothing to assert
    out = ed.rename_reads(src, ".py", "old", "new")
    ast.parse(out)
    code_only = "\n".join(line.split("#")[0] for line in out.splitlines())
    assert not re.search(
        r"\[\s*[\"']old[\"']\s*\]|\.get\(\s*[\"']old[\"']|\.old(?![\w(])", code_only
    )
    assert ed.rename_reads(out, ".py", "old", "new") == out  # idempotent


@SETTINGS
@given(name=NAMES, src_type=st.sampled_from(TYPES), dst_type=st.sampled_from(TYPES), value=_IDENT)
def test_property_3b_type_adaptation_always_parses(name, src_type, dst_type, value) -> None:
    src = f'body = {{"{name}": {value}}}\nx = resp["{name}"]\n'
    if not (ed.type_pair_supported(src_type, dst_type)):
        return
    out = ed.adapt_writes(src, ".py", name, src_type, dst_type)
    out = ed.adapt_reads(out, ".py", name, dst_type, src_type)
    ast.parse(out)


@SETTINGS
@given(t=st.sampled_from(TYPES + ["unknown"]))
def test_property_placeholder_typing(t) -> None:
    ast.parse(ed.placeholder_for(t, ".py"), mode="eval")
    expected = {
        "string": '""',
        "integer": "0",
        "number": "0",
        "boolean": "False",
        "array": "[]",
        "object": "{}",
    }.get(t, "None")
    assert ed.placeholder_for(t, ".py") == expected


@SETTINGS
@given(
    names=st.lists(st.tuples(NAMES, NAMES), min_size=1, max_size=4, unique_by=lambda p: p[0]),
    uses=st.integers(1, 4),
)
def test_property_4_fix_and_patch_determinism(names, uses) -> None:
    """Feature: self-maintaining-apis, Property 4: identical inputs give byte-identical edits and patch."""
    from selfmaintaining.models import BreakingChange, Severity

    olds = {o for o, _ in names}
    changes = [
        BreakingChange(
            ChangeType.FIELD_RENAMED,
            Severity.MAJOR,
            "/x",
            "POST",
            field=o,
            location="response",
            old_name=o,
            new_name=f"{n}_v2",
            old_value="string",
            new_value="string",
        )
        for o, n in names
    ]
    src = "".join(f'v{i} = r["{o}"]\n' for o in sorted(olds) for i in range(uses))
    files = {"a.py": src}
    impacts = [Impact("a.py", 1, 1, (), tuple(c.ref for c in changes))]
    first = generate_fixes(changes, impacts, files)
    assert first == generate_fixes(changes, impacts, files)
    assert build_patch(first) == build_patch(generate_fixes(changes, impacts, files))
    for e in first.edits:
        ast.parse(e.new_text)


@SETTINGS
@given(name=NAMES)
def test_scanner_pattern_has_word_boundaries(name) -> None:
    assert field_regex(name).search(f"x = d['{name}']")
    assert not field_regex(name).search(f"{name}_suffix prefix_{name}")
