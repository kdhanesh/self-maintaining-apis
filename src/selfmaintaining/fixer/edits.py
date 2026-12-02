"""Per-language rewrite primitives shared by the deterministic and LLM fixers.

Everything here is a pure `str -> str` transformation on source text. Rewrites only touch
the code part of a line (trailing comments are preserved) and every edited file is
re-validated (`ast.parse` for Python, bracket/quote balance for JS/TS) before it is accepted.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable
from pathlib import PurePosixPath

from selfmaintaining.errors import FixValidationError
from selfmaintaining.scanner.patterns import comment_start, path_regex

# ------------------------------------------------------------------ type adaptation
_SCALARS = {"string", "integer", "number"}


def convert_expr(expr: str, old: str, new: str, suffix: str) -> str | None:
    """Wrap `expr` so a value of JSON type `old` becomes JSON type `new`; None if unsupported."""
    if old == new:
        return None
    py = suffix == ".py"
    if new == "string" and old in {"integer", "number"}:
        return f"str({expr})" if py else f"String({expr})"
    if old in _SCALARS and new in {"integer", "number"}:
        if new == "integer":
            return f"int({expr})" if py else f"parseInt({expr}, 10)"
        return f"float({expr})" if py else f"Number({expr})"
    if old in _SCALARS and new == "array":
        return f"[{expr}]"
    if old == "array" and new in _SCALARS:
        return f"{expr}[0]"
    return None


def type_pair_supported(old: str, new: str) -> bool:
    return convert_expr("x", old, new, ".py") is not None


def placeholder_for(type_name: str, suffix: str) -> str:
    py = suffix == ".py"
    return {
        "string": '""',
        "integer": "0",
        "number": "0",
        "boolean": "False" if py else "false",
        "array": "[]",
        "object": "{}",
    }.get(type_name, "None" if py else "null")


# ------------------------------------------------------------------ line machinery
def _split_code(line: str, suffix: str) -> tuple[str, str]:
    idx = comment_start(line, suffix)
    return line[:idx], line[idx:]


def map_code(text: str, suffix: str, fn: Callable[[str], str]) -> str:
    """Apply `fn` to the code part of every line, leaving comments untouched."""
    out: list[str] = []
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        eol = line[len(body) :]
        code, comment = _split_code(body, suffix)
        out.append(fn(code) + comment + eol)
    return "".join(out)


def value_end(code: str, start: int) -> tuple[int, int]:
    """Bounds (start, end) of the expression beginning at `start` (after whitespace)."""
    i = start
    while i < len(code) and code[i] in " \t":
        i += 1
    begin = i
    depth = 0
    quote: str | None = None
    while i < len(code):
        ch = code[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'`":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif ch == "," and depth == 0:
            break
        i += 1
    end = i
    while end > begin and code[end - 1] in " \t":
        end -= 1
    return begin, end


def _prev_nonspace(code: str, idx: int) -> str:
    j = idx - 1
    while j >= 0 and code[j] in " \t":
        j -= 1
    return code[j] if j >= 0 else ""


def _follows(code: str, idx: int, openers: str) -> bool:
    """True when the previous non-space character before `idx` is one of `openers`."""
    prev = _prev_nonspace(code, idx)
    return prev != "" and prev in openers


def _ident(name: str) -> str:
    return re.escape(name)


def _is_identifier(name: str) -> bool:
    return re.fullmatch(r"[A-Za-z_$][\w$]*", name) is not None


# ------------------------------------------------------------------ rename
def rename_reads(text: str, suffix: str, old: str, new: str) -> str:
    """Rename a response field wherever the code reads it."""
    o = _ident(old)
    subscript = re.compile(rf"\[\s*([\"'])({o})\1\s*\]")
    getter = re.compile(rf"\.get\(\s*([\"'])({o})\1")
    attr = re.compile(rf"(?<=\.)({o})(?![\w$])(?!\s*\()")

    def fn(code: str) -> str:
        code = subscript.sub(lambda m: f"[{m.group(1)}{new}{m.group(1)}]", code)
        code = getter.sub(lambda m: f".get({m.group(1)}{new}{m.group(1)}", code)
        return attr.sub(new, code)

    return map_code(text, suffix, fn)


def rename_writes(text: str, suffix: str, old: str, new: str) -> str:
    """Rename a request field wherever the code builds it (dict/object keys, kwargs)."""
    o = _ident(old)
    quoted = re.compile(rf"([\"'])({o})\1(\s*:)")
    js_key = re.compile(rf"(?<![\w$.\"'-])({o})(\s*:)(?!:)")
    py_kwarg = re.compile(rf"(?<![\w.$])({o})(\s*=)(?!=)")

    def fn(code: str) -> str:
        code = quoted.sub(lambda m: f"{m.group(1)}{new}{m.group(1)}{m.group(3)}", code)
        if suffix == ".py":
            return py_kwarg.sub(
                lambda m: new + m.group(2) if _follows(m.string, m.start(), "(,") else m.group(0),
                code,
            )
        return js_key.sub(
            lambda m: new + m.group(2) if _follows(m.string, m.start(), "{,") else m.group(0),
            code,
        )

    return map_code(text, suffix, fn)


# ------------------------------------------------------------------ type adaptation rewrites
_WRAPPERS = ("int(", "str(", "float(", "String(", "Number(", "parseInt(")


def _already_wrapped(code: str, start: int) -> bool:
    return code[:start].endswith(_WRAPPERS)


def adapt_reads(text: str, suffix: str, field: str, from_type: str, to_type: str) -> str:
    """Response field arrived as `from_type`; code expects `to_type`: wrap each read."""
    f = _ident(field)
    chain = r"[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*"
    patterns = [
        re.compile(rf"(?<![\w$.\]]){chain}\[\s*([\"']){f}\1\s*\](?!\s*=(?!=))"),
        re.compile(rf"(?<![\w$.\]]){chain}\.get\(\s*([\"']){f}\1\s*\)"),
        re.compile(rf"(?<![\w$.]){chain}\.{f}(?![\w$])(?!\s*(?:\(|=(?!=)))"),
    ]

    def wrap(m: re.Match[str]) -> str:
        if _already_wrapped(m.string, m.start()):
            return m.group(0)
        return convert_expr(m.group(0), from_type, to_type, suffix) or m.group(0)

    def fn(code: str) -> str:
        for pat in patterns:
            code = pat.sub(wrap, code)
        return code

    return map_code(text, suffix, fn)


def adapt_writes(text: str, suffix: str, field: str, from_type: str, to_type: str) -> str:
    """Request field must now be sent as `to_type`: wrap the value expression being sent."""
    f = _ident(field)
    quoted = re.compile(rf"([\"']){f}\1\s*:\s*")
    js_key = re.compile(rf"(?<![\w$.\"'-]){f}\s*:(?!:)\s*")
    py_kwarg = re.compile(rf"(?<![\w.$]){f}\s*=(?!=)\s*")

    def rewrite(code: str, pat: re.Pattern[str], openers: str) -> str:
        pos = 0
        out: list[str] = []
        for m in pat.finditer(code):
            if m.start() < pos:
                continue
            if openers and not _follows(code, m.start(), openers):
                continue
            begin, end = value_end(code, m.end())
            if begin >= end or _already_wrapped(code, begin):
                continue
            wrapped = convert_expr(code[begin:end], from_type, to_type, suffix)
            if wrapped is None:
                continue
            out.append(code[pos:begin])
            out.append(wrapped)
            pos = end
        out.append(code[pos:])
        return "".join(out)

    def fn(code: str) -> str:
        code = rewrite(code, quoted, "")
        if suffix == ".py":
            return rewrite(code, py_kwarg, "(,")
        return rewrite(code, js_key, "{,")

    return map_code(text, suffix, fn)


# ------------------------------------------------------------------ required parameter
def insert_param(
    text: str, suffix: str, path: str, method: str, name: str, type_name: str
) -> tuple[str, int, int]:
    """Add `name: <placeholder>` to the `params` dict of calls to `method path`.

    Returns (new_text, call_sites_fixed, call_sites_without_params_dict).
    """
    route = path_regex(path)
    verb = re.compile(rf"\b{re.escape(method.lower())}\b", re.IGNORECASE)
    params = re.compile(r"\bparams\s*[=:]\s*\{\s*")
    fixed = 0
    missing = 0
    py = suffix == ".py"
    value = placeholder_for(type_name, suffix)
    key = f'"{name}"' if py or not _is_identifier(name) else name
    todo = f"TODO(selfmaintaining): '{name}' is now required, confirm this value"

    out: list[str] = []
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        eol = line[len(body) :]
        code, comment = _split_code(body, suffix)
        if route.search(code) and verb.search(code):
            m = params.search(code)
            if m is None:
                missing += 1
            elif re.search(
                rf"(?<![\w$])[\"']?{re.escape(name)}[\"']?\s*:|(?<![\w$]){re.escape(name)}(?=\s*[,}}])",
                code[m.end() :],
            ):
                pass  # call site already passes the parameter
            else:
                tail = code[m.end() :]
                sep = "" if tail.lstrip().startswith("}") else ", "
                code = code[: m.end()] + f"{key}: {value}{sep}" + tail
                if not comment:
                    marker = "#" if py else "//"
                    comment = f"  {marker} {todo}"
                fixed += 1
        out.append(code + comment + eol)
    return "".join(out), fixed, missing


# ------------------------------------------------------------------ auth header swap
def swap_api_key_header(text: str, suffix: str, header: str) -> str:
    """`"X-API-Key": k` -> `"Authorization": f"Bearer {k}"` (bearer scheme replaced apiKey)."""
    pat = re.compile(rf"([\"']){re.escape(header)}\1(\s*:\s*)", re.IGNORECASE)
    py = suffix == ".py"

    def fn(code: str) -> str:
        pos = 0
        out: list[str] = []
        for m in pat.finditer(code):
            if m.start() < pos:
                continue
            begin, end = value_end(code, m.end())
            if begin >= end:
                continue
            expr = code[begin:end]
            plain = not any(ch in expr for ch in "\"'`{}\\")
            if py:
                bearer = f'f"Bearer {{{expr}}}"' if plain else f'"Bearer " + str({expr})'
            else:
                bearer = f"`Bearer ${{{expr}}}`" if plain else f'"Bearer " + String({expr})'
            out.append(code[pos : m.start()])
            out.append(f'"Authorization"{m.group(2)}{bearer}')
            pos = end
        out.append(code[pos:])
        return "".join(out)

    return map_code(text, suffix, fn)


# ------------------------------------------------------------------ validation
def _balanced(text: str) -> str | None:
    """Lightweight JS/TS sanity check: brackets and quotes balance outside comments."""
    stack: list[tuple[str, int]] = []
    pairs = {")": "(", "]": "[", "}": "{"}
    i, line = 0, 1
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\n":
            line += 1
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end < 0:
                return f"unterminated block comment (line {line})"
            line += text.count("\n", i, end)
            i = end + 2
            continue
        elif ch in "\"'`":
            start_line = line
            i += 1
            while i < n and text[i] != ch:
                if text[i] == "\\":
                    i += 1
                elif text[i] == "\n":
                    line += 1
                    if ch != "`":
                        return f"unterminated string (line {start_line})"
                i += 1
            if i >= n:
                return f"unterminated string (line {start_line})"
        elif ch in "([{":
            stack.append((ch, line))
        elif ch in ")]}":
            if not stack or stack[-1][0] != pairs[ch]:
                return f"unbalanced '{ch}' (line {line})"
            stack.pop()
        i += 1
    if stack:
        return f"unclosed '{stack[-1][0]}' (line {stack[-1][1]})"
    return None


def validate(file_path: str, text: str) -> None:
    """Raise FixValidationError if `text` no longer looks like valid source."""
    suffix = PurePosixPath(file_path).suffix
    if suffix == ".py":
        try:
            ast.parse(text)
        except SyntaxError as exc:
            raise FixValidationError(
                file_path, f"Python syntax error: {exc.msg} (line {exc.lineno})"
            ) from exc
    else:
        problem = _balanced(text)
        if problem:
            raise FixValidationError(file_path, problem)
