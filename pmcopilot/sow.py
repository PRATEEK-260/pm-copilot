"""Split a SOW into numbered clauses. Plain code: the SOW format has one right answer."""

import re
from dataclasses import dataclass

CLAUSE_RE = re.compile(r"^(\d+\.\d+)\s+(.+)$")
HEADING_RE = re.compile(r"^#{2,}\s+\d+\.\s+(.+)$")
META_RE = re.compile(r"^([A-Za-z -]+):\s+(.+)$")


@dataclass
class Clause:
    clause_no: str
    text: str
    type: str  # in_scope | exclusion | assumption | other
    section: str


def _section_type(title: str) -> str:
    t = title.lower()
    if "exclusion" in t or "out of scope" in t:
        return "exclusion"
    if "in scope" in t:
        return "in_scope"
    if "responsibilit" in t or "assumption" in t:
        return "assumption"
    return "other"


def parse_sow(text: str) -> tuple[dict[str, str], list[Clause]]:
    """Return (header metadata, clauses)."""
    meta: dict[str, str] = {}
    clauses: list[Clause] = []
    section, stype = "", "other"
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if m := HEADING_RE.match(line):
            section, stype = m.group(1), _section_type(m.group(1))
        elif m := CLAUSE_RE.match(line):
            clauses.append(Clause(m.group(1), m.group(2), stype, section))
        elif not section and (m := META_RE.match(line)):
            meta[m.group(1).strip().lower()] = m.group(2).strip()
    return meta, clauses


def normalise(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower().strip(".\"'")


def quote_in_clause(quote: str, clause_text: str) -> bool:
    """No citation, no verdict: the quoted text must really appear in the cited clause."""
    q = normalise(quote)
    return len(q.split()) >= 3 and q in normalise(clause_text)
