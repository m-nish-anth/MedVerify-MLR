"""Scoped lexical and exact dense retrieval over immutable DailyMed blocks."""

import argparse
import json
import os
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from math import log1p
from pathlib import Path

import httpx
import numpy as np
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from rank_bm25 import BM25Okapi

from engine.atoms import NDC, SECTION_CODES, inquiry_section
from engine.bindings import packages
from sources.manifest import PRODUCTS, load
from sources.parse_spl import PACKAGING, Block, Label, digest

MODEL_ID = "sentence-transformers/all-MiniLM-L6-v2"
MODEL_REV = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
FILES = {
    "onnx/model.onnx": "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452",
    "tokenizer.json": "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
}
TOKEN = re.compile(r"\d{4,5}-\d{3,4}-\d{2}|\d+(?:\.\d+)?|[^\W\d_]+|[â‰¤â‰¥<>%]")
MODES = {"adaptive", "bm25", "dense", "fixture", "rrf"}
MAX_WORDPIECES = 256
_DOSE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:mg|mcg|Âµg|g|kg|ml)\s+tablets?\b", re.I)
_STRENGTH = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?) mg\b", re.I)


def chunk_table(metadata: sa.MetaData) -> sa.Table:
    """Public index. Only the migration identity should have INSERT rights."""
    if "chunk" in metadata.tables:
        return metadata.tables["chunk"]
    return sa.Table(
        "chunk",
        metadata,
        sa.Column("index_id", sa.String(64), primary_key=True),
        sa.Column("source_id", sa.String(96), primary_key=True),
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("block_id", sa.String(64), nullable=False),
        sa.Column("start", sa.Integer, nullable=False),
        sa.Column("end", sa.Integer, nullable=False),
        sa.Column("text_hash", sa.String(64), nullable=False),
        sa.Column("embedding", Vector(384).with_variant(sa.JSON(), "sqlite"), nullable=False),
        sa.CheckConstraint('start >= 0 AND "end" > start', name="ck_chunk_bounds"),
    )


@dataclass(frozen=True)
class Hit:
    block: Block
    score: float
    bm25_rank: int | None
    dense_rank: int | None
    mode: str
    index_id: str
    start: int
    end: int
    path: str = ""


@dataclass(frozen=True)
class Chunk:
    id: str
    block: Block
    start: int
    end: int
    text: str


def tokens(value: str) -> list[str]:
    parts = TOKEN.findall(value.casefold())
    return parts + [s.replace("-", "") for s in parts if "-" in s]


def _directory() -> Path:
    return Path(os.getenv("MEDVERIFY_MODEL_DIR", ".cache/medverify/minilm"))


def cache() -> None:
    """Only explicit offline preparation downloads weights. Search never calls this."""
    root = _directory()
    root.mkdir(parents=True, exist_ok=True)
    for name, sha in FILES.items():
        target = root / Path(name).name
        if target.exists() and digest(target.read_bytes()) == sha:
            continue
        with httpx.stream(
            "GET",
            f"https://huggingface.co/{MODEL_ID}/resolve/{MODEL_REV}/{name}",
            timeout=90,
            follow_redirects=True,
        ) as response:
            response.raise_for_status()
            data = bytearray()
            for piece in response.iter_bytes():
                data.extend(piece)
                if len(data) > 91_000_000:
                    raise ValueError("MODEL_TOO_LARGE")
            if digest(bytes(data)) != sha:
                raise ValueError("MODEL_HASH_MISMATCH")
        temp = target.with_suffix(".part")
        temp.write_bytes(data)
        temp.replace(target)


@lru_cache(maxsize=4)
def _verify(files: tuple[tuple[Path, str, int, int], ...]) -> bool:
    if not all(digest(path.read_bytes()) == sha for path, sha, _, _ in files):
        raise ValueError("MODEL_HASH_MISMATCH")
    return True


def _files() -> bool:
    paths = [(_directory() / Path(name).name, sha) for name, sha in FILES.items()]
    if not all(path.is_file() for path, _ in paths):
        return False
    return _verify(tuple((p, s, p.stat().st_mtime_ns, p.stat().st_size) for p, s in paths))


def _backend() -> str:
    backend = os.getenv("SEARCH_BACKEND", "fixture")
    if backend not in {"fixture", "onnx", "pgvector"}:
        raise ValueError("UNKNOWN_SEARCH_BACKEND")
    return backend


def dense_available() -> bool:
    return _backend() != "fixture" and _files()


@lru_cache(maxsize=1)
def _tokenizer():
    from tokenizers import Tokenizer

    config = json.loads((_directory() / "tokenizer.json").read_bytes())
    config["truncation"] = None
    config["padding"] = None
    tokenizer = Tokenizer.from_str(json.dumps(config))
    return tokenizer.compile() if hasattr(tokenizer, "compile") else tokenizer


@lru_cache(maxsize=1)
def _model():
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    return ort.InferenceSession(
        str(_directory() / "model.onnx"), sess_options=opts, providers=["CPUExecutionProvider"]
    )


def _encode(texts: list[str]) -> np.ndarray:
    """Mean pool non-padding tokens, then normalize for exact cosine ranking."""
    ids = [_tokenizer().encode(text).ids for text in texts]
    order = sorted(range(len(ids)), key=lambda i: len(ids[i]))
    vectors = np.empty((len(ids), 384), dtype=np.float32)
    for start in range(0, len(order), 16):
        batch = order[start : start + 16]
        width = len(ids[batch[-1]])
        if width > MAX_WORDPIECES:
            raise ValueError("EMBEDDING_CONTEXT_EXCEEDED")
        x = np.zeros((len(batch), width), dtype=np.int64)
        mask = np.zeros_like(x)
        for i, idx in enumerate(batch):
            x[i, : len(ids[idx])] = ids[idx]
            mask[i, : len(ids[idx])] = 1
        out = _model().run(
            None, {"input_ids": x, "attention_mask": mask, "token_type_ids": np.zeros_like(x)}
        )[0]
        pooled = (out * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
        vectors[batch] = pooled / np.linalg.norm(pooled, axis=1, keepdims=True)
    if not np.isfinite(vectors).all():
        raise ValueError("INVALID_EMBEDDING")
    return vectors


def _chunks(label: Label, dense: bool) -> list[Chunk]:
    chunks = []

    def offsets(text: str) -> list[tuple[int, int]]:
        if dense:
            return [
                m.span()
                for m in re.finditer(r"\S+", text)
                for _ in _tokenizer().encode(m.group(), add_special_tokens=False).ids
            ]
        return [m.span() for m in TOKEN.finditer(text)]

    for b in label.blocks:
        if b.missing_references:
            continue
        context = [b.heading] + [label.by_id[q].text for q in b.qualifiers]
        # Index derived identifiers for split-column tables, never include them in quotes.
        context += [p.ndc for p in label.packs if p.block_id == b.id and p.ndc not in b.text]
        prefix = " ".join(context) + " "
        spans = offsets(b.text)
        overhead = len(offsets(prefix))
        if not spans or overhead >= 220:
            continue
        size = max(32, 180 - overhead)
        if b.kind in ("row", "header", "list"):
            if overhead + len(spans) > MAX_WORDPIECES - 2:
                continue
            size = len(spans)
        i = 0
        while i < len(spans):
            j = min(i + size, len(spans))
            if j < len(spans):
                j = next((n for n in range(j, i + 31, -1) if b.text[spans[n - 1][1] - 1] in ".!?"), j)
            a = spans[i][0] if i else 0
            z = spans[j - 1][1] if j < len(spans) else len(b.text)
            full = prefix + b.text[a:z]
            if len(offsets(full)) <= MAX_WORDPIECES - 2:
                # Check the actual model input including special tokens and derived context.
                if dense and len(_tokenizer().encode(full).ids) > MAX_WORDPIECES:
                    raise ValueError("EMBEDDING_CONTEXT_EXCEEDED")
                chunks.append(Chunk(digest(f"{b.id}-{a}-{z}-{full}"), b, a, z, full))
            if j == len(spans):
                break
            i = j - 30
    return chunks


class Index:
    def __init__(self, label: Label, dense: bool):
        self.chunks = _chunks(label, dense)
        if not self.chunks:
            raise ValueError("EMPTY_INDEX")
        self.by_id = {c.id: c for c in self.chunks}
        self.source_id = label.source_id
        self.id = digest(
            label.manifest_hash + (MODEL_REV if dense else "fixture") + "".join(self.by_id)
        )
        self.bm25 = BM25Okapi([tokens(c.text) for c in self.chunks])
        self.vectors: np.ndarray | None = None
        # Structure may rescue candidates outside the lexical top 20. Only point at
        # indexed blocks and parse strengths from the body, never a prefixed header.
        self.by_ndc: dict[str, set[str]] = {}
        self.by_strength: dict[str, set[str]] = {}
        bindings = packages(label)
        for c in self.chunks:
            if c.block.section not in {PACKAGING, "43678-2"}:
                continue
            for pack in bindings:
                if c.block.id == pack.block_id:
                    self.by_ndc.setdefault(pack.ndc, set()).add(c.id)
            if c.block.kind in {"row", "list", "paragraph"}:
                for strength in _STRENGTH.findall(c.block.text[c.start : c.end]):
                    self.by_strength.setdefault(strength, set()).add(c.id)

    def embeddings(self) -> np.ndarray:
        if self.vectors is None:
            self.vectors = _encode([c.text for c in self.chunks])
        return self.vectors


@lru_cache(maxsize=12)
def _index(product: str, manifest: str, dense: bool) -> Index:
    label = load(product)
    if label.manifest_hash != manifest:
        raise ValueError("INDEX_MANIFEST_MISMATCH")
    return Index(label, dense)


def _rank(index: Index, scores: np.ndarray, positive: bool = False) -> dict[str, float]:
    pairs = [
        (c.id, float(s)) for c, s in zip(index.chunks, scores, strict=True) if s > 0 or not positive
    ]
    return dict(sorted(pairs, key=lambda pair: (-pair[1], pair[0]))[:20])


def fuse(*branches: list[str]) -> dict[str, float]:
    scores: dict[str, float] = {}
    for branch in branches:
        for rank, cid in enumerate(list(dict.fromkeys(branch))[:20], 1):
            scores[cid] = scores.get(cid, 0.0) + 1 / (60 + rank)
    return dict(sorted(scores.items(), key=lambda pair: (-pair[1], pair[0])))


_TABLE = chunk_table(sa.MetaData())


@lru_cache(maxsize=2)
def _database(url: str) -> sa.Engine:
    if not url.startswith(("postgresql+psycopg://", "postgresql://")):
        raise ValueError("REQUIRES_POSTGRES")
    return sa.create_engine(
        url.replace("postgresql://", "postgresql+psycopg://", 1),
        pool_size=2,
        max_overflow=1,
        pool_pre_ping=True,
        hide_parameters=True,
    )


def _scope(index: Index):
    return sa.and_(_TABLE.c.source_id == index.source_id, _TABLE.c.index_id == index.id)


def _check_index(conn: sa.Connection, index: Index) -> None:
    actual = conn.execute(sa.select(_TABLE.c.id, _TABLE.c.text_hash).where(_scope(index))).all()
    if dict(actual) != {c.id: digest(c.text) for c in index.chunks}:
        raise ValueError("INDEX_MANIFEST_MISMATCH")


def populate(conn: sa.Connection, label: Label) -> int:
    if not _files() or conn.dialect.name != "postgresql":
        raise ValueError("POSTGRES_AND_MODEL_REQUIRED")
    index = _index(label.product, label.manifest_hash, True)
    if not conn.scalar(sa.select(sa.func.count()).select_from(_TABLE).where(_scope(index))):
        conn.execute(
            _TABLE.insert(),
            [
                dict(
                    source_id=label.source_id,
                    index_id=index.id,
                    id=c.id,
                    block_id=c.block.id,
                    start=c.start,
                    end=c.end,
                    text_hash=digest(c.text),
                    embedding=v,
                )
                for c, v in zip(index.chunks, index.embeddings(), strict=True)
            ],
        )
    _check_index(conn, index)
    return len(index.chunks)


def _pg_rank(index: Index, vector: np.ndarray) -> dict[str, float]:
    db = _database(os.environ["DATABASE_URL"])
    with db.connect() as conn:
        _check_index(conn, index)
        distance = _TABLE.c.embedding.cosine_distance(vector)
        query = (
            sa.select(_TABLE.c.id, distance)
            .where(_scope(index))
            .order_by(distance, _TABLE.c.id)
            .limit(20)
        )
        return {cid: 1.0 - float(dist) for cid, dist in conn.execute(query)}


def _structure(index: Index, query: str) -> tuple[dict[str, float], str | None]:
    """Select candidates for a *subject*, independent of the asserted attribute or count."""
    codes = set(re.findall(rf"\b{NDC}\b", query))
    if codes:
        return {cid: 1.0 for code in codes for cid in index.by_ndc.get(code, ())}, None
    if query.casefold().startswith("how supplied packaging "):
        return {}, PACKAGING
    for name, section in SECTION_CODES.items():
        if query.casefold().startswith((name + " text:", name + " and usage ")):
            return {}, section
    pins = {}
    for strength in _DOSE.findall(query):
        for cid in index.by_strength.get(strength, ()):
            b = index.by_id[cid].block
            # Prefer packaging, where the reviewer can also inspect associated identifiers.
            pins[cid] = 2.0 if b.section == PACKAGING else 1.0
    return pins, None


def _adaptive(
    index: Index,
    pins: dict[str, float],
    section: str | None,
    lexical: dict[str, int],
    dense: dict[str, int],
) -> dict[str, float]:
    """A lexical first place alone beats a candidate ranked sixth by both branches."""
    scores = {}
    for cid in pins.keys() | lexical.keys() | dense.keys():
        score = pins.get(cid, 0.0)
        if index.by_id[cid].block.section == section:
            score += 1
        if cid in lexical:
            score += 0.7 / (10 + lexical[cid])
        if cid in dense:
            score += 0.3 / (10 + dense[cid])
        scores[cid] = score
    return dict(sorted(scores.items(), key=lambda pair: (-pair[1], pair[0])))


def _section_ranks(index: Index, query: str, section: str, lexical: dict[str, int]) -> dict[str, float]:
    """Length-normalized body, subsection and title evidence for a staff packet.

    Score distinct query terms against the entire intended section. An exact
    header token shared by all rows carries little weight. On broad questions
    prefer complete scope statements with a stated population over lead-ins.
    Keep a global lexical fallback for short or missing sections.
    """
    terms = set(tokens(query)) - set(
        "a an the and or of in for to on is are can be does with without this under "
        "indication indications usage section label use where what which how mentions "
        "discusses listed part cover prevention treatment condition disorder syndrome".split()
    )
    records = {}
    freq: Counter[str] = Counter()
    for c in index.chunks:
        b = c.block
        if b.section != section or b.kind == "header":
            continue
        title, _, subtitle = b.heading.partition(" / ")
        fields = tuple(Counter(tokens(v)) for v in (b.text[c.start : c.end], subtitle, title))
        records[c.id] = fields
        freq.update(terms.intersection(set().union(*fields)))
    n = len(records)
    if not n:
        return {cid: 1 / (10 + rank) for cid, rank in lexical.items()}
    means = [sum(fields[j].total() for fields in records.values()) / n or 1 for j in range(3)]
    scores = {}
    for cid, fields in records.items():
        body = index.by_id[cid].block.text
        score = 0.15
        for term in sorted(terms):
            tf = sum(
                w * min(1, field[term]) / (0.35 + 0.65 * field.total() / avg)
                for field, w, avg in zip(fields, (1.0, 0.6, 0.2), means, strict=True)
            )
            score += log1p((n - freq[term] + 0.5) / (freq[term] + 0.5)) * 2.2 * tf / (1.2 + tf)
        if re.search(r"\b(?:is|are) indicated (?:for|to)\b", body, re.I):
            score += 0.6
        if section == SECTION_CODES["indications"] and re.search(
            r"\b(?:adults?|patients?|children|pediatric)\b", body, re.I
        ):
            score += 0.15 / (1 + fields[0].total() / means[0])
        if body.rstrip().endswith(":"):
            score *= 0.25
        scores[cid] = score
    for cid, rank in lexical.items():
        scores.setdefault(cid, 0.3 / (10 + rank))
    return dict(sorted(scores.items(), key=lambda pair: -pair[1]))


def search(
    label: Label, query: str, mode: str = "rrf", k: int = 5, *, inquiry: bool = False
) -> list[Hit]:
    """Tenant and active source must be resolved by the caller before entering this adapter."""
    if mode not in MODES or not 1 <= k <= 20 or not query.strip():
        raise ValueError("INVALID_SEARCH")
    dense = mode != "fixture" and dense_available()
    index = _index(label.product, label.manifest_hash, dense)
    if not dense and mode not in {"bm25", "adaptive"}:
        mode = "fixture"
    pins, section = _structure(index, query) if mode == "adaptive" else ({}, None)
    scoped = inquiry and mode == "adaptive"
    if scoped:
        section = inquiry_section(query)
    adaptive_dense = mode == "adaptive" and dense and not pins and not scoped
    if adaptive_dense and len(_tokenizer().encode(query).ids) > MAX_WORDPIECES:
        adaptive_dense = False
    lexical = {} if mode == "dense" else _rank(index, index.bm25.get_scores(tokens(query)), True)
    semantic: dict[str, float] = {}
    if mode in {"dense", "rrf"} or adaptive_dense:
        vector = _encode([query])[0]
        semantic = (
            _pg_rank(index, vector)
            if _backend() == "pgvector"
            else _rank(index, index.embeddings() @ vector)
        )
    lexical_ranks = {cid: r for r, cid in enumerate(lexical, 1)}
    dense_ranks = {cid: r for r, cid in enumerate(semantic, 1)}
    path = mode + "+" + _backend() if semantic else "bm25"
    if scoped and section:
        ranked = _section_ranks(index, query, section, lexical_ranks)
        path = "section+fields"
    elif mode == "adaptive":
        ranked = _adaptive(index, pins, section, lexical_ranks, dense_ranks)
        if pins:
            path = "structural+bm25"
        else:
            path = ("section+" if section else "") + (
                "weighted+" + _backend() if adaptive_dense else "bm25"
            )
    else:
        ranked = fuse(list(lexical), list(semantic)) if mode == "rrf" else (lexical or semantic)
    found: dict[str, Hit] = {}
    for cid, score in ranked.items():
        c = index.by_id[cid]
        found.setdefault(
            c.block.id,
            Hit(
                c.block,
                score,
                lexical_ranks.get(cid),
                dense_ranks.get(cid),
                mode,
                index.id,
                c.start,
                c.end,
                path,
            ),
        )
        if len(found) >= k:
            break
    return list(found.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("cache", "index"))
    if parser.parse_args().action == "cache":
        cache()
        print("Verified", MODEL_ID, MODEL_REV)
    else:
        database = _database(os.getenv("MIGRATION_DATABASE_URL") or os.environ["DATABASE_URL"])
        with database.begin() as connection:
            for name in PRODUCTS:
                print(name, populate(connection, load(name)))
