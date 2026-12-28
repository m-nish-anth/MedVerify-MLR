"""Public snapshot metadata and a wholly fictional, revision-controlled training asset."""

from app.settings import PRODUCTS


def sources() -> list[dict]:
    from sources.manifest import load

    result = []
    for name in PRODUCTS:
        label = load(name)
        result.append(
            dict(
                product=name,
                setid=label.setid,
                version=label.version,
                digest=label.raw_hash,
                published=label.published_date,
                effective=label.effective_date,
                retrieved_at=label.retrieved_at,
                url=label.url,
                source_id=label.source_id,
                spl_id=label.spl_id,
                manifest_hash=label.manifest_hash,
                labeler=label.labeler,
            )
        )
    return result


def blocks() -> list[dict]:
    lines = [
        "Product information for healthcare professionals",
        "Draft for the packaging review workshop.",
        "Presentation and identification",
        "Verify each product code against the selected US label.",
        "Packaging information",
        "The following presentation is listed for this product.",
        "NDC 58151-354-77 is supplied in a bottle of 300.",
        "See the packaging statement in paragraph 7 for the referenced presentation.",
        "Product identification",
        "Retain the complete product code when comparing presentations.",
        "Packaging summary",
        "The pack described in paragraph 7 is the subject of this summary.",
        "Source information",
        "For the source quotation, consult the pinned How Supplied section.",
        "References",
        "DailyMed structured product label, selected US snapshot.",
        "Review notes",
        "This fictional material is for an internal exercise only.",
        "Document control",
        "Training copy. Do not distribute.",
    ]
    return [
        {
            "id": f"p{i:02d}",
            "style": "heading" if i in {1, 3, 5, 9, 11, 13, 15, 17, 19} else "body",
            "text": line,
            "depends_on": ["p07"] if i in (8, 12) else [],
        }
        for i, line in enumerate(lines, 1)
    ]


def bootstrap(store, settings, tenant="demo"):
    from app.worker import process
    from review.service import Actor

    if settings.url.startswith("sqlite"):
        store.setup()
    store.seed(sources(), blocks(), tenant=tenant)
    author = Actor(tenant, "author", "author")
    if not store.read(author, "runs", "A20")["items"]:
        store.mutate(
            author,
            "run",
            "",
            {"document_id": "A20", "revision": 3, "blocks": ["p07"], "kind": "PROMO"},
            "initial-a20-v3",
        )
    if settings.embedded:
        process(store, settings, tenant)
