"""Static validation for LLM-generated Cypher.

Layer 1 of read-only enforcement (layer 2 is executing inside a READ transaction).
Comments and string literals are stripped before keyword scanning so that
`// DELETE` or `'please CREATE'` do not trigger false positives, and so that
keywords hidden in comments cannot smuggle anything past the check.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

FORBIDDEN = [
    "CREATE", "MERGE", "DELETE", "DETACH", "SET", "REMOVE", "DROP", "FOREACH",
    "LOAD", "CALL",
    # extra admin / side-effect keywords. (START/STOP/TERMINATE/SHOW admin commands are
    # only valid as the first token, which ALLOWED_START already rejects; listing them
    # here caused false positives on common variable names like `start`.)
    "ALTER", "GRANT", "REVOKE", "DENY", "RENAME", "USE", "PROFILE", "FINISH",
]
ALLOWED_START = {"MATCH", "OPTIONAL", "WITH", "UNWIND", "RETURN", "EXPLAIN"}
MAX_QUERY_CHARS = 4000

# keyword at a clause position: not part of a property/label (n.set, :Set) and not a map key (set: 1)
_KW_RE = re.compile(r"(?<![\w.$:`])(" + "|".join(FORBIDDEN) + r")(?![\w`])(?!\s*:)",
                    re.IGNORECASE)
_NODE_LABEL_RE = re.compile(r"\(\s*[A-Za-z_]?\w*\s*((?::\s*`?[A-Za-z_]\w*`?\s*)+)")
_REL_TYPE_RE = re.compile(r"\[\s*[A-Za-z_]?\w*\s*:\s*([^\]\*{]+)")
_WHERE_LABEL_RE = re.compile(r"\b[A-Za-z_]\w*\s*:\s*([A-Z][A-Za-z_]*)\b")


@dataclass
class ValidationResult:
    ok: bool
    error: str | None = None
    hint: str | None = None
    cleaned: str = ""
    warnings: list[str] = field(default_factory=list)


def strip_comments_and_strings(q: str) -> str:
    """Replace string literals with '' / "" and remove comments. Backtick-quoted
    identifiers are kept (they can be labels) but their contents cannot form keywords
    because the keyword regex refuses matches adjacent to backticks."""
    out, i, n = [], 0, len(q)
    while i < n:
        c = q[i]
        two = q[i:i + 2]
        if two == "//":
            j = q.find("\n", i)
            i = n if j == -1 else j
            out.append(" ")
        elif two == "/*":
            j = q.find("*/", i + 2)
            i = n if j == -1 else j + 2
            out.append(" ")
        elif c in ("'", '"'):
            j = i + 1
            while j < n and q[j] != c:
                j += 2 if q[j] == "\\" else 1
            out.append(c + c)
            i = j + 1
        elif c == "`":
            j = q.find("`", i + 1)
            j = n - 1 if j == -1 else j
            # keep identifier but neutralise whitespace inside it
            out.append("`" + re.sub(r"\W", "_", q[i + 1:j]) + "`")
            i = j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def validate_cypher(query: str) -> ValidationResult:
    if not isinstance(query, str) or not query.strip():
        return ValidationResult(False, "Empty query.", "Provide a single read-only Cypher query.")
    if len(query) > MAX_QUERY_CHARS:
        return ValidationResult(False, f"Query longer than {MAX_QUERY_CHARS} characters.")
    cleaned = strip_comments_and_strings(query).strip()
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].rstrip()
    if ";" in cleaned:
        return ValidationResult(False, "Multiple statements are not allowed.",
                                "Send exactly one query without semicolons.", cleaned)
    m = _KW_RE.search(cleaned)
    if m:
        kw = m.group(1).upper()
        return ValidationResult(
            False, f"Forbidden keyword '{kw}': this tool is read-only.",
            "Use only MATCH / OPTIONAL MATCH / WHERE / WITH / UNWIND / RETURN / ORDER BY / "
            "LIMIT. Procedures (CALL) and subqueries are not allowed; use get_schema for "
            "metadata.", cleaned)
    if re.search(r"\bapoc\s*\.", cleaned, re.IGNORECASE):
        return ValidationResult(False, "APOC functions are not allowed.", None, cleaned)
    first = re.match(r"\s*([A-Za-z]+)", cleaned)
    if not first or first.group(1).upper() not in ALLOWED_START:
        return ValidationResult(
            False, f"Query must start with one of {sorted(ALLOWED_START)}.",
            "Start with MATCH.", cleaned)
    return ValidationResult(True, cleaned=cleaned)


def extract_labels_and_types(query: str) -> tuple[set[str], set[str]]:
    """Best-effort extraction of node labels and relationship types used in a query
    (used to flag hallucinated schema elements)."""
    q = strip_comments_and_strings(query)
    labels: set[str] = set()
    for grp in _NODE_LABEL_RE.findall(q):
        labels.update(x.strip(" `") for x in grp.split(":") if x.strip(" `"))
    for lbl in _WHERE_LABEL_RE.findall(re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", q)):
        labels.add(lbl)
    rels: set[str] = set()
    for grp in _REL_TYPE_RE.findall(q):
        for t in re.split(r"[|&]", grp):
            t = t.strip(" :`!")
            if re.fullmatch(r"[A-Za-z_]\w*", t):
                rels.add(t)
    return labels, rels


def schema_warnings(query: str, known_labels: set[str], known_rels: set[str]) -> list[str]:
    labels, rels = extract_labels_and_types(query)
    w = [f"Unknown label '{x}' (known: {', '.join(sorted(known_labels))})"
         for x in sorted(labels - known_labels)]
    w += [f"Unknown relationship type '{x}' (known: {', '.join(sorted(known_rels))})"
          for x in sorted(rels - known_rels)]
    return w
