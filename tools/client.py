"""Standalone, no-key MCP proof. Run after seeding the demo database."""

import asyncio
import json
import sys

from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from app.settings import Settings
from review.service import Actor, Store


def client(url, actor, run_id, staff=False):
    transport = StdioTransport(
        command=sys.executable,
        args=["-m", "tools.server"],
        env={
            "DATABASE_URL": url,
            "MV_TENANT": actor.tenant,
            "MV_USER": actor.user,
            "MV_ROLE": actor.role,
            "MV_RUN": run_id,
            "MV_STAFF": "1" if staff else "0",
            "ALLOW_NETWORK": "false",
        },
    )
    return Client(transport, timeout=15)


async def proof(url: str):
    actor = Actor()
    db = Store(url)
    try:
        run = next(
            r
            for r in db.read(actor, "runs", "A20")["items"]
            if not r["stale"] and r["blocks"] == ["p07"] and r["atoms"]
        )
    finally:
        db.engine.dispose()
    async with client(url, actor, run["run_id"]) as c:
        names = sorted(t.name for t in await c.list_tools())
        if names != ["get_label_span", "search_fda_label"]:
            raise RuntimeError("Unexpected capabilities")
        args = dict(
            run_id=run["run_id"], atom_id=run["atoms"][0]["id"], query="58151-354-77 bottle", k=3
        )
        data = (await c.call_tool("search_fda_label", args)).data
        item = data["items"][0]
        span = (
            await c.call_tool(
                "get_label_span",
                {
                    "run_id": run["run_id"],
                    **{key: item[key] for key in ("candidate_id", "start", "end")},
                },
            )
        ).data
        denied = await c.call_tool(
            "search_fda_label", {**args, "run_id": "foreign"}, raise_on_error=False
        )
        return {"tools": names, "quote": span["quote"], "out_of_scope_denied": denied.is_error}


if __name__ == "__main__":
    print(json.dumps(asyncio.run(proof(Settings().url)), indent=2))
