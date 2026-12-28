"""Small exact-match policy for the independent DEMO-17 exercise."""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Record:
    market: str
    version: int
    quantity: str
    start: date
    end: date | None = None
    active: bool = True
    audience: str = "HCP"

    @property
    def wording(self) -> str:
        return f"The DEMO-17 starter kit includes {self.quantity} posters."


RECORDS = (
    Record("NORTH", 1, "two", date(2026, 1, 1)),
    Record("NORTH", 2, "three", date(2026, 12, 1), date(2027, 6, 30)),
    Record("NORTH", 3, "four", date(2026, 12, 10), active=False),
    Record("NORTH", 4, "five", date(2027, 8, 1)),
    Record("SOUTH", 1, "one", date(2026, 1, 1)),
)


def match(text: str, market: str, audience: str, on: date) -> int | None:
    """Return the one matching active version, or abstain. Never revive older wording."""
    candidates = (
        r
        for r in RECORDS
        if r.market == market and r.audience == audience and r.active and r.start <= on
    )
    current = max(candidates, key=lambda r: r.version, default=None)
    if current is None or (current.end and current.end < on):
        return None
    return current.version if text == current.wording else None
