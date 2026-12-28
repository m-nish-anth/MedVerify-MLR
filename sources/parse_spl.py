"""A read-only SPL parser. Every proof is a slice of a particular canonical block."""

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
from types import MappingProxyType
from xml.etree.ElementTree import Element, ParseError

from defusedxml import ElementTree as safe_xml

NS = "{urn:hl7-org:v3}"
CANONICAL_VERSION = "spl-nfc-1"
MAX_XML_BYTES = 2_000_000
PACKAGING = "34069-5"
INDICATIONS = "34067-9"
REQUIRED_SECTIONS = (INDICATIONS, "34070-3", "43685-7", "34084-4", PACKAGING)
NDC = r"\d{4,5}-\d{3,4}-\d{2}"
QUANTITY = r"(bottles?|unit[- ]dose packages?) of (\d+)"
LINE = re.compile(rf"NDC ({NDC}) {QUANTITY}", re.I)
Span = tuple[str, int, int]


def digest(value: str | bytes) -> str:
    return hashlib.sha256(value if isinstance(value, bytes) else value.encode()).hexdigest()


def canonical(value: str) -> str:
    """Normalize horizontal whitespace, preserving explicit line boundaries and all units."""
    normalized = unicodedata.normalize("NFC", value).replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(" ".join(line.split()) for line in normalized.split("\n")).strip()


@dataclass(frozen=True)
class Block:
    id: str
    text: str
    section: str
    heading: str
    path: str
    hash: str
    kind: str
    qualifiers: tuple[str, ...] = ()
    original: str = ""
    cells: tuple[str, ...] = ()
    missing_references: tuple[str, ...] = ()
    subsection: str = ""

    def slice(self, start: int, end: int) -> tuple[str, str, str]:
        if not 0 <= start < end <= len(self.text) or digest(self.text) != self.hash:
            raise ValueError("INVALID_CITATION")
        return self.text[:start], self.text[start:end], self.text[end:]


@dataclass(frozen=True)
class Pack:
    ndc: str
    container: str
    count: int
    block_id: str
    spans: tuple[Span, ...]


@dataclass(frozen=True)
class Label:
    product: str
    version: int
    setid: str
    spl_id: str
    raw_hash: str
    effective_date: str
    published_date: str
    retrieved_at: str
    labeler: str
    title: str
    dosage_form: str
    xml_url: str
    discovery_url: str
    history_url: str
    blocks: tuple[Block, ...]
    packs: tuple[Pack, ...]
    quarantined: tuple[str, ...] = ()

    @property
    def source_id(self) -> str:
        return f"{self.setid}:v{self.version}"

    @property
    def url(self) -> str:
        return f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={self.setid}"

    @cached_property
    def by_id(self) -> MappingProxyType[str, Block]:
        return MappingProxyType({block.id: block for block in self.blocks})

    @cached_property
    def manifest_hash(self) -> str:
        body = [
            CANONICAL_VERSION,
            self.source_id,
            self.raw_hash,
            [(b.id, b.qualifiers, b.missing_references) for b in self.blocks],
            [(p.ndc, p.container, p.count, p.spans) for p in self.packs],
        ]
        return digest(json.dumps(body, separators=(",", ":")))


def _read_root(raw: bytes) -> Element:
    if len(raw) > MAX_XML_BYTES:
        raise ValueError("XML_TOO_LARGE")
    try:
        root = safe_xml.fromstring(raw, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except ParseError as exc:
        raise ValueError("INVALID_XML") from exc
    if root.tag != NS + "document":
        raise ValueError("NOT_SPL")
    stack = [(root, 0)]
    while stack:
        el, level = stack.pop()
        if level > 64 or not el.tag.startswith(NS):
            raise ValueError("UNSUPPORTED_SPL_STRUCTURE")
        el.tag = el.tag[len(NS) :]
        stack.extend((child, level + 1) for child in el)
    return root


def _check_identity(root: Element, record: dict) -> None:
    def field(key: str, attr: str) -> str:
        fields = root.findall(key)
        if len(fields) != 1 or not fields[0].get(attr):
            raise ValueError("AMBIGUOUS_SPL_IDENTITY")
        return fields[0].attrib[attr]

    criteria = {
        "setid": field("setId", "root"),
        "spl_id": field("id", "root"),
        "version": int(field("versionNumber", "value")),
        "effective_date": datetime.strptime(field("effectiveTime", "value"), "%Y%m%d")
        .date()
        .isoformat(),
        "labeler": root.findtext("./author/assignedEntity/representedOrganization/name"),
    }
    products = root.findall(
        "./component/structuredBody/component/section/subject/manufacturedProduct/manufacturedProduct"
    )
    if not products or any(
        (p.findtext("name") or "").upper() != record["product"]
        or (form := p.find("formCode")) is None
        or form.get("displayName") != record["dosage_form"]
        for p in products
    ):
        raise ValueError("SPL_PRODUCT_MISMATCH")
    if any(record[key] != value for key, value in criteria.items()):
        raise ValueError("SPL_IDENTITY_MISMATCH")


def _plain(el: Element, *, item_only: bool = False) -> str:
    # XML indentation is whitespace, not a semantic break. <br/> is a real separator.
    parts = [re.sub(r"[\r\n]+", " ", el.text or "")]
    for child in el:
        if item_only and (
            child.tag == "list"
            or (child.tag == "caption" and (child.text or "").strip() in {"o", "•", "-", "▪"})
        ):
            pass
        elif child.tag == "br":
            parts.append("\n")
        elif child.tag in {"item", "paragraph", "caption", "footnote", "list"}:
            parts.extend([" ", _plain(child), " "])
        else:
            parts.append(_plain(child))
        parts.append(re.sub(r"[\r\n]+", " ", child.tail or ""))
    return "".join(parts)


def _grid(rows: list[Element]) -> list[tuple[str, ...]]:
    """Expand headers and rowspans into a bounded rectangular grid, rejecting ambiguity."""
    if len(rows) > 512:
        raise ValueError("oversize grid")
    slots: dict[tuple[int, int], str] = {}
    width = 0
    for row_no, row in enumerate(rows):
        col = 0
        for cell in row:
            if cell.tag not in ("th", "td"):
                raise ValueError("unexpected cell")
            while (row_no, col) in slots:
                col += 1
            rs, cs = (int(cell.get(attr, "1")) for attr in ("rowspan", "colspan"))
            if not 1 <= rs <= len(rows) - row_no or not 1 <= cs <= 64 - col:
                raise ValueError("invalid span")
            value = canonical(_plain(cell))
            for i in range(row_no, row_no + rs):
                for j in range(col, col + cs):
                    if (i, j) in slots:
                        raise ValueError("overlapping cells")
                    slots[i, j] = value
            col += cs
            width = max(width, col)
    if not width or len(slots) != width * len(rows):
        raise ValueError("nonrectangular grid")
    return [tuple(slots[i, j] for j in range(width)) for i in range(len(rows))]


def _container(value: str) -> str:
    return "bottle" if value.lower().startswith("bottle") else "unit-dose package"


def _span(block: Block, cell: int | None = None) -> Span:
    if cell is None:
        return block.id, 0, len(block.text)
    start = sum(len(s) + 3 for s in block.cells[:cell])
    if block.text[start : start + len(block.cells[cell])] != block.cells[cell]:
        raise ValueError("CELL_OFFSET_MISMATCH")
    return block.id, start, start + len(block.cells[cell])


def _table_packs(row: Block, headers: list[Block]) -> list[Pack]:
    """Only the three observed schemas are admissible. A number alone proves nothing."""
    cells = row.cells
    found: list[Pack] = []
    spans: tuple[Span, ...]
    if len(headers) == 2:
        # A split NDC has no contiguous full-code quote. Join by column, citing all three cells.
        first, second = headers
        for j, code in enumerate(cells):
            prefix = re.fullmatch(r"NDC (\d{4,5})-xxx-xx", first.cells[j], re.I)
            amount = re.fullmatch(r"Bottle/(\d+)", second.cells[j], re.I)
            if prefix and amount and re.fullmatch(r"\d{3,4}-\d{2}", code):
                spans = (_span(row, j), _span(first, j), _span(second, j))
                found.append(Pack(f"{prefix[1]}-{code}", "bottle", int(amount[1]), row.id, spans))
    elif len(headers) == 1:
        header = headers[0]
        if header.cells.count("NDC") == 1 and header.cells.count("How Supplied") == 1:
            n, q = header.cells.index("NDC"), header.cells.index("How Supplied")
            quantity = re.fullmatch(rf"(?:unit of use )?{QUANTITY}", cells[q], re.I)
            if quantity and re.fullmatch(NDC, cells[n]):
                spans = (_span(row, n), _span(row, q), _span(header, n), _span(header, q))
                found.append(Pack(cells[n], _container(quantity[1]), int(quantity[2]), row.id, spans))
    elif len(cells) == 2:
        ndc = re.fullmatch(rf"NDC ({NDC})", cells[0])
        amount = re.fullmatch(QUANTITY, cells[1], re.I)
        if ndc and amount:
            found.append(Pack(ndc[1], _container(amount[1]), int(amount[2]), row.id, (_span(row),)))
    return found


class _Reader:
    def __init__(self, root: Element, raw_hash: str):
        self.raw_hash = raw_hash
        self.ids = {x.attrib["ID"] for x in root.iter() if "ID" in x.attrib}
        self.blocks: list[Block] = []
        self.packs: list[Pack] = []
        self.quarantined: list[str] = []

    def section(self, section: Element, path: str, parent: str = "", prefix: str = "") -> None:
        code_el = section.find("code")
        code = code_el.get("code", "") if code_el is not None else ""
        main = parent or code
        title = section.find("title")
        heading = prefix + (canonical(_plain(title)) if title is not None else code)
        context: tuple[str, ...] = ()

        def add(
            el: Element,
            loc: str,
            kind: str,
            *,
            text: str | None = None,
            qualifiers: tuple[str, ...] = (),
            cells: tuple[str, ...] = (),
        ) -> Block:
            original = _plain(el)
            text = canonical(original) if text is None else text
            refs = [x.get("href", "").removeprefix("#") for x in el.iter("linkHtml")]
            refs += [x.get("IDREF", "") for x in el.iter("footnoteRef")]
            missing = tuple(r for r in refs if r not in self.ids)
            bid = digest(f"{CANONICAL_VERSION}/{self.raw_hash}/{loc}/{text}")
            b = Block(
                bid,
                text,
                main,
                heading,
                loc,
                digest(text),
                kind,
                qualifiers,
                original,
                cells,
                missing,
                code,
            )
            if text:
                self.blocks.append(b)
            return b

        def table(el: Element, loc: str) -> None:
            caption = el.find("caption")
            links = list(context if main == PACKAGING else ())
            if caption is not None:
                cap = add(caption, f"{loc}/caption", "header")
                if cap.text:
                    links.append(cap.id)
            for i, note in enumerate(el.findall("./tfoot/tr"), 1):
                foot = add(note, f"{loc}/tfoot/tr[{i}]", "footnote")
                if foot.text:
                    links.append(foot.id)
            headers: list[Block] = []
            header_rows = el.findall("./thead/tr")
            body_rows = el.findall("./tbody/tr")
            if not header_rows and body_rows:
                first = [canonical(_plain(c)) for c in body_rows[0]]
                if ("NDC" in first and "How Supplied" in first) or any(
                    c.tag == "th" for c in body_rows[0]
                ):
                    header_rows = [body_rows.pop(0)]
            try:
                h_cells = _grid(header_rows) if header_rows else []
                b_cells = _grid(body_rows)
                if h_cells and len(h_cells[0]) != len(b_cells[0]):
                    raise ValueError("wrong header width")
            except ValueError:
                self.quarantined.append(loc)
                return
            embedded_header = bool(header_rows) and el.find("thead") is None
            for i, (row, cells) in enumerate(zip(header_rows, h_cells, strict=True), 1):
                region = "tbody" if embedded_header else "thead"
                header = add(
                    row, f"{loc}/{region}/tr[{i}]", "header", text=" | ".join(cells), cells=cells
                )
                headers.append(header)
                links.append(header.id)
            for i, (row, cells) in enumerate(zip(body_rows, b_cells, strict=True), 1 + embedded_header):
                block = add(
                    row,
                    f"{loc}/tbody/tr[{i}]",
                    "row",
                    text=" | ".join(cells),
                    qualifiers=tuple(links),
                    cells=cells,
                )
                if main == PACKAGING:
                    self.packs.extend(_table_packs(block, headers))

        def items(el: Element, loc: str, parents: tuple[str, ...]) -> None:
            for j, item in enumerate(el.findall("item"), 1):
                item_path = f"{loc}/item[{j}]"
                value = canonical(_plain(item, item_only=True))
                links = parents
                if value:
                    part = add(item, item_path, "list", text=value, qualifiers=parents)
                    links = (*parents, part.id)
                for k, child in enumerate(item.findall("list"), 1):
                    items(child, f"{item_path}/list[{k}]", links)

        for i, el in enumerate(section.findall("./text/*"), 1):
            loc = f"{path}/text/*[{i}]"
            if el.tag == "table":
                table(el, loc)
            elif el.tag == "list":
                items(el, loc, context)
            elif el.tag == "paragraph":
                value = canonical(_plain(el))
                if main == PACKAGING and value.startswith("NDC "):
                    for j, line in enumerate(value.splitlines(), 1):
                        row = add(el, f"{loc}/line[{j}]", "row", text=line, qualifiers=context)
                        match = LINE.fullmatch(line)
                        if match:
                            self.packs.append(
                                Pack(
                                    match[1], _container(match[2]), int(match[3]), row.id, (_span(row),)
                                )
                            )
                elif value:
                    paragraph = add(el, loc, "paragraph")
                    context = (paragraph.id,)
        for i, child in enumerate(section.findall("./component/section"), 1):
            self.section(child, f"{path}/component[{i}]/section", main, heading + " / ")


def parse_spl(raw: bytes, record: dict) -> Label:
    """Parse exactly the identity and bytes authorized by the versioned manifest."""
    root = _read_root(raw)
    _check_identity(root, record)
    if digest(raw) != record["raw_hash"]:
        raise ValueError("SOURCE_HASH_MISMATCH")
    reader = _Reader(root, record["raw_hash"])
    for i, section in enumerate(root.findall("./component/structuredBody/component/section"), 1):
        reader.section(section, f"/document/component/structuredBody/component[{i}]/section")
    return Label(
        **record,
        blocks=tuple(reader.blocks),
        packs=tuple(reader.packs),
        quarantined=tuple(reader.quarantined),
    )
