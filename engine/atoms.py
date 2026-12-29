"""Conservative, closed grammars. Unrecognized fragments remain explicit, blocking atoms."""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_ATOMS = 10
MAX_TEXT = 4000
MAX_SLICE = 500

_HIDDEN = re.compile(r"[\u200b-\u200f\u2060\ufeff\U000e0000-\U000e007f]")
_PERSONAL = re.compile(
    r"@\w|(?:\b(?:ssn|mrn|dob|medical record|patient (?:id|name|number|#)|"
    r"date of birth|home address|phone|telephone|real patient|my name is)\b)"
    r"|\b\d{3}-\d{2}-\d{4}\b|(?<!\d)(?:\+?\d[ ().-]*){10,15}(?!\d)"
    r"|\bpatient\s+(?:called|named|is named)\s+\w+",
    re.I,
)
_SENSITIVE = re.compile(
    r"\b(?:adverse (?:event|reaction|effect)s?|safety (?:issue|concern|report)s?|"
    r"(?:quality|product|packaging) (?:issue|concern|complaint|defect)s?|"
    r"(?:broken|damaged|leaking|opened|cracked|tampered|contaminated|faulty|missing) (?:bottles?|pills?|"
    r"packs?|tablets?|seals?|caps?|packages?)|(?:seal|cap|tablet|bottle) (?:is |was )?(?:broken|damaged|"
    r"cracked|leaking|open)|(?:reported|experienced|developed|suffered|had|noticed|felt|became) "
    r"(?:a |an |severe |new )?(?:rash|hives|dizz\w+|swelling|headache|reaction|side effect|"
    r"bleeding|pain|nausea|unwell|ill)|(?:patient|user|i) (?:was |is )?(?:died|hospitalized|"
    r"fainted|collapsed|experienced|developed|reported|suffered)|side effects?|overdos\w+|"
    r"counterfeit|contamination|medication error|patient harm|suspected reaction|complaints?)\b"
    r"|\b(?:rash|hives|dizz\w+|ill|sick|bleeding|nausea|swelling|pain|died)\b.{0,50}\b"
    r"(?:after|following|when taking|since taking|while on)\b",
    re.I,
)
NDC = r"[0-9]{4,5}-[0-9]{3,4}-[0-9]{1,2}"
_PACK = re.compile(
    rf"(?:NDC\s*)?(?P<ndc>{NDC})(?:\s*[:,]\s*|\s+)(?:(?:is\s+(?:not\s+)?)?(?:supplied|provided|available|packaged)\s+"
    r"(?:as|in)\s+|comes in\s+|has\s+)?(?:an?\s+)?"
    r"(?P<container>bottles?|unit[ -]dose packages?)\s+"
    r"(?:of|with|containing|contains?)\s+(?P<count>[1-9][0-9]{0,5})(?:\s+tablets)?\.?",
    re.I | re.ASCII,
)
_COUNT_FIRST = re.compile(
    rf"NDC\s+(?P<ndc>{NDC})\s*[:,]\s*(?P<count>[1-9][0-9]{{0,5}})\s+tablets\s+per\s+"
    r"(?P<container>bottle|unit[ -]dose package)\.?",
    re.I | re.ASCII,
)
_CONTAINER_FIRST = re.compile(
    rf"Each\s+(?P<container>bottle|unit[ -]dose package)\s+of\s+NDC\s+(?P<ndc>{NDC})"
    r"\s+contains\s+(?P<count>[1-9][0-9]{0,5})\s+tablets\.?",
    re.I | re.ASCII,
)
_DESCRIPTION = re.compile(
    r"(?:the\s+)?(?P<value>[1-9][0-9]{0,3}(?:\.[0-9]{1,3})?)\s*(?P<unit>mg|mcg|µg|g|kg|ml)"
    r"\s+(?:tablet is|tablets are)\s+(?:not\s+)?(?:(?:an?|of)\s+)?"
    r"(?P<attribute>white|pink|peach|tan|brick red|diamond|elongated octagon|round|oval|"
    r"teardrop|elliptical|oblong|biconvex|film-coated|scored|plain|flat-faced|"
    r"(?:marked|debossed|engraved)(?: with)? (?:[A-Z]{1,8} )?[0-9]{1,6}(?:\.[0-9]{1,3})?)"
    r"(?P<shape>-shaped)?\.?",
    re.I,
)
_SECTION = re.compile(
    r'(?P<section>Indications|Contraindications|Warnings) text:\s*(?:“(?P<curly>[^”]+)”|"(?P<straight>[^"]+)")\.?',
    re.I,
)
SECTION_CODES = {"indications": "34067-9", "contraindications": "34070-3", "warnings": "43685-7"}
_COMPARATIVE = re.compile(
    r"\b(?:more|most|less|fewer|better|best|worst|safer|safest|faster|superior|inferior|"
    r"outperforms?|greater|stronger|highest|lowest|versus|compared|than|only|first[- ]in[- ]class)\b",
    re.I,
)
_BOUNDARY = re.compile(
    r'(?:(?<=[.!?])|(?<=[.!?]["”]))\s+(?=\S)|(?:\s*;\s*|[\r\n]+)|'
    r"(?:,\s*|\s+)(?:and|but|yet|while|plus)\s+(?=(?:NDC\b|the \d|\d{4,5}-|"
    r"(?:Indications|Contraindications|Warnings) text:|"
    r"\d+(?:\.\d+)?\s*(?:mg|mcg|µg|g|kg|ml)\s+tablets?\b|"
    r"(?:it |this |is |works |has |offers |delivers |provides )?\b(?:\w+\s+){0,3}"
    r"(?:safer|faster|superior|better|more|less|best|compared|most|outperforms)\b))",
    re.I,
)


def packaging_question(text: str) -> bool:
    return bool(re.search(r"\b(packag\w*|bottles?|NDC|how supplied|storage|handling)\b", text, re.I))


# Section hints retrieve source context for staff. No inquiry can result in a ready claim.
INQUIRY_SECTIONS = (
    (r"boxed warning", "34066-1"),
    (r"contraindicat\w*", "34070-3"),
    (r"(?:drug )?interactions?", "34073-7"),
    (r"warnings?|precautions?", "43685-7"),
    (r"dosage forms?|tablet strengths?", "43678-2"),
    (r"dosage|administration|dosing", "34068-7"),
    (r"clinical studies|clinical trials?", "34092-7"),
    (r"specific populations?", "43684-0"),
    (r"patient counseling", "34076-0"),
)


def inquiry_section(text: str) -> str:
    if packaging_question(text):
        return "34069-5"
    for pattern, code in INQUIRY_SECTIONS:
        if re.search(rf"\b(?:{pattern})\b", text, re.I):
            return code
    return "34067-9"


def screen(text: str) -> str:
    """Triage hints for a synthetic-only sandbox. Never a de-identification guarantee."""
    # Hidden characters can interrupt a word or replace a space. Preserve the exact
    # draft for assertion parsing, including unsupported fragments and their offsets.
    folded = unicodedata.normalize("NFKC", text)
    probes = [_HIDDEN.sub("", folded), _HIDDEN.sub(" ", folded)] if _HIDDEN.search(folded) else [folded]
    status = "OK"
    for candidate in probes:
        probe = " ".join(candidate.split())
        # Strip only explicitly signposted NDCs. Phone-like numbers are refused.
        probe = re.sub(rf"\bNDC\s*{NDC}\b", "package code", probe, flags=re.I)
        if _PERSONAL.search(probe):
            return "REJECT"
        if _SENSITIVE.search(probe):
            status = "RESTRICTED"
    return status


class Atom(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    id: str = Field(pattern=r"^a(?:[1-9]|10)$")
    block: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=MAX_SLICE)
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    subject: str = Field(max_length=120)
    relation: Literal[
        "package_count", "description", "transcription", "comparison", "unparsed", "inquiry"
    ]
    container: Literal["bottle", "unit-dose package"] | None = None
    value: int | str | None = None
    unit: str | None = None
    section: str | None = None
    polarity: Literal["positive", "negative"] = "positive"
    conditions: tuple[str, ...] = ()
    dates: tuple[str, ...] = ()
    comparators: tuple[str, ...] = ()


def package_match(text: str) -> re.Match[str] | None:
    """Use the same full claim and count span for interpretation and suggested edits."""
    return _PACK.fullmatch(text) or _COUNT_FIRST.fullmatch(text) or _CONTAINER_FIRST.fullmatch(text)


def _parse(text: str, product: str, inquiry: bool) -> dict:
    if inquiry:
        section = inquiry_section(text)
        return {"subject": product, "relation": "inquiry", "section": section}
    if m := package_match(text):
        return {
            "subject": m["ndc"],
            "relation": "package_count",
            "section": "34069-5",
            "container": "bottle"
            if m["container"].lower().startswith("bottle")
            else "unit-dose package",
            "value": int(m["count"]),
            "unit": "tablets",
        }
    if m := _DESCRIPTION.fullmatch(text):
        attr = m["attribute"].casefold()
        if not m["shape"] or attr in {
            "diamond",
            "elongated octagon",
            "round",
            "oval",
            "teardrop",
            "oblong",
        }:
            return {
                "subject": m["value"],
                "relation": "description",
                "section": "34069-5",
                "unit": m["unit"],
                "value": attr,
            }
    if m := _SECTION.fullmatch(text):
        return {
            "subject": product,
            "relation": "transcription",
            "section": SECTION_CODES[m["section"].lower()],
            "value": m["curly"] or m["straight"],
        }
    return {"subject": product, "relation": "comparison" if _COMPARATIVE.search(text) else "unparsed"}


def extract(text: str, product: str, block: str, *, inquiry: bool = False) -> list[Atom]:
    """Split the exact draft and keep every residual clause, including unrecognized clauses."""
    if not text.strip() or len(text) > MAX_TEXT:
        raise ValueError("INPUT_BOUNDS")
    quotes = [m.span() for m in _SECTION.finditer(text)]
    boundaries = (
        []
        if inquiry
        else [m for m in _BOUNDARY.finditer(text) if not any(lo <= m.start() < hi for lo, hi in quotes)]
    )
    pairs = zip(
        [0] + [m.end() for m in boundaries], [m.start() for m in boundaries] + [len(text)], strict=True
    )
    atoms: list[Atom] = []
    for lo, hi in pairs:
        raw = text[lo:hi]
        claim = raw.strip()
        if not claim:
            raise ValueError("MISSING_ATOM")
        if len(atoms) >= MAX_ATOMS or len(claim) > MAX_SLICE:
            raise ValueError("ATOM_BOUNDS")
        start = lo + len(raw) - len(raw.lstrip())
        slots = _parse(claim, product, inquiry)
        dates = tuple(re.findall(r"\b\d{4}(?:-\d\d-\d\d)?\b", re.sub(NDC, "", claim)))
        conditions = tuple(
            m[0]
            for m in re.finditer(
                r"\b(?:with|without|if|unless|when|except|only|aged|in patients)\b[^.,;]*", claim, re.I
            )
        )
        atoms.append(
            Atom(
                id=f"a{len(atoms) + 1}",
                block=block,
                text=claim,
                start=start,
                end=start + len(claim),
                polarity="negative"
                if re.search(r"\b(?:not|never|no|without)\b", claim, re.I)
                else "positive",
                dates=dates,
                conditions=conditions,
                comparators=tuple(_COMPARATIVE.findall(claim)),
                **slots,
            )
        )
    return atoms
