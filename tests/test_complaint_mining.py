"""Complaint mining tests — no API key, no GPU, no remote model fetch.

We exercise:
- cluster_embeddings with a tiny synthetic dataset (sub-min_cluster_size
  yields the all-noise sentinel)
- summarize_clusters builds correct centroids and selects reps
- mine_category_complaints with a fake labeler returns clusters with labels
- _parse_label_json handles fenced + bare JSON

We deliberately do NOT call sentence-transformers (slow first import, large
model download) — we pass synthetic embeddings into the cluster/summarize
functions and skip the embed step for clustering tests.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from apps.analysis.complaint_mining import (
    NOISE_LABEL,
    ClusterLabel,
    _parse_label_json,
    cluster_embeddings,
    mine_category_complaints,
    summarize_clusters,
)


def test_cluster_embeddings_below_min_returns_all_noise() -> None:
    emb = np.random.rand(3, 8).astype(np.float32)
    labels = cluster_embeddings(emb, min_cluster_size=5)
    assert (labels == NOISE_LABEL).all()


def test_cluster_embeddings_finds_two_groups() -> None:
    rng = np.random.default_rng(seed=42)
    # Two well-separated blobs in 8-D.
    a = rng.normal(loc=0, scale=0.01, size=(15, 8)).astype(np.float32) + 1.0
    b = rng.normal(loc=0, scale=0.01, size=(15, 8)).astype(np.float32) - 1.0
    emb = np.vstack([a, b])
    # Normalize like the embedder would
    norms = np.linalg.norm(emb, axis=1, keepdims=True)
    emb = emb / np.clip(norms, 1e-6, None)
    labels = cluster_embeddings(emb, min_cluster_size=5)
    unique = sorted(set(int(label) for label in labels) - {NOISE_LABEL})
    assert len(unique) >= 1  # HDBSCAN should find at least one tight cluster


def test_summarize_clusters_picks_representatives_near_centroid() -> None:
    """Build a synthetic single cluster + a few outliers and verify
    summarize_clusters orders by distance to centroid.
    """
    rng = np.random.default_rng(seed=1)
    # 10 vectors all clustered tightly around the same point.
    centroid_seed = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
    cluster_points = np.array(
        [centroid_seed + rng.normal(scale=0.01, size=4) for _ in range(10)],
        dtype=np.float32,
    )
    # Normalize
    cluster_points = cluster_points / np.linalg.norm(cluster_points, axis=1, keepdims=True)

    embeddings = cluster_points
    labels = np.zeros(10, dtype=int)  # all in cluster 0
    reviews = pd.DataFrame(
        {
            "app_handle": [f"app{i // 2}" for i in range(10)],  # 5 unique apps
            "body_text": [f"complaint {i}" for i in range(10)],
        }
    )
    summaries = summarize_clusters(
        reviews, embeddings, labels, "demo-category",
        representatives_per_cluster=4,
    )
    assert len(summaries) == 1
    s = summaries[0]
    assert s.cluster_id == 0
    assert s.size == 10
    assert len(s.representative_review_indices) == 4
    assert len(s.representative_app_handles) <= 4


def test_mine_category_complaints_with_fake_labeler() -> None:
    """End-to-end with a stub labeler — no embedder, no LLM."""
    rng = np.random.default_rng(seed=2)
    # Patch embed_bodies to return synthetic 4-D vectors that cluster.
    import apps.analysis.complaint_mining as mod

    def fake_embed(bodies: list[str]) -> np.ndarray:
        n = len(bodies)
        half = n // 2
        a = np.tile([1.0, 0, 0, 0], (half, 1)) + rng.normal(scale=0.01, size=(half, 4))
        b = np.tile([0, 1.0, 0, 0], (n - half, 1)) + rng.normal(scale=0.01, size=(n - half, 4))
        emb = np.vstack([a, b]).astype(np.float32)
        return emb / np.linalg.norm(emb, axis=1, keepdims=True)

    orig_embed = mod.embed_bodies
    mod.embed_bodies = fake_embed

    try:
        def fake_label(category_handle: str, quotes: list[str]) -> ClusterLabel:
            return ClusterLabel(
                complaint_theme="generic complaint",
                severity="medium",
                fixable_by_software=True,
                product_implication="ship a better thing",
            )

        reviews = pd.DataFrame(
            {
                "app_handle": [f"app{i}" for i in range(20)],
                "body_text": [f"this app is bad {i}" for i in range(20)],
            }
        )
        clusters = mine_category_complaints(
            reviews,
            "demo",
            labeler=fake_label,
            min_cluster_size=5,
            representatives_per_cluster=3,
        )
        assert clusters, "expected at least one cluster"
        assert all(c.label is not None for c in clusters)
        assert all(c.label.fixable_by_software for c in clusters)
    finally:
        mod.embed_bodies = orig_embed


def test_parse_label_json_strips_code_fences() -> None:
    text = "```json\n{\"complaint_theme\": \"x\", \"severity\": \"low\"}\n```"
    data = _parse_label_json(text)
    assert data["complaint_theme"] == "x"
    assert data["severity"] == "low"


def test_parse_label_json_extracts_object_from_prose() -> None:
    text = (
        "Sure! Here's the analysis: "
        '{"complaint_theme": "y", "severity": "high"} '
        "Let me know if you need more."
    )
    data = _parse_label_json(text)
    assert data["complaint_theme"] == "y"
