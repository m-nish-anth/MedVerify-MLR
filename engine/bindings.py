"""Additional proof layouts over immutable SPL rows, versioned with the verifier.

Never change the canonical table, guess a missing digit or match an amount
across unrelated rows. A successful match carries offsets into the source.
"""

import re
from collections import defaultdict
from collections.abc import Iterator

from sources.parse_spl import NDC, PACKAGING, Block, Label, Pack, Span

_CODE = re.compile(rf"(?:NDC[ -])?({NDC})", re.I | re.ASCII)
_AMOUNT = re.compile(r"(?:unit[- ]of[- ]use )?bottles? of ([1-9][0-9]{0,5})(?: tablets)?", re.I)
_DOSE = re.compile(r"([0-9]+(?:\.[0-9]+)?) mg", re.I)


def _cell(row: Block, column: int, line: int | None = None) -> Span:
    start = sum(len(cell) + 3 for cell in row.cells[:column])
    text = row.cells[column]
    if line is not None:
        lines = text.split("\n")
        start += sum(len(part) + 1 for part in lines[:line])
        text = lines[line]
    if not text or row.text[start : start + len(text)] != text:
        raise ValueError("INVALID_CITATION")
    return row.id, start, start + len(text)


def _tables(label: Label):
    groups: dict[str, list[Block]] = defaultdict(list)
    for row in label.blocks:
        if row.section == PACKAGING and row.cells and row.kind in {"header", "row"}:
            groups[row.path.rsplit("/", 2)[0]].append(row)
    for rows in groups.values():
        if len({len(r.cells) for r in rows}) == 1:
            yield rows


def _aligned(row, header, n, q) -> Iterator[Pack]:
    codes = row.cells[n].split("\n")
    sizes = row.cells[q].split("\n")
    if len(codes) != len(sizes) or not all(codes + sizes):
        return
    parsed = [_CODE.fullmatch(code) for code in codes]
    if not all(parsed):
        return
    for i, (code, size) in enumerate(zip(parsed, sizes, strict=True)):
        amount = _AMOUNT.fullmatch(size)
        if code and amount:
            spans = (_cell(row, n, i), _cell(row, q, i), _cell(header, n), _cell(header, q))
            yield Pack(code[1], "bottle", int(amount[1]), row.id, spans)


def _dose_columns(header: Block) -> dict[str, int]:
    # An unlabeled first column contains the row descriptions.
    if header.cells[0] or len(header.cells) < 3:
        return {}
    columns = {}
    for j, name in enumerate(header.cells[1:], 1):
        dose = _DOSE.fullmatch(name)
        if not dose or dose[1] in columns:
            return {}
        columns[dose[1]] = j
    return columns


def packages(label: Label) -> tuple[Pack, ...]:
    result = list(label.packs)
    already_bound = {p.block_id for p in result}
    for table in _tables(label):
        header = table[0]
        names = [s.casefold() for s in header.cells]
        columns = _dose_columns(header)
        for row in table[1:]:
            if row.id in already_bound or row.kind != "row":
                continue
            if (
                names.count("ndc") == 1
                and sum(names.count(s) for s in ("how supplied", "package size")) == 1
            ):
                q = (
                    names.index("package size")
                    if "package size" in names
                    else names.index("how supplied")
                )
                result.extend(_aligned(row, header, names.index("ndc"), q))
            elif columns and (amount := _AMOUNT.fullmatch(row.cells[0])):
                for j in columns.values():
                    if code := _CODE.fullmatch(row.cells[j]):
                        spans = (_cell(row, j), _cell(row, 0), _cell(header, j))
                        result.append(Pack(code[1], "bottle", int(amount[1]), row.id, spans))
    return tuple(result)


def imprint_column(label: Label, paragraph: Block, strength: str) -> tuple[str, Block, Block] | None:
    """Resolve a shared dosage-form description only with separate column proof."""
    if paragraph.section != "43678-2" or paragraph.kind != "paragraph":
        return None
    text = paragraph.text.casefold()
    if "debossed" not in text or re.search(r"\b(?:not|no|never|without|except|discontinued)\b", text):
        return None
    doses = set(_DOSE.findall(text))
    if len(doses) < 2 or strength not in doses:
        return None
    matches = []
    for table in _tables(label):
        header = table[0]
        columns = _dose_columns(header)
        if set(columns) != doses:
            continue
        for row in table[1:]:
            if row.cells[0].casefold() not in {"obverse", "reverse", "imprint"}:
                continue
            marks = [row.cells[j].strip('“”"').casefold() for j in columns.values()]
            if len(set(marks)) != len(columns) or not all(
                re.fullmatch(r"(?:[a-z]{1,8} )?\d+", code)
                and re.search(r'["“]' + re.escape(code) + r'["”]', text)
                for code in marks
            ):
                continue
            matches.append((marks[columns[strength] - 1], header, row))
    return matches[0] if len(matches) == 1 else None
