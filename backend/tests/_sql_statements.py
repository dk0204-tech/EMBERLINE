"""Split a Goose migration into executable PostgreSQL statements.

Semicolons inside line comments, block comments, single-quoted
strings, and dollar-quoted strings do not end a statement.
"""

from __future__ import annotations

import re


def extract_sql_statements(raw: str) -> list[str]:
    up_match = re.search(r"--\s*\+goose Up(.*?)--\s*\+goose Down", raw, re.S)
    up = up_match.group(1) if up_match else raw
    statements: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(up)
    while i < n:
        if up.startswith("--", i):
            end = up.find(chr(10), i)
            i = n if end == -1 else end
            continue
        if up.startswith("/*", i):
            end = up.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue
        ch = up[i]
        if ch == "'":
            j = i + 1
            while j < n:
                if up[j] == "'":
                    if j + 1 < n and up[j + 1] == "'":
                        j += 2
                        continue
                    break
                j += 1
            buf.append(up[i:j + 1])
            i = j + 1
            continue
        if ch == "$":
            m = re.match(r"\$[A-Za-z_][A-Za-z0-9_]*\$|\$\$", up[i:])
            if m:
                tag = m.group(0)
                end = up.find(tag, i + len(tag))
                if end != -1:
                    buf.append(up[i:end + len(tag)])
                    i = end + len(tag)
                    continue
        if ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                statements.append(stmt)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    stmt = "".join(buf).strip()
    if stmt:
        statements.append(stmt)
    return statements
