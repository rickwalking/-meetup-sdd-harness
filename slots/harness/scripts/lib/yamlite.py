#!/usr/bin/env python3
"""yamlite — a tiny, STRICT, stdlib-only YAML subset loader.

install.sh's contract is bash+git+python3+rsync only — pyyaml is NOT guaranteed
(the e2e Dockerfile deliberately ships bare python3 to mimic a clean laptop). The
P0 scripts prefer real pyyaml when present; when it is absent they fall back to
THIS loader, which parses only the constrained, MODULE-OWNED schemas the P0
scripts read:

  - assets/reviewer-catalog.yaml   (mapping + a block list of flat mappings)
  - reviewers.yaml                 (flat mapping + one string list)
  - _bmad/harness.yaml             (nested mappings; we only need
                                    external_review.reviewers, but the whole file
                                    must parse — including the shipped profile:
                                    flow maps/lists, block lists of flow maps,
                                    quoted regex strings with escapes, comments)

It supports: full-line + inline comments (quote/escape aware), block mappings by
indentation, block sequences (`- item` and `- key: val` mapping items), flow
sequences `[a, b]` and flow mappings `{k: v}`, scalars (bool true/false, int,
float, null/~, single/double-quoted with escapes, and bare strings).

It is deliberately STRICT: anything outside that subset raises YamliteError so a
caller fails loud rather than silently mis-reading a controlled file. Real pyyaml
stays authoritative wherever it is installed.
"""

from __future__ import annotations


class YamliteError(Exception):
    pass


# ─── comment stripping (quote + escape aware) ───────────────────────────────
def _strip_comment(line: str) -> str:
    out = []
    i = 0
    n = len(line)
    quote = None
    while i < n:
        c = line[i]
        if quote == '"':
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(line[i + 1])
                i += 2
                continue
            if c == '"':
                quote = None
        elif quote == "'":
            out.append(c)
            if c == "'":
                if i + 1 < n and line[i + 1] == "'":  # '' escapes a single quote
                    out.append("'")
                    i += 2
                    continue
                quote = None
        else:
            if c == '"':
                quote = '"'
                out.append(c)
            elif c == "'":
                quote = "'"
                out.append(c)
            elif c == "#" and (i == 0 or line[i - 1] in " \t"):
                break  # inline/full-line comment start
            else:
                out.append(c)
        i += 1
    return "".join(out).rstrip()


# ─── scalar parsing ─────────────────────────────────────────────────────────
def _unescape_double(s: str) -> str:
    out = []
    i = 0
    mapping = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "'": "'", "/": "/", "0": "\0"}
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            out.append(mapping.get(s[i + 1], s[i + 1]))
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _unquote(s: str) -> str:
    q = s[0]
    inner = s[1:-1]
    if q == '"':
        return _unescape_double(inner)
    return inner.replace("''", "'")


def _parse_scalar(s: str):
    s = s.strip()
    if s == "":
        return None
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        return _unquote(s)
    low = s.lower()
    if low in ("true",):
        return True
    if low in ("false",):
        return False
    if low in ("null", "~"):
        return None
    # int
    try:
        if s == str(int(s)):
            return int(s)
    except ValueError:
        pass
    # float (must look numeric — avoid turning "glm-5.2" into a float)
    try:
        f = float(s)
        if any(ch.isalpha() for ch in s):
            raise ValueError
        return f
    except ValueError:
        pass
    return s


# ─── flow collections ───────────────────────────────────────────────────────
def _skip_ws(s: str, i: int) -> int:
    while i < len(s) and s[i] in " \t":
        i += 1
    return i


def _flow_quoted(s: str, i: int):
    q = s[i]
    j = i + 1
    while j < len(s):
        c = s[j]
        if q == '"' and c == "\\":
            j += 2
            continue
        if c == q:
            if q == "'" and j + 1 < len(s) and s[j + 1] == "'":
                j += 2
                continue
            return _unquote(s[i : j + 1]), j + 1
        j += 1
    raise YamliteError(f"unterminated quote in flow scalar: {s[i:]!r}")


def _flow_value(s: str, i: int):
    i = _skip_ws(s, i)
    if i >= len(s):
        raise YamliteError("unexpected end of flow value")
    c = s[i]
    if c == "[":
        return _flow_seq(s, i)
    if c == "{":
        return _flow_map(s, i)
    if c in ("'", '"'):
        return _flow_quoted(s, i)
    j = i
    while j < len(s) and s[j] not in ",]}":
        j += 1
    return _parse_scalar(s[i:j].strip()), j


def _flow_key(s: str, i: int):
    i = _skip_ws(s, i)
    if i < len(s) and s[i] in ("'", '"'):
        return _flow_quoted(s, i)
    j = i
    while j < len(s) and s[j] != ":":
        j += 1
    return _parse_scalar(s[i:j].strip()), j


def _flow_seq(s: str, i: int):
    i += 1  # past '['
    result = []
    i = _skip_ws(s, i)
    if i < len(s) and s[i] == "]":
        return result, i + 1
    while True:
        val, i = _flow_value(s, i)
        result.append(val)
        i = _skip_ws(s, i)
        if i >= len(s):
            raise YamliteError("unterminated flow sequence")
        if s[i] == ",":
            i = _skip_ws(s, i + 1)
            if i < len(s) and s[i] == "]":
                return result, i + 1
            continue
        if s[i] == "]":
            return result, i + 1
        raise YamliteError(f"bad flow sequence near {s[i:]!r}")


def _flow_map(s: str, i: int):
    i += 1  # past '{'
    result = {}
    i = _skip_ws(s, i)
    if i < len(s) and s[i] == "}":
        return result, i + 1
    while True:
        key, i = _flow_key(s, i)
        i = _skip_ws(s, i)
        if i >= len(s) or s[i] != ":":
            raise YamliteError(f"expected ':' in flow mapping near {s[i:]!r}")
        val, i = _flow_value(s, i + 1)
        result[key] = val
        i = _skip_ws(s, i)
        if i >= len(s):
            raise YamliteError("unterminated flow mapping")
        if s[i] == ",":
            i = _skip_ws(s, i + 1)
            if i < len(s) and s[i] == "}":
                return result, i + 1
            continue
        if s[i] == "}":
            return result, i + 1
        raise YamliteError(f"bad flow mapping near {s[i:]!r}")


def _parse_scalar_or_flow(s: str):
    s = s.strip()
    if s.startswith("["):
        val, _ = _flow_seq(s, 0)
        return val
    if s.startswith("{"):
        val, _ = _flow_map(s, 0)
        return val
    return _parse_scalar(s)


# ─── key/colon detection (quote + bracket aware) ────────────────────────────
def _find_key_colon(text: str):
    quote = None
    depth = 0
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if quote == '"':
            if c == "\\":
                i += 2
                continue
            if c == '"':
                quote = None
        elif quote == "'":
            if c == "'":
                if i + 1 < n and text[i + 1] == "'":
                    i += 2
                    continue
                quote = None
        else:
            if c in ("'", '"'):
                quote = c
            elif c in "[{":
                depth += 1
            elif c in "]}":
                depth -= 1
            elif c == ":" and depth == 0:
                if i + 1 >= n or text[i + 1] in " \t":
                    return i
        i += 1
    return None


def _split_key(text: str):
    idx = _find_key_colon(text)
    if idx is None:
        raise YamliteError(f"expected 'key: value' mapping entry: {text!r}")
    key = text[:idx].strip()
    if len(key) >= 2 and key[0] == key[-1] and key[0] in ("'", '"'):
        key = _unquote(key)
    return key, text[idx + 1 :]


def _looks_like_mapping_entry(text: str) -> bool:
    if text[:1] in ("[", "{", '"', "'"):
        return False
    return _find_key_colon(text) is not None


# ─── block parsing (indentation) ────────────────────────────────────────────
def _parse_block(rows, i, indent):
    text = rows[i][1]
    if text == "-" or text.startswith("- "):
        return _parse_seq(rows, i, indent)
    return _parse_map(rows, i, indent)


def _parse_map(rows, i, indent):
    result = {}
    while i < len(rows):
        ind, text = rows[i]
        if ind < indent:
            break
        if ind > indent:
            raise YamliteError(f"unexpected indent at line {i + 1}: {text!r}")
        if text == "-" or text.startswith("- "):
            raise YamliteError(f"sequence item where a mapping key was expected: {text!r}")
        key, rest = _split_key(text)
        rest = rest.strip()
        if rest == "":
            j = i + 1
            if j < len(rows) and rows[j][0] > indent:
                child, i = _parse_block(rows, j, rows[j][0])
                result[key] = child
            elif (
                j < len(rows)
                and rows[j][0] == indent
                and (rows[j][1] == "-" or rows[j][1].startswith("- "))
           ):
                # YAML "zero-indent" block sequence: the `- item` lines sit at the
                # SAME indent as their parent key. Valid for sequences only.
                child, i = _parse_seq(rows, j, indent)
                result[key] = child
            else:
                result[key] = None
                i = j
        else:
            result[key] = _parse_scalar_or_flow(rest)
            i += 1
    return result, i


def _parse_seq(rows, i, indent):
    result = []
    while i < len(rows):
        ind, text = rows[i]
        if ind < indent:
            break
        if ind > indent:
            raise YamliteError(f"unexpected indent in sequence at line {i + 1}: {text!r}")
        if not (text == "-" or text.startswith("- ")):
            break
        item = text[1:].strip()
        if item == "":
            j = i + 1
            if j < len(rows) and rows[j][0] > indent:
                child, i = _parse_block(rows, j, rows[j][0])
                result.append(child)
            else:
                result.append(None)
                i = j
        elif _looks_like_mapping_entry(item):
            # `- key: val` — a mapping item; its keys align at indent+2.
            item_indent = indent + 2
            sub = [(item_indent, item)]
            j = i + 1
            while j < len(rows) and rows[j][0] >= item_indent:
                sub.append(rows[j])
                j += 1
            m, _ = _parse_map(sub, 0, item_indent)
            result.append(m)
            i = j
        else:
            result.append(_parse_scalar_or_flow(item))
            i += 1
    return result, i


def safe_load(stream):
    """Parse a YAML-subset document from a string or a file-like object."""
    text = stream.read() if hasattr(stream, "read") else stream
    if text is None:
        return None
    rows = []
    for raw in text.splitlines():
        content = _strip_comment(raw)
        if content.strip() == "":
            continue
        indent = len(content) - len(content.lstrip(" "))
        rows.append((indent, content.strip()))
    if not rows:
        return None
    value, i = _parse_block(rows, 0, rows[0][0])
    if i != len(rows):
        raise YamliteError(f"trailing unparsed content at line {i + 1}: {rows[i][1]!r}")
    return value
