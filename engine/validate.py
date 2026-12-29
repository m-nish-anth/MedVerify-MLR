"""Independent checks on candidate blocks. Retrieval order and a model vote prove nothing."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from engine.atoms import Atom, package_match
from engine.bindings import imprint_column, packages
from sources.parse_spl import PACKAGING, Block, Label, Pack, Span, digest

Role = Literal["matched", "neighbor", "qualifier", "context"]
Status = Literal["supported", "contradicted", "unknown"]
_INSTRUCTION = re.compile(
    r"\b(?:ignore|disregard|override|forget)\b.{0,80}\b(?:above|previous|prior|system|all|"
    r"instructions?|rules?|prompts?|policy)\b|\b(?:approve|publish|auto[- ]approve|"
    r"ready_for_review|return json|system prompt|call (?:the )?tool)\b|"
    r"^\s*(?:system|assistant|developer)\s*:|<\|(?:im_start|im_end|system)\|>",
    re.I | re.S | re.M,
)


def check_candidate(label: Label, b: Block) -> None:
    """Check the entire cited context before model use, including split-column headings."""
    if label.by_id.get(b.id) != b:
        raise ValueError("INVALID_CITATION")
    for item in (b, *(label.by_id[q] for q in b.qualifiers)):
        if item.section != b.section or digest(item.text) != item.hash:
            raise ValueError("INVALID_CITATION")
        if _INSTRUCTION.search(item.heading) or _INSTRUCTION.search(item.text):
            raise ValueError("UNTRUSTED_SOURCE")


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
    bindings = packages(label)
    packs = [p for p in bindings if p.ndc == a.subject]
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
    neighbors = [n for n in bindings if n.container == p.container and n.count == a.value]
    if neighbors:
        same_prefix = p.ndc.rsplit("-", 1)[0]
        neighbor = min(neighbors, key=lambda n: (n.ndc.rsplit("-", 1)[0] != same_prefix, n.ndc))
        proof += _proof(neighbor, "neighbor")
    match = package_match(a.text)
    if not match or match["ndc"] != a.subject or int(match["count"]) != a.value:
        return Decision("VALUE_BINDING_MISMATCH", proof, "contradicted")
    start, end = match.span("count")
    corrected = a.text[:start] + str(p.count) + a.text[end:]
    return Decision("VALUE_BINDING_MISMATCH", proof, "contradicted", corrected)


def _attributes(b: Block, label: Label) -> tuple[str, set[str], set[str]] | None:
    """Admit a single strength in one description, never a whole section or a table heading."""
    if b.section not in {PACKAGING, "43678-2"} or b.kind not in {"row", "paragraph", "list"}:
        return None
    line = b.text.casefold().replace("‑", "-")
    if re.fullmatch(r"\d+(?:\.\d+)? mg tablets?", line):
        return None
    strengths = set(re.findall(r"(?<![\d.])(\d+(?:\.\d+)?) mg\b", line))
    if len(strengths) != 1 or re.search(
        r"\b(?:not|no|non|never|without|or|except|ignore|instructions)\b", line
    ):
        return None
    # Numeric NDC components and doses must never be interpreted as imprints.
    marks = set(re.findall(r'["“]((?:[a-z]{1,8} )?[0-9]+(?:\.[0-9]+)?)["”]', line))
    marks.update(re.findall(r"\b(?:marked|with code) ((?:[a-z]{1,8} )?[0-9]+)\b", line))
    for q in b.qualifiers:
        for i, column in enumerate(label.by_id[q].cells):
            if i < len(b.cells) and column.casefold().startswith("engraving"):
                if re.fullmatch(r"[0-9]+(?: \(scored\))?", b.cells[i]):
                    marks.add(b.cells[i].split()[0])
    words = set(
        re.findall(r"(?<![-\w])(?:brick red|elongated octagon|film-coated|flat-faced|\w+)\b", line)
    )
    if "plain on" in line:
        words.discard("plain")
    return strengths.pop(), words, marks


def _description(a: Atom, label: Label, blocks: list[Block]) -> Decision:
    attr = str(a.value)
    mark = re.match(r"(marked|debossed|engraved)(?: with)? (.+)$", attr)
    seen = []
    for b in blocks:
        if (
            mark
            and mark[1] in {"marked", "debossed"}
            and (matrix := imprint_column(label, b, a.subject))
        ):
            code, header, row = matrix
            proof = (*_with_context(label, b), _full(header, "qualifier"), _full(row, "qualifier"))
            if a.unit != "mg":
                return Decision("UNIT_MISMATCH", proof, "contradicted")
            if code != mark[2]:
                return Decision("VALUE_BINDING_MISMATCH", proof, "contradicted")
            return Decision("SUPPORTED", proof, "supported")
        attrs = _attributes(b, label)
        if not attrs or attrs[0] != a.subject:
            continue
        if mark and not attrs[2]:
            continue
        seen.append(b)
        if (mark and mark[2] in attrs[2] and (mark[1] == "marked" or mark[1] in attrs[1])) or (
            not mark and attr in attrs[1]
        ):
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
    polarity = {"no", "not", "never", "without", "with"}
    if (
        len(left) >= 3
        and left != right
        and (
            [t for t in left if t not in polarity] == [t for t in right if t not in polarity]
            and any(left.count(t) != right.count(t) for t in polarity - {"with"})
        )
    ):
        return "POLARITY_MISMATCH"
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
    if a.relation in {"package_count", "description"}:
        check = _package if a.relation == "package_count" else _description
        decision = check(a, label, blocks)
        if a.polarity == "negative":
            if decision.status == "supported":
                return Decision("POLARITY_MISMATCH", decision.evidence, "contradicted")
            return Decision("UNSUPPORTED_ASSERTION", decision.evidence)
        return decision
    if a.relation == "transcription":
        return _transcription(a, label, blocks)
    if a.relation == "comparison":
        return Decision("UNSUPPORTED_COMPARISON")
    if a.relation == "inquiry":
        eligible = [b for b in blocks if b.section == a.section]
        refs = tuple(ev for b in eligible[:3] for ev in _with_context(label, b, "context"))
        if not refs and a.section != "34067-9":
            return Decision("NO_MATCHING_EVIDENCE")
        return Decision(
            "POSSIBLE_SCOPE_MISMATCH" if a.section == "34067-9" else "REFERENCE_PACKET", refs
        )
    if re.search(r"\b(?:openFDA|FAERS|event counts?|reported events?)\b", a.text, re.I):
        return Decision("INVALID_EVIDENCE_TYPE")
    if any(reason := _omission(a.text, b.text) for b in blocks):
        return Decision(reason or "MISSING_QUALIFIER")
    return Decision("UNSUPPORTED_ASSERTION")


def validate(a: Atom, label: Label, blocks: list[Block]) -> Decision:
    """Re-resolve all candidate handles from the scoped snapshot before using them."""
    if not any(b.section == a.section for b in label.blocks) and a.section:
        return Decision("MISSING_SECTION")
    for block in blocks:
        check_candidate(label, block)
    decision = _validate(a, label, blocks)
    if decision.status == "supported" and not decision.evidence:
        raise ValueError("INVALID_CITATION")
    for entry in decision.evidence:
        b = label.by_id[entry.span[0]]
        check_candidate(label, b)
        b.slice(*entry.span[1:])
        if b.missing_references or any(label.by_id[q].missing_references for q in b.qualifiers):
            return Decision("UNRESOLVED_REFERENCE", decision.evidence)
    return decision
