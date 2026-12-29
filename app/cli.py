"""Reproducible local paths for the training workbench."""

import argparse
import json
import os

from app.settings import Settings
from review.service import Store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed").add_argument("--mode", choices=["fixture"], default="fixture")
    sub.add_parser("demo").add_argument("--port", type=int, default=8000)
    sub.add_parser("preflight")
    sub.add_parser("stress").add_argument("--pages", type=int, default=200)
    evaluation = sub.add_parser("evaluate")
    evaluation.add_argument("--set", choices=["dev", "locked", "challenge"], default="dev")
    evaluation.add_argument("--modes", default="bm25,adaptive,dense,rrf")
    evaluation.add_argument("--repeats", type=int, default=1)
    evaluation.add_argument("--output")
    from review import verify

    audit = sub.add_parser("verify-audit", help="Check history or validate an offline audit bundle")
    verify.configure(audit)
    args = parser.parse_args()
    if args.command == "verify-audit":
        verify.run(args)
        return
    settings = Settings()
    if args.command == "evaluate":
        from evals.runner import evaluate

        report = evaluate(args.set, args.modes.split(","), repeats=args.repeats, output=args.output)
        print(
            json.dumps(
                {mode: r.get("metrics", r.get("status")) for mode, r in report["runs"].items()},
                indent=2,
            )
        )
    elif args.command == "stress":
        from app.operations import stress

        print(json.dumps(stress(args.pages), indent=2))
    elif args.command == "preflight":
        from app.operations import preflight

        result = preflight(Store(settings.url), settings)
        print(json.dumps(result, indent=2))
        if not result["ready"]:
            raise SystemExit(1)
    else:
        from app.seed import bootstrap

        if args.command == "seed":
            os.environ["MODEL_MODE"] = "fixture"
            bootstrap(Store(settings.url), settings)
        else:
            import uvicorn

            from app.api import create_app

            if not settings.local:
                parser.error("demo requires loopback local mode")
            uvicorn.run(
                create_app(settings, seed=not settings.readonly),
                host="127.0.0.1",
                port=args.port,
                access_log=False,
            )


if __name__ == "__main__":
    main()
