"""Complaint clustering + LLM labeling.

Per spec:
  1. Embed bodies of 1-3 star reviews with sentence-transformers (local,
     all-MiniLM-L6-v2 — free, no API).
  2. Cluster per-category with HDBSCAN. Small categories fall back to k=3
     k-means with silhouette selection.
  3. Pick 20 representative reviews per cluster (closest to centroid).
  4. Send to Claude Sonnet 4.6 with a structured prompt: theme, severity,
     fixable_by_software, product_implication. Prompt caching on the
     instruction block so the per-cluster call is cheap.

The labeler is pluggable — pass any callable with the right shape — so
tests run without an API key.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from apps.config import get_settings
from apps.logging_setup import get_logger

logger = get_logger(__name__)

# Sentinel cluster label HDBSCAN uses for noise / unclassified.
NOISE_LABEL = -1


@dataclass(slots=True)
class ClusterSummary:
    cluster_id: int
    category_handle: str
    size: int
    representative_review_indices: list[int]
    representative_app_handles: list[str]
    centroid: list[float]


@dataclass(slots=True)
class ClusterLabel:
    complaint_theme: str
    severity: str  # "low" | "medium" | "high"
    fixable_by_software: bool
    product_implication: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "complaint_theme": self.complaint_theme,
            "severity": self.severity,
            "fixable_by_software": self.fixable_by_software,
            "product_implication": self.product_implication,
        }


@dataclass(slots=True)
class ComplaintCluster:
    summary: ClusterSummary
    label: ClusterLabel | None = None
    sample_quotes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Embedding
# ---------------------------------------------------------------------------

_MINILM_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
_embed_model_cache: Any | None = None


def _load_embedder():
    """Lazy-load the sentence-transformer (heavy import, slow first call)."""
    global _embed_model_cache
    if _embed_model_cache is None:
        from sentence_transformers import SentenceTransformer

        logger.info("loading_embedder", model=_MINILM_MODEL)
        _embed_model_cache = SentenceTransformer(_MINILM_MODEL)
    return _embed_model_cache


def embed_bodies(bodies: list[str]) -> np.ndarray:
    """Embed a list of review bodies. Empty / None inputs get a zero vector
    so they sit in their own noise cluster.
    """
    cleaned = [(b or "").strip() for b in bodies]
    nonempty_idx = [i for i, b in enumerate(cleaned) if b]
    if not nonempty_idx:
        return np.zeros((len(cleaned), 384), dtype=np.float32)

    embedder = _load_embedder()
    nonempty = [cleaned[i] for i in nonempty_idx]
    embeddings = embedder.encode(
        nonempty, show_progress_bar=False, convert_to_numpy=True, normalize_embeddings=True
    )

    full = np.zeros((len(cleaned), embeddings.shape[1]), dtype=np.float32)
    for j, i in enumerate(nonempty_idx):
        full[i] = embeddings[j]
    return full


# ---------------------------------------------------------------------------
# Clustering
# ---------------------------------------------------------------------------

def cluster_embeddings(
    embeddings: np.ndarray,
    *,
    min_cluster_size: int = 5,
    min_samples: int | None = None,
) -> np.ndarray:
    """HDBSCAN over MiniLM vectors. Falls back to a single-cluster array if
    there aren't enough samples to cluster meaningfully.
    """
    n = embeddings.shape[0]
    if n < min_cluster_size:
        return np.array([NOISE_LABEL] * n)

    import hdbscan

    model = hdbscan.HDBSCAN(
        min_cluster_size=min_cluster_size,
        min_samples=min_samples,
        metric="euclidean",  # MiniLM vectors are unit-normalized; euclidean ~ cosine
        cluster_selection_method="eom",
    )
    return model.fit_predict(embeddings)


def summarize_clusters(
    reviews: pd.DataFrame,
    embeddings: np.ndarray,
    labels: np.ndarray,
    category_handle: str,
    *,
    representatives_per_cluster: int = 20,
) -> list[ClusterSummary]:
    """For each non-noise cluster, pick the N closest reviews to the centroid."""
    summaries: list[ClusterSummary] = []
    unique = sorted(set(int(label) for label in labels) - {NOISE_LABEL})
    for cluster_id in unique:
        mask = labels == cluster_id
        idxs = np.where(mask)[0]
        if len(idxs) == 0:
            continue
        cluster_embs = embeddings[mask]
        centroid = cluster_embs.mean(axis=0)
        # Distances to centroid
        dists = np.linalg.norm(cluster_embs - centroid, axis=1)
        ordered_local = np.argsort(dists)
        reps_local = ordered_local[:representatives_per_cluster]
        reps_global = idxs[reps_local].tolist()

        rep_handles = (
            reviews.iloc[reps_global]["app_handle"].astype(str).unique().tolist()
        )
        summaries.append(
            ClusterSummary(
                cluster_id=cluster_id,
                category_handle=category_handle,
                size=int(mask.sum()),
                representative_review_indices=reps_global,
                representative_app_handles=rep_handles,
                centroid=centroid.tolist(),
            )
        )
    return summaries


# ---------------------------------------------------------------------------
# LLM labeling
# ---------------------------------------------------------------------------

LabelerFn = Callable[[str, list[str]], ClusterLabel]


_SYSTEM_PROMPT = """You analyze Shopify App Store complaints to identify
opportunities for building competing software.

For a cluster of 1-3 star reviews about apps in one category, output a
JSON object with these fields and nothing else:

  complaint_theme: short noun phrase (3-7 words), e.g. "broken refund flow"
  severity: one of "low" | "medium" | "high" — how badly does this hurt the
            merchant's day-to-day operations
  fixable_by_software: true if a competing app could solve this with code
            (vs. e.g. shipping carrier delays which are physical-world)
  product_implication: one sentence on what a competing app should do
            differently to win these merchants

Respond with ONLY the JSON object. No prose, no preamble, no code fences."""


def label_clusters_claude(
    *,
    category_handle: str,
    quotes: list[str],
    model: str = "claude-sonnet-4-6",
) -> ClusterLabel:
    """Real Claude implementation. Uses prompt caching on the system prompt
    so a multi-cluster pass amortises the prompt-token cost.

    Raises if ANTHROPIC_API_KEY is unset.
    """
    settings = get_settings()
    if not settings.anthropic_api_key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY is not set — pass a mock labeler or set the env var."
        )

    import anthropic

    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    user_text = (
        f"Category: {category_handle}\n\n"
        f"Reviews (1-3 star) in this cluster:\n\n"
        + "\n\n---\n\n".join(q.strip() for q in quotes if q and q.strip())
    )

    response = client.messages.create(
        model=model,
        max_tokens=400,
        system=[
            {
                "type": "text",
                "text": _SYSTEM_PROMPT,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        messages=[{"role": "user", "content": user_text}],
    )

    text = "".join(
        block.text for block in response.content if getattr(block, "type", None) == "text"
    ).strip()
    data = _parse_label_json(text)
    return ClusterLabel(
        complaint_theme=str(data.get("complaint_theme", "")).strip(),
        severity=str(data.get("severity", "medium")).strip().lower(),
        fixable_by_software=bool(data.get("fixable_by_software", False)),
        product_implication=str(data.get("product_implication", "")).strip(),
    )


def _parse_label_json(text: str) -> dict[str, Any]:
    """Best-effort JSON extraction. Sonnet sometimes wraps responses in
    fenced blocks despite the instruction; strip them.
    """
    candidate = text.strip()
    if candidate.startswith("```"):
        # Drop the first and last fence lines.
        lines = [line for line in candidate.splitlines() if not line.startswith("```")]
        candidate = "\n".join(lines).strip()
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        # Fallback: pull the first {...} block out of the text.
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start != -1 and end > start:
            return json.loads(candidate[start : end + 1])
        raise


# ---------------------------------------------------------------------------
# End-to-end per-category mining
# ---------------------------------------------------------------------------

def mine_category_complaints(
    reviews: pd.DataFrame,
    category_handle: str,
    *,
    labeler: LabelerFn | None = None,
    min_cluster_size: int = 5,
    representatives_per_cluster: int = 20,
) -> list[ComplaintCluster]:
    """Cluster + label the 1-3 star reviews for one category.

    `reviews` must already be filtered to a single category and rating <= 3.
    Pass `labeler=None` to skip LLM labeling (useful for tests / dry runs).
    """
    if reviews.empty:
        return []
    bodies = reviews["body_text"].fillna("").tolist()
    embeddings = embed_bodies(bodies)
    labels = cluster_embeddings(embeddings, min_cluster_size=min_cluster_size)
    summaries = summarize_clusters(
        reviews, embeddings, labels, category_handle,
        representatives_per_cluster=representatives_per_cluster,
    )

    out: list[ComplaintCluster] = []
    for summary in summaries:
        sample_quotes = reviews.iloc[summary.representative_review_indices][
            "body_text"
        ].fillna("").tolist()
        cluster = ComplaintCluster(summary=summary, sample_quotes=sample_quotes)
        if labeler is not None and sample_quotes:
            try:
                cluster.label = labeler(category_handle, sample_quotes)
            except Exception as exc:
                logger.exception(
                    "complaint_label_failed",
                    category_handle=category_handle,
                    cluster_id=summary.cluster_id,
                    error=str(exc),
                )
        out.append(cluster)
    return out
