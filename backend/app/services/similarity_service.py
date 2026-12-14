"""Cosine similarity used by the recommendation engine.

Same result as ``sklearn.metrics.pairwise.cosine_similarity`` for one pair of
vectors, including returning 0.0 when either vector is all zeros. The sklearn
call validates and converts its inputs on every invocation, which cost about
0.36 ms per call, or about 66 ms of an 82 ms /recommend request over 183
localities. ``tests/integration/test_similarity_equivalence.py`` checks that
engine output is identical to the sklearn implementation.
"""

import math


def get_similarity(
    user_vector,
    locality_vector,
):
    dot = sum(float(u) * float(v) for u, v in zip(user_vector, locality_vector))
    norm_u = math.sqrt(sum(float(u) * float(u) for u in user_vector))
    norm_v = math.sqrt(sum(float(v) * float(v) for v in locality_vector))
    if norm_u == 0.0 or norm_v == 0.0:
        return 0.0
    return dot / (norm_u * norm_v)
