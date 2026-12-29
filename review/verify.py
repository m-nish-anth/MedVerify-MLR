"""Standalone read-only ledger replay and append-only external head export."""

import argparse
import json
import os
from hashlib import sha256
from pathlib import Path

from .audit import read_chain, verify_chain
from .db import Database


def export_head(database: Database, tenant: str, stream: str, path: Path):
    with database.transaction(tenant) as tx:
        result = read_chain(tx, stream)
    if not result["verified"]:
        raise ValueError(result["error"])
    _save_head(result, tenant, stream, path)


def _save_head(result, tenant, stream, path):
    # Refuse to overwrite any previously trusted checkpoint.
    with path.open("x", encoding="utf8") as output:
        json.dump({"tenant": tenant, "stream": stream, **result["head"]}, output, sort_keys=True)
        output.write("\n")
        output.flush()
        os.fsync(output.fileno())


def configure(parser):
    parser.add_argument("--tenant", default="demo")
    parser.add_argument("--stream", default="A20")
    files = parser.add_mutually_exclusive_group()
    files.add_argument("--export", type=Path)
    files.add_argument(
        "--bundle", type=Path, help="Create a new directory with JSON, CSV and checksums"
    )
    files.add_argument(
        "--check-bundle", type=Path, help="Verify an exported directory without a database"
    )
    parser.add_argument("--compare", type=Path, help="Require a previously retained external head")


def _files(result):
    from app.audit_export import export_chain

    data = {f"audit.{fmt}": bytes(export_chain(result, fmt).body) for fmt in ("json", "csv")}
    manifest = "".join(f"{sha256(body).hexdigest()}  {name}\n" for name, body in data.items())
    return {**data, "manifest.sha256": manifest.encode("ascii")}


def _offline(folder, tenant, stream, checkpoint):
    # Rebuild rows from the event payloads. Never trust the exported verified flag,
    # or use filenames supplied by a manifest to locate files on the machine.
    raw = json.loads((folder / "audit.json").read_bytes())
    rows = []
    for event in raw["items"]:
        if not isinstance(event, dict):
            raise ValueError("Invalid audit entry")
        payload = dict(event)
        rows.append(
            dict(
                digest=payload.pop("digest"),
                event_id=payload["id"],
                seq=payload["seq"],
                payload=payload,
            )
        )
    if not rows or not isinstance(raw["head"], dict):
        raise ValueError("Missing audit history or head")
    result = verify_chain(tenant, stream, rows, raw["head"], checkpoint)
    if result["verified"]:
        for name, expected in _files(result).items():
            if (folder / name).read_bytes() != expected:
                raise ValueError(f"Bundle mismatch in {name}")
    return result


def _verify(args):
    checkpoint = None
    if args.compare:
        checkpoint = json.loads(args.compare.read_text(encoding="utf8"))
        if checkpoint["tenant"] != args.tenant or checkpoint["stream"] != args.stream:
            raise ValueError("Wrong tenant or stream in checkpoint")
    if args.check_bundle:
        return _offline(args.check_bundle, args.tenant, args.stream, checkpoint)
    database = Database(os.environ.get("DATABASE_URL") or "sqlite:///.data/medverify.db")
    try:
        with database.transaction(args.tenant) as tx:
            result = read_chain(tx, args.stream, checkpoint)
    finally:
        database.engine.dispose()
    if result["verified"]:
        if args.export:
            _save_head(result, args.tenant, args.stream, args.export)
        if args.bundle:
            files = _files(result)
            args.bundle.mkdir(mode=0o700)
            for name, data in files.items():
                with (args.bundle / name).open("xb") as out:
                    out.write(data)
    return result


def run(args):
    from sqlalchemy.exc import SQLAlchemyError

    try:
        result = _verify(args)
    except (ValueError, OSError, KeyError, TypeError, SQLAlchemyError) as exc:
        print(
            json.dumps(
                {"verified": False, "error": f"Audit verification failed ({type(exc).__name__})"}
            )
        )
        raise SystemExit(1) from None
    result.pop("items")
    print(json.dumps(result))
    if not result["verified"]:
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    configure(parser)
    run(parser.parse_args())


if __name__ == "__main__":
    main()
