"""Pick the top-N opportunities for PRD generation, honoring opportunities.yaml.

The selector reads from a scored DataFrame (the same shape compute_opportunity_scores
produces) and applies:
  - exclude:           drop these categories
  - pin:               put these at the top in the listed order
  - returns_slot_1:    optionally swap slot 1 for the returns-disposition app
                       when the data clears the gate
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
import yaml

from apps.analysis.complaint_mining import ComplaintCluster
from apps.logging_setup import get_logger

logger = get_logger(__name__)

DEFAULT_CONFIG_PATH = Path("opportunities.yaml")
RETURNS_HANDLE_HINT = "returns-and-exchanges"
RETURNS_SLUG = "returns-disposition-intelligence"


@dataclass(slots=True)
class OpportunitiesConfig:
    pin: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    returns_slot_1: bool = True
    fixable_complaint_density_min: float = 0.5
    pricing_ceiling_min: float = 150.0

    @classmethod
    def from_yaml(cls, path: Path | None = None) -> OpportunitiesConfig:
        path = path or DEFAULT_CONFIG_PATH
        if not path.exists():
            logger.warning("opportunities_yaml_missing", path=str(path), using="defaults")
            return cls()
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        gate = data.get("returns_slot_1_gate") or {}
        return cls(
            pin=list(data.get("pin") or []),
            exclude=list(data.get("exclude") or []),
            returns_slot_1=bool(data.get("returns_slot_1", True)),
            fixable_complaint_density_min=float(
                gate.get("fixable_complaint_density_min", 0.5)
            ),
            pricing_ceiling_min=float(gate.get("pricing_ceiling_min", 150.0)),
        )


@dataclass(slots=True)
class Opportunity:
    """One slot in the top-N selection."""

    rank: int
    category_handle: str
    slug: str
    composite_score: float
    is_returns_disposition_slot: bool = False
    pinned_reason: str | None = None


def _slugify(handle: str) -> str:
    """Filesystem-safe-ish slug. Handles are already alnum + dashes; just trim."""
    return handle.replace("/", "-")[:80]


def fixable_density(clusters: list[ComplaintCluster]) -> float:
    """Share of LABELED clusters marked fixable_by_software."""
    labelled = [c for c in clusters if c.label is not None]
    if not labelled:
        return 0.0
    return sum(1 for c in labelled if c.label.fixable_by_software) / len(labelled)


def returns_slot_1_qualifies(
    scored: pd.DataFrame,
    complaint_clusters_by_category: dict[str, list[ComplaintCluster]],
    config: OpportunitiesConfig,
) -> str | None:
    """Returns the qualifying returns category handle, or None.

    A returns category qualifies if:
      - its handle contains 'returns-and-exchanges'
      - fixable_complaint_density meets the gate
      - pricing_ceiling_p90 meets the gate
    """
    candidates = scored[
        scored["category_handle"].str.contains(RETURNS_HANDLE_HINT, na=False)
    ]
    if candidates.empty:
        return None
    # Best returns category by composite_score that clears the gate.
    candidates = candidates.sort_values("composite_score", ascending=False)
    for _, row in candidates.iterrows():
        handle = row["category_handle"]
        ceil = float(row.get("pricing_ceiling_p90") or 0.0)
        density = fixable_density(complaint_clusters_by_category.get(handle, []))
        if (
            density >= config.fixable_complaint_density_min
            and ceil >= config.pricing_ceiling_min
        ):
            logger.info(
                "returns_slot_1_qualified",
                category=handle,
                fixable_density=density,
                pricing_ceiling=ceil,
            )
            return handle
    logger.info("returns_slot_1_not_qualified")
    return None


def select_opportunities(
    scored: pd.DataFrame,
    complaint_clusters_by_category: dict[str, list[ComplaintCluster]],
    *,
    n: int = 5,
    config: OpportunitiesConfig | None = None,
) -> list[Opportunity]:
    """Return the top-N opportunities, applying pin/exclude/returns-slot-1."""
    config = config or OpportunitiesConfig()
    if scored.empty:
        return []

    df = scored.copy()
    if config.exclude:
        df = df[~df["category_handle"].isin(set(config.exclude))]

    selected: list[Opportunity] = []
    used: set[str] = set()

    # Slot 1: returns disposition (if qualifying)
    if config.returns_slot_1:
        returns_handle = returns_slot_1_qualifies(
            df, complaint_clusters_by_category, config
        )
        if returns_handle is not None:
            row = df[df["category_handle"] == returns_handle].iloc[0]
            selected.append(
                Opportunity(
                    rank=1,
                    category_handle=returns_handle,
                    slug=RETURNS_SLUG,
                    composite_score=float(row["composite_score"]),
                    is_returns_disposition_slot=True,
                )
            )
            used.add(returns_handle)

    # Slots 2..N: honor pin first, then fill by composite_score.
    pinned_available = [
        h for h in config.pin if h not in used and h in set(df["category_handle"])
    ]
    for handle in pinned_available:
        if len(selected) >= n:
            break
        row = df[df["category_handle"] == handle].iloc[0]
        selected.append(
            Opportunity(
                rank=len(selected) + 1,
                category_handle=handle,
                slug=_slugify(handle),
                composite_score=float(row["composite_score"]),
                pinned_reason="opportunities.yaml pin",
            )
        )
        used.add(handle)

    # Fill remaining slots from the ranking, skipping used.
    remaining = df[~df["category_handle"].isin(used)].sort_values(
        "composite_score", ascending=False
    )
    for _, row in remaining.iterrows():
        if len(selected) >= n:
            break
        selected.append(
            Opportunity(
                rank=len(selected) + 1,
                category_handle=row["category_handle"],
                slug=_slugify(row["category_handle"]),
                composite_score=float(row["composite_score"]),
            )
        )
        used.add(row["category_handle"])

    return selected
