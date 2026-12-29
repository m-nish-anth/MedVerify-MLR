"""New layouts must generalize without widening the supported evidence boundary."""

from dataclasses import replace

import pytest

from engine import pipeline
from engine.atoms import extract, inquiry_section
from engine.bindings import packages
from engine.validate import validate
from evals.transfer_eval import load_labels
from sources.manifest import PRODUCTS, load
from sources.parse_spl import PACKAGING, Block, digest


@pytest.fixture(scope="module")
def labels():
    return load_labels()


def row(*cells, n=1, kind="row"):
    text = " | ".join(cells)
    return Block(
        f"row{n}", text, PACKAGING, "Table", f"test/tbody/tr[{n}]", digest(text), kind, cells=cells
    )


def test_archived_proofs_unchanged():
    for p in PRODUCTS:
        label = load(p)
        assert packages(label) == label.packs


def test_line_pairs_and_provenance(labels):
    label = labels["JANUVIA"]
    found = packages(label)
    for item in found:
        lines = [label.by_id[bid].slice(a, b)[1] for bid, a, b in item.spans]
        assert item.ndc in lines[0] and str(item.count) in lines[1]
        assert lines[2:] == ["NDC", "How Supplied"]
    assert {x.count for x in found} == {30, 90}
    assert not any(x.ndc.startswith("0006-0277") for x in found)  # unmatched line breaks


@pytest.mark.parametrize(
    "codes,sizes",
    [
        ("11111-222-33", "Bottle of 5\nBottle of 6"),
        ("11111-222-33\n\n11111-333-44", "Bottle of 5\nBottle of 6"),
        ("11111-222-33 extra", "Bottle of 5"),
        ("11111-222-33", "Bottle of 5 or 15"),
        ("11111-222-33", "Bottle of 0"),
    ],
)
def test_no_guessing_across_malformed_columns(labels, codes, sizes):
    label = replace(labels["ZETIA"], blocks=(row("NDC", "Package Size"), row(codes, sizes, n=2)))
    assert packages(label) == ()


def test_ambiguous_binding_fails_closed(labels):
    a = extract("NDC 11111-222-33 is supplied in a bottle of 5.", "DEMO", "p07")[0]
    blocks = [
        row("NDC", "Package Size"),
        row("11111-222-33", "Bottle of 5", n=2),
        row("11111-222-33", "Bottle of 6", n=3),
    ]
    label = replace(labels["ZETIA"], blocks=tuple(blocks))
    assert validate(a, label, blocks).reason == "UNRESOLVED_IDENTIFIER"
    label = replace(label, blocks=tuple(blocks[:2]))
    assert validate(a, label, blocks[:1]).reason == "EVIDENCE_NOT_RETRIEVED"
    assert validate(a, label, blocks[:2]).status == "supported"


def test_multistrength_requires_independent_column(labels):
    label = labels["VIAGRA"]
    b = next(x for x in label.blocks if x.section == "43678-2")
    a = extract("The 100 mg tablet is debossed with VGR 100.", label.product, "p01")[0]
    d = validate(a, label, [b])
    assert d.status == "supported"
    assert len(d.evidence) >= 3
    assert validate(a.model_copy(update={"unit": "mcg"}), label, [b]).status == "contradicted"
    assert validate(a, replace(label, blocks=(b,)), [b]).status == "unknown"
    wrong = a.model_copy(update={"value": "debossed with vgr 50"})
    assert validate(wrong, label, [b]).status == "contradicted"


@pytest.mark.parametrize(
    "query,code",
    [
        ("Where is storage described?", "34069-5"),
        ("Which precautions mention monitoring?", "43685-7"),
        ("List contraindications.", "34070-3"),
        ("Where are drug interactions listed?", "34073-7"),
        ("Does the dosage and administration section list adjustments?", "34068-7"),
        ("What clinical studies are listed?", "34092-7"),
    ],
)
def test_reference_packets_stay_scoped(query, code, monkeypatch):
    monkeypatch.setenv("SEARCH_BACKEND", "fixture")
    assert inquiry_section(query) == code
    out = pipeline.analyze(query, "LIPITOR", kind="INQUIRY", mode="adaptive")
    assert out["disposition"] == "REFER_MEDICAL" and out["usage"]["calls"] == 0
    assert out["ranks"][0]["section"] == code
    assert {e["section"] for e in out["evidence"]} == {code}


def test_missing_section_abstains(monkeypatch):
    monkeypatch.setenv("SEARCH_BACKEND", "fixture")
    out = pipeline.analyze("Is there a boxed warning?", "NORVASC", kind="INQUIRY", mode="adaptive")
    assert out["disposition"] == "REFER_MEDICAL" and not out["evidence"]
    assert out["reasons"] == ["MISSING_SECTION"]
    assert out["proposal"] is None and out["usage"]["calls"] == 0
