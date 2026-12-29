"""Optional offline experiment entry point. Only pass synthetic samples and a configured Ragas LLM."""

import asyncio
import math
import os
from importlib.metadata import version
from statistics import mean


async def score(samples: list[dict], *, llm, revision: str, limit: int, loopback: bool = False) -> dict:
    """Rows require user_input, retrieved_contexts, reference and generated response."""
    if (
        not revision
        or (not loopback and os.getenv("ALLOW_NETWORK") != "true")
        or not 0 < len(samples) <= limit
    ):
        raise ValueError("Explicit judge configuration and sample cap required")
    from ragas.metrics.collections import ContextPrecision, Faithfulness

    report: dict = {"version": version("ragas"), "judge": revision}
    for metric, key in ((Faithfulness(llm=llm), "response"), (ContextPrecision(llm=llm), "reference")):
        values = {}
        missing = []
        failed = []
        for sample in samples:
            case = sample["case_id"]
            if not sample.get(key) or not sample.get("retrieved_contexts"):
                missing.append(case)
                continue
            try:
                result = await asyncio.wait_for(
                    metric.ascore(**{k: sample[k] for k in ("user_input", key, "retrieved_contexts")}),
                    timeout=60,
                )
                value = float(result.value)
                if not math.isfinite(value):
                    raise ValueError
                values[case] = value
            except Exception:
                failed.append(case)
        report[type(metric).__name__] = dict(
            n=len(values),
            mean=mean(values.values()) if values else None,
            values=values,
            missing=missing,
            failed=failed,
        )
    return report
