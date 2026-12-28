"""Standalone read-only ledger replay and append-only external head export."""

import argparse
import json
import os
from pathlib import Path

from .audit import read_chain
from .db import Database


def export_head(database: Database, tenant: str, stream: str, path: Path):
    with database.transaction(tenant) as tx:
        result = read_chain(tx, stream)
    if not result["verified"]:
        raise ValueError(result["error"])
    # Refuse to overwrite any previously trusted checkpoint.
    with path.open("x", encoding="utf8") as output:
        json.dump({"tenant": tenant, "stream": stream, **result["head"]}, output, sort_keys=True)
        output.write("\n")
        output.flush()
        os.fsync(output.fileno())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", default="demo")
    parser.add_argument("--stream", default="A20")
    files = parser.add_mutually_exclusive_group()
    files.add_argument("--export", type=Path)
    files.add_argument("--compare", type=Path)
    args = parser.parse_args()
    database = Database(os.environ.get("DATABASE_URL") or "sqlite:///.data/medverify.db")
    if args.export:
        export_head(database, args.tenant, args.stream, args.export)
        return
    checkpoint = None
    if args.compare:
        checkpoint = json.loads(args.compare.read_text(encoding="utf8"))
        if checkpoint["tenant"] != args.tenant or checkpoint["stream"] != args.stream:
            raise SystemExit("Wrong tenant or stream in checkpoint")
    with database.transaction(args.tenant) as tx:
        result = read_chain(tx, args.stream, checkpoint)
    result.pop("items")
    print(json.dumps(result))
    raise SystemExit(0 if result["verified"] else 1)


if __name__ == "__main__":
    main()
