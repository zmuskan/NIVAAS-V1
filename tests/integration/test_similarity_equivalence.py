"""The dependency-free cosine must not change any recommendation.

Runs the real engine over a grid of budgets x lifestyles x priorities x work
areas, once with the original sklearn implementation and once with the
current one, and requires identical output.
"""

import random

import pytest

sklearn_pairwise = pytest.importorskip("sklearn.metrics.pairwise")
psycopg = pytest.importorskip("psycopg")


def sklearn_similarity(u, v):
    return float(sklearn_pairwise.cosine_similarity([u], [v])[0][0])


def test_cosine_matches_sklearn_on_random_vectors():
    from backend.app.services.similarity_service import get_similarity

    rng = random.Random(7)
    for _ in range(2000):
        u = [rng.uniform(0, 100) for _ in range(3)]
        v = [rng.choice([0.0, rng.uniform(0, 100)]) for _ in range(3)]
        assert get_similarity(u, v) == pytest.approx(sklearn_similarity(u, v), abs=1e-12)
    assert get_similarity([100, 100, 100], [0, 0, 0]) == sklearn_similarity([100, 100, 100], [0, 0, 0]) == 0.0


def test_engine_output_identical_to_sklearn_version(monkeypatch):
    from backend.app.config import settings

    try:
        conn = psycopg.connect(settings.DATABASE_URL, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("NIVAAS database not reachable")
    from backend.app.repositories.recommendation_repository import RecommendationRepository
    from backend.app.services import recommendation_service as rs

    grid = [
        (lo, hi, work, prio, life)
        for lo, hi in ((0, 15000), (0, 25000), (15000, 40000), (0, 10_000_000))
        for work in ("", "whitefield", "koramangala")
        for prio in ("", "affordable", "choices", "quiet", "active")
        for life in ("", "student", "family", "couple", "young professional")
    ]
    with conn:
        svc = rs.RecommendationService(RecommendationRepository(conn))
        current = [svc.recommend(lo, hi, w, p, l, None, 1000).model_dump() for lo, hi, w, p, l in grid]
        monkeypatch.setattr(rs, "get_similarity", sklearn_similarity)
        reference = [svc.recommend(lo, hi, w, p, l, None, 1000).model_dump() for lo, hi, w, p, l in grid]
    assert current == reference
