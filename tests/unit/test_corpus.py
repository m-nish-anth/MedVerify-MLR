from dataclasses import replace

import httpx
import pytest

from engine.search import dense_available, fuse, search
from sources.dailymed import verify_remote
from sources.manifest import PRODUCTS, load, raw_xml, record
from sources.parse_spl import canonical, digest, parse_spl


@pytest.mark.parametrize(
    "product,ndc,amount,container,bad",
    [
        ("NORVASC", "58151-354-77", 90, "bottle", ("58151-354-77", 300, "bottle")),
        ("LIPITOR", "58151-156-77", 90, "bottle", ("58151-156-77", 60, "bottle")),
        ("COZAAR", "78206-122-02", 90, "bottle", ("78206-122-01", 90, "bottle")),
        ("ZOCOR", "78206-181-02", 90, "bottle", ("78206-181-02", 30, "bottle")),
        ("PLAVIX", "0024-1332-30", 30, "unit-dose package", ("0024-1332-30", 30, "bottle")),
    ],
)
def test_pack_proofs(product, ndc, amount, container, bad, monkeypatch):
    monkeypatch.setenv("SEARCH_BACKEND", "fixture")
    label = load(product)
    tuples = {(p.ndc, p.count, p.container): p for p in label.packs}
    assert bad not in tuples
    pack = tuples[ndc, amount, container]
    for bid, a, z in pack.spans:
        b = label.by_id[bid]
        prefix, highlight, suffix = b.slice(a, z)
        assert highlight and prefix + highlight + suffix == b.text
    hits = search(label, ndc)
    assert pack.block_id in [h.block.id for h in hits]
    assert all(h.mode == "fixture" for h in hits)


def test_shuffle_and_invalid_merge():
    import re

    raw = raw_xml("COZAAR")
    start = raw.index(b"NDC 78206-xxx-xx")
    a = raw.index(b"<tbody>", start)
    z = raw.index(b"</tbody>", a)
    rows = re.findall(rb"<tr\b.*?</tr>", raw[a:z], re.S)
    shuffled = raw[:a] + b"<tbody>" + b"".join(rows[::-1]) + raw[z:]

    def parse(data):
        return parse_spl(data, record("COZAAR") | {"raw_hash": digest(data)})

    assert [(p.ndc, p.count) for p in parse(shuffled).packs][:2] == [
        ("78206-123-01", 30),
        ("78206-123-02", 90),
    ]
    assert not parse(raw.replace(b"Bottle/90", b"")).packs[-1].ndc.endswith("02")
    broken = raw[: start - 120] + raw[start - 120 :].replace(b'colspan="2"', b'colspan="66"', 1)
    assert parse(broken).quarantined and not parse(broken).packs


def test_unicode_and_integrity():
    text = canonical("😀\u00a0not e\u0301\r\nnot é")
    assert text == "😀 not é\nnot é"
    b = replace(load("NORVASC").blocks[0], text=text, hash=digest(text))
    assert b.slice(8, 13) == ("😀 not é\n", "not é", "")
    with pytest.raises(ValueError):
        replace(b, text="changed").slice(0, 1)
    for data in [b"<!DOCTYPE doc><doc/>", b"<document/>", b"broken"]:
        with pytest.raises(ValueError):
            parse_spl(data, record("NORVASC"))
    with pytest.raises(ValueError, match="IDENTITY"):
        parse_spl(raw_xml("NORVASC"), record("NORVASC") | {"version": 999})


def test_no_redirect():
    def redirect(request):
        assert request.url.host == "dailymed.nlm.nih.gov"
        return httpx.Response(302, headers={"Location": "https://example.org"})

    with (
        httpx.Client(transport=httpx.MockTransport(redirect)) as client,
        pytest.raises(httpx.HTTPStatusError),
    ):
        verify_remote(client, "PLAVIX")


def test_scope_and_ranks(monkeypatch):
    monkeypatch.setenv("SEARCH_BACKEND", "fixture")
    assert fuse(["a", "a"], ["b", "c", "a"])["a"] == 1 / 61 + 1 / 63
    for product in PRODUCTS:
        with pytest.raises(ValueError, match="MANIFEST"):
            search(replace(load(product), raw_hash="invalid"), "sample")


@pytest.mark.dense
def test_minilm(monkeypatch):
    monkeypatch.setenv("SEARCH_BACKEND", "onnx")
    if not dense_available():
        pytest.skip("Cache MiniLM explicitly before dense tests")
    hits = search(load("NORVASC"), "NDC 58151-354-77")
    assert hits and hits[0].mode == "rrf" and any(h.dense_rank for h in hits)
