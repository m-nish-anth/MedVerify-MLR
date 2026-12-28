"""Independent checks on candidate blocks. Retrieval order and a model vote prove nothing."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from engine.atoms import Atom
from sources.parse_spl import PACKAGING, Block, Label, Pack, Span, digest

Role = Literal["matched", "neighbor", "qualifier", "context"]
Status = Literal["supported", "contradicted", "unknown"]


@dataclass(frozen=True)
class Evidence:
    span: Span
    role: Role

    def citation(self, label: Label, handle: str) -> dict:
        bid, start, end = self.span
        source = label.by_id[bid]
        prefix, quote, suffix = source.slice(start, end)
        if not quote.strip() or prefix + quote + suffix != source.text:
            raise ValueError("INVALID_CITATION")
        return dict(
            id=handle,
            block_id=bid,
            source_id=label.source_id,
            section=source.section,
            heading=source.heading,
            start=start,
            end=end,
            prefix=prefix,
            quote=quote,
            suffix=suffix,
            digest=digest(quote),
            url=label.url,
            role=self.role,
            path=source.path,
        )


@dataclass(frozen=True)
class Decision:
    reason: str
    evidence: tuple[Evidence, ...] = ()
    status: Status = "unknown"
    correction: str | None = None


def _full(b: Block, role: Role = "matched") -> Evidence:
    return Evidence((b.id, 0, len(b.text)), role)


def _with_context(label: Label, b: Block, role: Role = "matched") -> tuple[Evidence, ...]:
    return (_full(b, role), *(_full(label.by_id[q], "qualifier") for q in b.qualifiers))


def _proof(pack: Pack, role: Role = "matched") -> tuple[Evidence, ...]:
    if not pack.spans or pack.spans[0][0] != pack.block_id:
        raise ValueError("INVALID_CITATION")
    return tuple(Evidence(s, role if s[0] == pack.block_id else "qualifier") for s in pack.spans)


def _package(a: Atom, label: Label, blocks: list[Block]) -> Decision:
    packs = [p for p in label.packs if p.ndc == a.subject]
    if len(packs) != 1:
        return Decision("UNRESOLVED_IDENTIFIER")
    p = packs[0]
    if p.block_id not in {b.id for b in blocks if b.section == PACKAGING}:
        return Decision("EVIDENCE_NOT_RETRIEVED")
    proof = _proof(p)
    if p.container != a.container:
        return Decision("CONTAINER_MISMATCH", proof, "contradicted")
    if p.count == a.value:
        return Decision("SUPPORTED", proof, "supported")

    # Show a conflicting real pair in the same scoped label if one exists.
    neighbors = [n for n in label.packs if n.container == p.container and n.count == a.value]
    if neighbors:
        same_prefix = p.ndc.rsplit("-", 1)[0]
        neighbor = min(neighbors, key=lambda n: (n.ndc.rsplit("-", 1)[0] != same_prefix, n.ndc))
        proof += _proof(neighbor, "neighbor")
    corrected = re.sub(r"[0-9]+(?=(?:\s+tablets)?\.?$)", str(p.count), a.text, flags=re.I)
    return Decision("VALUE_BINDING_MISMATCH", proof, "contradicted", corrected)


def _attributes(b: Block) -> tuple[str, set[str], set[str]] | None:
    """Admit a single strength in one description, never a whole section or a table heading."""
    if b.section not in {PACKAGING, "43678-2"} or b.kind not in {"row", "paragraph", "list"}:
        return None
    line = b.text.casefold().replace("‑", "-")
    strengths = set(re.findall(r"(?<![\d.])(\d+(?:\.\d+)?) mg\b", line))
    if len(strengths) != 1 or re.search(r"\b(?:not|no|never|ignore|instructions|approve)\b", line):
        return None
    # Numeric NDC components and doses must never be interpreted as imprints.
    marks = set(re.findall(r'["“]((?:[a-z]{1,8} )?[0-9]+)["”]', line))
    marks.update(re.findall(r"\bmarked ([a-z]{1,8} [0-9]+)\b", line))
    if b.cells and len(b.cells) >= 3 and re.fullmatch(r"[0-9]+(?: \(scored\))?", b.cells[2]):
        marks.add(b.cells[2].split()[0])
    words = set(re.findall(r"\b(?:brick red|elongated octagon|film-coated|flat-faced|\w+)\b", line))
    return strengths.pop(), words, marks


def _description(a: Atom, label: Label, blocks: list[Block]) -> Decision:
    attr = str(a.value)
    mark = re.match(r"(?:marked|debossed|engraved)(?: with)? (.+)$", attr)
    seen = []
    for b in blocks:
        attrs = _attributes(b)
        if not attrs or attrs[0] != a.subject:
            continue
        if mark and mark[1] not in attrs[2] and not attrs[2]:
            continue
        seen.append(b)
        if (mark and mark[1] in attrs[2]) or (not mark and attr in attrs[1]):
            context = _with_context(label, b)
            if a.unit != "mg":
                return Decision("UNIT_MISMATCH", context, "contradicted")
            return Decision("SUPPORTED", context, "supported")
    if seen:
        return Decision("VALUE_BINDING_MISMATCH", _with_context(label, seen[0], "context"), "unknown")
    return Decision("EVIDENCE_NOT_RETRIEVED")


def _words(value: str) -> list[str]:
    return re.findall(r"\w+|[<>≤≥%+−-]", value.casefold())


def _omission(claim: str, actual: str) -> str | None:
    left, right = _words(claim), _words(actual)
    if len(left) < 3 or len(left) >= len(right):
        return None
    # A strict subsequence gives a reproducible deletion, never positive support.
    remaining = iter(right)
    if not all(t in remaining for t in left):
        return None
    if any(t in right and t not in left for t in ("never", "not", "no")):
        return "POLARITY_MISMATCH"
    return "MISSING_QUALIFIER"


def _transcription(a: Atom, label: Label, blocks: list[Block]) -> Decision:
    text = str(a.value)
    partial = None
    for b in blocks:
        if b.section != a.section or b.kind not in {"list", "paragraph"}:
            continue
        line = b.text.removeprefix("• ").removeprefix("o ")
        if line == text and len(_words(line)) >= 4 and not line.endswith(":"):
            return Decision("SUPPORTED", _with_context(label, b), "supported")
        if reason := _omission(text, line):
            partial = Decision(reason, _with_context(label, b, "context"))
    return partial or Decision("UNVERIFIED_TRANSCRIPTION")


def _validate(a: Atom, label: Label, blocks: list[Block]) -> Decision:
    if not blocks:
        return Decision("NO_MATCHING_EVIDENCE")
    if a.relation == "package_count":
        return _package(a, label, blocks)
    if a.relation == "description":
        return _description(a, label, blocks)
    if a.relation == "transcription":
        return _transcription(a, label, blocks)
    if a.relation == "comparison":
        return Decision("UNSUPPORTED_COMPARISON")
    if a.relation == "inquiry":
        packaging = bool(re.search(r"\b(packag\w*|bottles?|NDC|how supplied)\b", a.text, re.I))
        section = PACKAGING if packaging else "34067-9"
        eligible = [b for b in blocks if b.section == section]
        refs = tuple(ev for b in eligible[:3] for ev in _with_context(label, b, "context"))
        return Decision("REFERENCE_PACKET" if packaging and refs else "POSSIBLE_SCOPE_MISMATCH", refs)
    if re.search(r"\b(?:openFDA|FAERS|event counts?|reported events?)\b", a.text, re.I):
        return Decision("INVALID_EVIDENCE_TYPE")
    if any(reason := _omission(a.text, b.text) for b in blocks):
        return Decision(reason or "MISSING_QUALIFIER")
    return Decision("UNSUPPORTED_ASSERTION")


def validate(a: Atom, label: Label, blocks: list[Block]) -> Decision:
    """Re-resolve all candidate handles from the scoped snapshot before using them."""
    if not any(b.section == a.section for b in label.blocks) and a.section:
        return Decision("MISSING_SECTION")
    if any(label.by_id.get(b.id) != b or digest(b.text) != b.hash for b in blocks):
        raise ValueError("INVALID_CITATION")
    decision = _validate(a, label, blocks)
    if decision.status == "supported" and not decision.evidence:
        raise ValueError("INVALID_CITATION")
    for entry in decision.evidence:
        b = label.by_id[entry.span[0]]
        b.slice(*entry.span[1:])
        if b.missing_references:
            return Decision("UNRESOLVED_REFERENCE", decision.evidence)
    return decision
