"""Locality entity resolution.

The vocabulary is closed (localities that exist in the database), so lexical
matching with a small, validated alias table plus conservative fuzzy matching
beats an LLM or embeddings here. It is deterministic and testable, and it
cannot invent a locality.

Two tiers:

* ``scored``: localities with rows in feature_store.locality_feature. These
  can be answered.
* ``registry_only``: other names in core.locality. They are only matched
  exactly, so NivBot can say "known locality, but no rental data" instead of
  silently ignoring it.
"""

from __future__ import annotations

import difflib
import re
import threading
import time
from dataclasses import dataclass, field

_NON_ALNUM = re.compile(r"[^a-z0-9]+")

# Generic words that should never be an alias on their own.
GENERIC_WORDS = {
    "layout", "nagar", "city", "road", "phase", "stage", "block", "sector",
    "main", "cross", "new", "old", "east", "west", "north", "south", "near",
    "extension", "colony", "town", "halli", "palya", "the", "and", "of",
    "area", "areas", "locality", "localities", "place", "bangalore", "bengaluru",
    "ward", "1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th", "9th",
}

# Words that must never anchor a fuzzy match (common English + domain terms).
FUZZY_STOPWORDS = GENERIC_WORDS | {
    "what", "which", "where", "about", "their", "there", "these", "those",
    "better", "best", "rent", "rental", "budget", "metro", "compare", "between",
    "school", "schools", "hospital", "hospitals", "grocery", "family", "student",
    "students", "quiet", "cheap", "cheaper", "cheapest", "listing", "listings",
    "score", "scores", "ranked", "ranking", "higher", "lower", "living", "would",
    "should", "could", "people", "person", "someone", "limited", "affordable",
    "expensive", "accessibility", "available", "availability", "options",
    "explain", "strengths", "weaknesses", "suitable", "balance", "lifestyle",
    "walkability", "greenery", "parks", "safety", "water", "thanks", "hello",
    "please", "tell", "show", "more", "most", "least", "good", "great", "other",
}

# Hand-curated aliases (normalised alias -> exact locality name). An alias is
# only activated if its target exists in the scored set at load time.
MANUAL_ALIASES = {
    "hsr": "Hsr Layout",
    "btm": "Btm Layout",
    "ecity": "Electronics City",
    "e city": "Electronics City",
    "electronic city": "Electronics City",
    "indiranagar": "Indira Nagar",
    "kr puram": "Krishnarajapura",
    "k r puram": "Krishnarajapura",
    "marathalli": "Marathahalli",
    "jp nagar": "Jp Nagar",
    "whitefield": "Whitefield",
}


def normalize(text: str) -> str:
    return _NON_ALNUM.sub(" ", (text or "").lower()).strip()


@dataclass(frozen=True)
class LocalityRef:
    locality_id: str
    name: str


@dataclass
class Match:
    ref: LocalityRef
    surface: str  # the text span that matched
    position: int  # token index, for stable ordering
    method: str  # exact | alias | canonical | fuzzy


@dataclass
class MatchResult:
    scored: list[Match] = field(default_factory=list)
    registry_only: list[str] = field(default_factory=list)


class Gazetteer:
    def __init__(
        self,
        scored: list[tuple[str, str, str | None, float]],
        registry_only: list[str] | None = None,
    ):
        """
        scored: (locality_id, name, canonical_locality | None, listing_count)
        registry_only: names present in core.locality without features
        """
        self.refs: dict[str, LocalityRef] = {}
        self._index: dict[str, tuple[LocalityRef, str]] = {}
        listing_counts: dict[str, float] = {}

        for locality_id, name, _canonical, listings in scored:
            ref = LocalityRef(str(locality_id), name)
            self.refs[name] = ref
            listing_counts[name] = float(listings or 0)
            self._add(normalize(name), ref, "exact")
            self._add(normalize(name).replace(" ", ""), ref, "exact")

        # Canonical groups (analytics.locality_mapping): map the canonical name
        # to the member whose own name equals it, else the best-sampled member.
        groups: dict[str, list[str]] = {}
        for _id, name, canonical, _l in scored:
            if canonical:
                groups.setdefault(canonical, []).append(name)
        for canonical, members in groups.items():
            key = normalize(canonical)
            exact = [m for m in members if normalize(m) == key]
            target = exact[0] if exact else max(members, key=lambda m: listing_counts[m])
            self._add(key, self.refs[target], "canonical")

        # Suffix-stripped aliases ("hsr layout" -> "hsr"), only when unambiguous.
        stripped: dict[str, set[str]] = {}
        for name in self.refs:
            tokens = [t for t in normalize(name).split() if t not in GENERIC_WORDS]
            if tokens:
                stripped.setdefault(" ".join(tokens), set()).add(name)
        for alias, names in stripped.items():
            if len(names) == 1 and len(alias) >= 3 and alias not in FUZZY_STOPWORDS:
                self._add(alias, self.refs[next(iter(names))], "alias")

        for alias, target in MANUAL_ALIASES.items():
            if target in self.refs:
                self._add(alias, self.refs[target], "alias", override=True)

        self._registry_only = {
            normalize(n): n
            for n in (registry_only or [])
            if n
            and normalize(n) not in self._index
            and len(normalize(n)) >= 4
            and normalize(n) not in FUZZY_STOPWORDS
        }
        self._fuzzy_keys = [k for k in self._index if len(k) >= 5]

    def _add(self, key: str, ref: LocalityRef, method: str, override: bool = False) -> None:
        if not key:
            return
        if override or key not in self._index:
            self._index[key] = (ref, method)

    def __len__(self) -> int:
        return len(self.refs)

    def resolve_name(self, name: str) -> LocalityRef | None:
        """Resolve a single name (e.g. from client state or page context)."""
        key = normalize(name)
        hit = self._index.get(key) or self._index.get(key.replace(" ", ""))
        if hit:
            return hit[0]
        result = self.find(name)
        return result.scored[0].ref if len(result.scored) == 1 else None

    def find(self, text: str, max_ngram: int = 6, fuzzy: bool = True) -> MatchResult:
        tokens = normalize(text).split()
        used = [False] * len(tokens)
        result = MatchResult()
        seen: set[str] = set()

        def take(i: int, n: int, ref: LocalityRef, method: str) -> None:
            for j in range(i, i + n):
                used[j] = True
            if ref.name not in seen:
                seen.add(ref.name)
                result.scored.append(Match(ref, " ".join(tokens[i:i + n]), i, method))

        # 0) multi-word registry-only names that are longer than a scored match
        #    inside them ("Sector 6 Hsr Layout"): reported, but the parent
        #    scored locality inside them is still resolved.
        for n in range(min(max_ngram, len(tokens)), 1, -1):
            for i in range(0, len(tokens) - n + 1):
                gram = " ".join(tokens[i:i + n])
                name = self._registry_only.get(gram)
                if name and name not in result.registry_only:
                    result.registry_only.append(name)

        # 1) exact / alias / canonical, longest n-gram first
        for n in range(min(max_ngram, len(tokens)), 0, -1):
            for i in range(0, len(tokens) - n + 1):
                if any(used[i:i + n]):
                    continue
                gram = " ".join(tokens[i:i + n])
                hit = self._index.get(gram) or (
                    self._index.get(gram.replace(" ", "")) if n > 1 else None
                )
                if hit and gram not in FUZZY_STOPWORDS:
                    take(i, n, hit[0], hit[1])

        # 2) registry-only names (exact only)
        for n in range(min(max_ngram, len(tokens)), 0, -1):
            for i in range(0, len(tokens) - n + 1):
                if any(used[i:i + n]):
                    continue
                gram = " ".join(tokens[i:i + n])
                if gram in self._registry_only:
                    for j in range(i, i + n):
                        used[j] = True
                    if self._registry_only[gram] not in result.registry_only:
                        result.registry_only.append(self._registry_only[gram])

        # 3) conservative fuzzy matching for typos ("koramangla")
        for n in ((3, 2, 1) if fuzzy else ()):
            for i in range(0, len(tokens) - n + 1):
                if any(used[i:i + n]):
                    continue
                window = tokens[i:i + n]
                if any(t in FUZZY_STOPWORDS for t in window):
                    continue
                gram = " ".join(window)
                if len(gram) < 5 or gram.isdigit():
                    continue
                close = difflib.get_close_matches(gram, self._fuzzy_keys, n=1, cutoff=0.86)
                if close:
                    ref, _method = self._index[close[0]]
                    take(i, n, ref, "fuzzy")

        result.scored.sort(key=lambda m: m.position)
        return result


class GazetteerCache:
    """TTL cache around a DB-loaded Gazetteer.

    Only locality *names* are cached. Feature values are always read fresh, so
    the cache cannot serve stale scores or rents.
    """

    def __init__(self) -> None:
        self._value: Gazetteer | None = None
        self._loaded_at = 0.0
        self._lock = threading.Lock()

    def get(self, conn, ttl_seconds: int) -> tuple[Gazetteer, bool]:
        """Return (gazetteer, cache_hit)."""
        now = time.monotonic()
        if self._value is not None and ttl_seconds > 0 and now - self._loaded_at < ttl_seconds:
            return self._value, True
        with self._lock:
            if self._value is not None and ttl_seconds > 0 and time.monotonic() - self._loaded_at < ttl_seconds:
                return self._value, True
            self._value = load_gazetteer(conn)
            self._loaded_at = time.monotonic()
            return self._value, False

    def clear(self) -> None:
        with self._lock:
            self._value = None


def load_gazetteer(conn) -> Gazetteer:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT l.locality_id::text, l.name, m.canonical_locality, lc.feature_value
            FROM core.locality l
            JOIN (
                SELECT DISTINCT locality_id FROM feature_store.locality_feature
            ) f ON f.locality_id = l.locality_id
            LEFT JOIN analytics.locality_mapping m ON m.locality_id = l.locality_id
            LEFT JOIN feature_store.locality_feature lc
                   ON lc.locality_id = l.locality_id AND lc.feature_name = 'listing_count'
            """
        )
        scored = cur.fetchall()
        cur.execute(
            """
            SELECT l.name
            FROM core.locality l
            WHERE NOT EXISTS (
                SELECT 1 FROM feature_store.locality_feature f
                WHERE f.locality_id = l.locality_id
            )
            """
        )
        registry_only = [r[0] for r in cur.fetchall()]
    return Gazetteer(scored, registry_only)


GAZETTEER_CACHE = GazetteerCache()
