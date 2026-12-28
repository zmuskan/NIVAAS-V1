"""Amenity facts, lifestyle labels and amenity priority fits: the one implementation.

Every consumer-facing statement NIVAAS makes about what is near a locality
comes from here: Explore cards and filters, recommendation highlights and
explanations, the locality page and NivBot's recommendation summaries. Nothing
else may invent wording or thresholds for these facts.

Input: the 17 accessibility features of feature_store.locality_feature
(OpenStreetMap, methodology access-v1), read through backend.app.rag.access
so that "measured" means exactly what it means everywhere else (status ok or
zero_in_source). A locality without measurements is NOT a locality with zero
amenities: its facts say "not yet mapped" and its fits are None (the engine
applies its neutral 50).

Labels use fixed thresholds chosen from the measured distribution of December
2026 (100 measured localities; percentile in brackets). They describe what
OpenStreetMap maps around the locality's reference point, never safety,
quietness, suitability for a kind of household, nightlife or commute time.

    Food options nearby            restaurants_1km >= 28            (~P60)
    Parks and green spaces nearby  parks_1km >= 12                  (~P50-60)
    Everyday essentials nearby     supermarkets_1km >= 9 and pharmacies_1km >= 5   (both ~P50)
    Metro nearby                   nearest_metro_station_m <= 1000  (straight line; 29 of 97)
    Bus stops nearby               bus_stops_500m >= 5              (~P60)
    Healthcare facilities nearby   hospitals_2km >= 27              (~P60)
    Schools and colleges nearby    schools_2km >= 28 and colleges_2km >= 7         (both ~P50)
    Gyms nearby                    gyms_1km >= 3                    (~P70; 32 of 100 have none mapped)

docs/analysis/RANKING_SIMULATION.md lists how many localities earn each label.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from psycopg.rows import dict_row

from backend.app.rag import access
from backend.app.rag.access import ACCESS_FEATURES

Values = dict[str, float | None]

NOT_MAPPED = "Amenity information not yet mapped for this locality."
MAPPED_NOTE = "Counts are what OpenStreetMap has mapped, not necessarily every facility that exists."


def _count(v: float | None) -> int | None:
    return None if v is None else int(round(v))


def distance_phrase(metres: float) -> str:
    """Rounded straight-line distance without false precision."""
    if metres < 1000:
        return f"about {max(50, int(round(metres / 50.0)) * 50)} m"
    return f"about {metres / 1000:.1f} km"


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Category:
    key: str
    label: str                       # the consumer label, when earned
    title: str                       # neutral heading ("Metro", "Food")
    features: tuple[str, ...]
    earned: Callable[[Values], bool]
    fact: Callable[[Values, str], str | None]   # (values, lifestyle) -> sentence, None if unmeasured
    rule: str                        # the label's rule in plain words


def _all(v: Values, *names: str) -> bool:
    return all(v.get(n) is not None for n in names)


def _metro_fact(v: Values, _: str) -> str | None:
    d = v.get("nearest_metro_station_m")
    if d is None:
        return None
    return f"Metro station {distance_phrase(d)} away (straight line)"


def _bus_fact(v: Values, _: str) -> str | None:
    n = _count(v.get("bus_stops_500m"))
    if n is None:
        return None
    return "No bus stops mapped within 500 m" if n == 0 else f"{_plural(n, 'bus stop', 'bus stops')} mapped within 500 m"


def _food_fact(v: Values, _: str) -> str | None:
    n = _count(v.get("restaurants_1km"))
    if n is None:
        return None
    if n == 0:
        return "No restaurants or cafés mapped within 1 km"
    return f"{_plural(n, 'restaurant or café', 'restaurants and cafés')} mapped within 1 km"


def _parks_fact(v: Values, _: str) -> str | None:
    n = _count(v.get("parks_1km"))
    if n is None:
        return None
    if n == 0:
        d = v.get("nearest_park_m")
        return "No parks mapped within 1 km" + (f"; nearest {distance_phrase(d)} away" if d is not None else "")
    return f"{_plural(n, 'park or garden', 'parks and gardens')} mapped within 1 km"


def _essentials_fact(v: Values, _: str) -> str | None:
    g, p = _count(v.get("supermarkets_1km")), _count(v.get("pharmacies_1km"))
    if g is None and p is None:
        return None
    parts = []
    if g is not None:
        parts.append(_plural(g, "grocery store", "grocery stores") if g else "no grocery stores")
    if p is not None:
        parts.append(_plural(p, "pharmacy", "pharmacies") if p else "no pharmacies")
    text = " and ".join(parts) + " mapped within 1 km"
    return text[0].upper() + text[1:]


def _health_fact(v: Values, _: str) -> str | None:
    h, d = _count(v.get("hospitals_2km")), v.get("nearest_hospital_m")
    if h is None:
        return None
    if h == 0:
        return "No hospitals mapped within 2 km"
    text = f"{_plural(h, 'hospital', 'hospitals')} mapped within 2 km"
    return text + (f"; nearest {distance_phrase(d)} away" if d is not None else "")


def _education_fact(v: Values, lifestyle: str) -> str | None:
    s, c = _count(v.get("schools_2km")), _count(v.get("colleges_2km"))
    if s is None and c is None:
        return None
    school = None if s is None else (_plural(s, "school", "schools") if s else "no schools")
    college = None if c is None else (_plural(c, "college", "colleges") if c else "no colleges")
    order = [college, school] if lifestyle == "student" else [school, college]
    text = " and ".join(p for p in order if p) + " mapped within 2 km"
    return text[0].upper() + text[1:]


def _gym_fact(v: Values, _: str) -> str | None:
    n = _count(v.get("gyms_1km"))
    if n is None:
        return None
    return "No gyms mapped within 1 km" if n == 0 else f"{_plural(n, 'gym', 'gyms')} mapped within 1 km"


def _ge(name: str, threshold: float) -> Callable[[Values], bool]:
    return lambda v: v.get(name) is not None and v[name] >= threshold


CATEGORIES: dict[str, Category] = {c.key: c for c in (
    Category("food", "Food options nearby", "Food", ("restaurants_1km", "restaurants_500m"),
             _ge("restaurants_1km", 28), _food_fact, "at least 28 restaurants and cafés mapped within 1 km"),
    Category("parks", "Parks and green spaces nearby", "Parks", ("parks_1km", "parks_2km", "nearest_park_m"),
             _ge("parks_1km", 12), _parks_fact, "at least 12 parks and gardens mapped within 1 km"),
    Category("essentials", "Everyday essentials nearby", "Grocery and pharmacy", ("supermarkets_1km", "pharmacies_1km"),
             lambda v: _ge("supermarkets_1km", 9)(v) and _ge("pharmacies_1km", 5)(v), _essentials_fact,
             "at least 9 grocery stores and 5 pharmacies mapped within 1 km"),
    Category("metro", "Metro nearby", "Metro", ("nearest_metro_station_m", "metro_stations_1km"),
             lambda v: v.get("nearest_metro_station_m") is not None and v["nearest_metro_station_m"] <= 1000,
             _metro_fact, "a mapped metro station within 1 km in a straight line"),
    Category("bus", "Bus stops nearby", "Bus", ("bus_stops_500m",),
             _ge("bus_stops_500m", 5), _bus_fact, "at least 5 bus stops mapped within 500 m"),
    Category("healthcare", "Healthcare facilities nearby", "Healthcare",
             ("hospitals_2km", "nearest_hospital_m", "clinics_1km", "pharmacies_1km"),
             _ge("hospitals_2km", 27), _health_fact, "at least 27 hospitals mapped within 2 km"),
    Category("education", "Schools and colleges nearby", "Education", ("schools_2km", "colleges_2km"),
             lambda v: _ge("schools_2km", 28)(v) and _ge("colleges_2km", 7)(v), _education_fact,
             "at least 28 schools and 7 colleges mapped within 2 km"),
    Category("gyms", "Gyms nearby", "Gyms", ("gyms_1km",),
             _ge("gyms_1km", 3), _gym_fact, "at least 3 gyms mapped within 1 km"),
)}

# Which measured facts appear first for each household. Ordering only: a
# profile never adds, removes or changes a fact.
PROFILE_ORDER: dict[str, tuple[str, ...]] = {
    "student": ("education", "food", "metro", "bus", "gyms", "essentials", "parks", "healthcare"),
    "professional": ("metro", "bus", "food", "gyms", "essentials", "parks", "healthcare", "education"),
    "couple": ("food", "parks", "essentials", "metro", "bus", "gyms", "healthcare", "education"),
    "family": ("education", "healthcare", "parks", "essentials", "metro", "bus", "food", "gyms"),
    "": ("food", "parks", "essentials", "metro", "bus", "healthcare", "education", "gyms"),
}
PROFILE_ORDER["young professional"] = PROFILE_ORDER["professional"]

# Amenity priorities a user can choose, and the features their fit is the mean percentile of.
AMENITY_PRIORITIES: dict[str, tuple[str, ...]] = {
    "food": ("restaurants_1km",),
    "parks": ("parks_1km",),
    "essentials": ("supermarkets_1km", "pharmacies_1km"),
}
AMENITY_PRIORITY_NOUN = {"food": "food options", "parks": "parks and green spaces",
                         "essentials": "everyday essentials (grocery stores and pharmacies)"}
# Distances: a smaller value is better, so their percentile is inverted.
_LOWER_IS_BETTER = {f.name for f in ACCESS_FEATURES.values() if not f.higher_is_better}


# ---------------------------------------------------------------------------
# The index
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Highlight:
    category: str
    label: str | None   # the consumer label when earned, else None
    fact: str

    def as_dict(self) -> dict[str, Any]:
        return {"category": self.category, "label": self.label, "fact": self.fact}


@dataclass
class AmenityIndex:
    """Measured amenity values of every scored locality, keyed by locality name."""

    values: dict[str, Values]
    as_of: str | None = None
    _sorted: dict[str, list[float]] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        for feature in ACCESS_FEATURES:
            self._sorted[feature] = sorted(v[feature] for v in self.values.values() if v.get(feature) is not None)

    # -- coverage ---------------------------------------------------------
    def measured(self, name: str) -> bool:
        v = self.values.get(name) or {}
        return any(v.get(f) is not None for f in ACCESS_FEATURES)

    def get(self, name: str) -> Values:
        return self.values.get(name) or {}

    @property
    def measured_count(self) -> int:
        return sum(1 for n in self.values if self.measured(n))

    # -- percentiles and fits ----------------------------------------------
    def percentile(self, feature: str, value: float) -> float:
        """Mid-rank percentile (0-100) of a value among measured localities; distances inverted."""
        data = self._sorted.get(feature) or []
        if not data:
            return 50.0
        below = sum(1 for x in data if x < value)
        equal = sum(1 for x in data if x == value)
        pct = 100.0 * (below + 0.5 * equal) / len(data)
        return 100.0 - pct if feature in _LOWER_IS_BETTER else pct

    def priority_fit(self, priority: str, name: str) -> float | None:
        """Mean percentile of the priority's features; None when none is measured (engine uses neutral)."""
        v = self.get(name)
        pcts = [self.percentile(f, v[f]) for f in AMENITY_PRIORITIES[priority] if v.get(f) is not None]
        return round(sum(pcts) / len(pcts), 2) if pcts else None

    # -- labels, facts, highlights -------------------------------------------
    def labels(self, name: str) -> list[str]:
        """Category keys whose label this locality earns (empty when unmeasured)."""
        v = self.get(name)
        return [c.key for c in CATEGORIES.values() if c.earned(v)]

    def facts(self, name: str, lifestyle: str = "") -> list[dict[str, Any]]:
        """Every category with its neutral title, the measured sentence (or None) and the label if earned."""
        v = self.get(name)
        out = []
        for key in PROFILE_ORDER.get(lifestyle, PROFILE_ORDER[""]):
            c = CATEGORIES[key]
            fact = c.fact(v, lifestyle)
            out.append({"category": key, "title": c.title, "fact": fact, "measured": fact is not None,
                        "label": c.label if c.earned(v) else None})
        return out

    def highlights(self, name: str, lifestyle: str = "", priorities: tuple[str, ...] | list[str] = (),
                   limit: int = 3) -> list[Highlight]:
        """Up to ``limit`` measured highlights: earned labels first (chosen priorities, then the
        household's order), then positive measured facts. Empty when the locality is unmeasured."""
        if not self.measured(name):
            return []
        v = self.get(name)
        order = list(dict.fromkeys([p for p in priorities if p in CATEGORIES]
                                   + list(PROFILE_ORDER.get(lifestyle, PROFILE_ORDER[""]))))
        earned = [k for k in order if CATEGORIES[k].earned(v)]
        out = [Highlight(k, CATEGORIES[k].label, CATEGORIES[k].fact(v, lifestyle) or "") for k in earned]
        if len(out) < 2:
            for k in order:
                if k in earned or not _positive(k, v):
                    continue
                out.append(Highlight(k, None, CATEGORIES[k].fact(v, lifestyle) or ""))
                if len(out) >= 2:
                    break
        return out[:limit]


# The counts each fact sentence is about (a fact is positive only if one of these is above 0).
_FACT_COUNTS = {"food": ("restaurants_1km",), "parks": ("parks_1km",),
                "essentials": ("supermarkets_1km", "pharmacies_1km"), "bus": ("bus_stops_500m",),
                "healthcare": ("hospitals_2km",), "education": ("schools_2km", "colleges_2km"), "gyms": ("gyms_1km",)}


def _positive(key: str, v: Values) -> bool:
    """A non-earned fact still worth showing: what the sentence counts is above 0 (a metro: within 2 km)."""
    if key == "metro":
        d = v.get("nearest_metro_station_m")
        return d is not None and d <= 2000
    return any((v.get(f) or 0) > 0 for f in _FACT_COUNTS[key])


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

_SCORED_SQL = """
SELECT l.locality_id::text, l.name
FROM core.locality l
JOIN feature_store.locality_feature f ON f.locality_id = l.locality_id AND f.feature_name = 'final_score'
"""


def load_index(conn) -> AmenityIndex:
    """Measured accessibility values of every scored locality (one read; no caching of values)."""
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(_SCORED_SQL).fetchall()
    ids = {r["locality_id"]: r["name"] for r in rows}
    status = access.fetch_values(conn, list(ids), list(ACCESS_FEATURES))
    values: dict[str, Values] = {}
    as_of = None
    for lid, name in ids.items():
        per = status.get(lid, {})
        v: Values = {}
        for feature in ACCESS_FEATURES:
            row = per.get(feature)
            measured = bool(row and row["status"] in ("ok", "zero_in_source") and row["feature_value"] is not None)
            v[feature] = float(row["feature_value"]) if measured else None
            if measured:
                stamp = row.get("source_snapshot_at") or row.get("computed_at")
                if stamp is not None:
                    day = stamp.date().isoformat()
                    as_of = max(as_of, day) if as_of else day
        values[name] = v
    return AmenityIndex(values=values, as_of=as_of)


def label_summary(index: AmenityIndex) -> dict[str, dict[str, Any]]:
    """How many measured localities earn each label (for documentation and tests)."""
    measured = [n for n in index.values if index.measured(n)]
    return {key: {"label": c.label, "rule": c.rule,
                  "earned": sum(1 for n in measured if c.earned(index.get(n))),
                  "measured": sum(1 for n in measured if any(index.get(n).get(f) is not None for f in c.features))}
            for key, c in CATEGORIES.items()}
