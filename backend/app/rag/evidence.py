"""Evidence model and context assembly.

Every fact NivBot may state is an ``Evidence`` item with a stable id ([E1],
[K1], ...), a source table or document, and a pre-formatted display value.
Answers cite these ids. The validator checks that every number in an answer
can be traced back to an evidence item.

Comparisons and explanations (differences, score contributions, which
locality is cheaper) are computed here in code and added as ``derived``
evidence, so the language model never has to do arithmetic.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from backend.app.rag.security import safe_display
from backend.app.services import rent_data

FINAL_SCORE_WEIGHTS = {  # generate_overall_scores.py
    "rent_score": 0.30,
    "inventory_score": 0.20,
    "density_score": 0.20,
    "student_score": 0.15,
    "family_score": 0.15,
}
# generate_lifestyle_scores.py: student = 0.70 rent + 0.30 inventory; family = inventory.
STUDENT_SCORE_WEIGHTS = {"rent_score": 0.70, "inventory_score": 0.30}

LOW_SAMPLE_LISTINGS = 5  # same threshold the recommendation engine applies

FEATURE_META: dict[str, tuple[str, str, str]] = {
    # field: (group, label, unit)
    "avg_rent": ("rent", "average asking rent", "inr_month"),
    "min_rent": ("rent", "lowest asking rent", "inr_month"),
    "max_rent": ("rent", "highest asking rent", "inr_month"),
    "listing_count": ("availability", "rental listings", "count"),
    "property_count": ("activity", "listed properties", "count"),
    "rent_score": ("rent", "rent score (affordability, 100 = cheapest)", "score"),
    "inventory_score": ("availability", "inventory score (listing availability)", "score"),
    "density_score": ("activity", "density score (rental activity, not crowding)", "score"),
    "student_score": ("score", "student score", "score"),
    "family_score": ("score", "family score", "score"),
    "final_score": ("score", "final score (platform composite)", "score"),
}

LISTING_STAT_META: dict[str, tuple[str, str, str]] = {
    "median_rent": ("rent", "median asking rent", "inr_month"),
    "median_rent_per_sqft": ("rent_per_sqft", "median rent per sq ft", "inr_sqft"),
    "median_area_sqft": ("home_mix", "median home size", "sqft"),
    "typical_bhk": ("home_mix", "most common size", "bhk"),
    "furnished_pct": ("home_mix", "furnished share", "pct"),
    "semi_furnished_pct": ("home_mix", "semi-furnished share", "pct"),
    "unfurnished_pct": ("home_mix", "unfurnished share", "pct"),
    "common_property_type": ("home_mix", "most common property type", "text"),
}

# Which fields each requested attribute pulls into the context.
GROUP_FIELDS: dict[str, list[str]] = {
    "rent": ["avg_rent", "median_rent", "min_rent", "max_rent", "listing_count", "rent_score"],
    "availability": ["listing_count", "inventory_score"],
    "activity": ["density_score", "property_count"],
    "score": ["final_score", "final_rank", "rent_score", "inventory_score", "density_score", "student_score", "family_score"],
    "rent_per_sqft": ["median_rent_per_sqft", "listing_count"],
    "home_mix": ["typical_bhk", "common_property_type", "furnished_pct", "semi_furnished_pct", "unfurnished_pct", "median_area_sqft"],
}
OVERVIEW_FIELDS = ["avg_rent", "median_rent", "listing_count", "final_score", "final_rank",
                   "inventory_score", "density_score", "median_rent_per_sqft", "typical_bhk", "common_property_type"]
COMPARISON_DEFAULT_FIELDS = ["avg_rent", "median_rent", "listing_count", "final_score", "final_rank",
                             "inventory_score", "density_score", "median_rent_per_sqft"]


def fmt(value: Any, unit: str) -> str:
    if value is None:
        return "not available"
    if unit == "inr_month":
        return f"₹{value:,.0f}/month"
    if unit == "inr":
        return f"₹{value:,.0f}"
    if unit == "inr_sqft":
        return f"₹{value:,.1f}/sq ft"
    if unit == "score":
        return f"{value:.1f}/100"
    if unit == "count":
        return f"{value:,.0f}"
    if unit == "pct":
        return f"{value:.0f}%"
    if unit == "sqft":
        return f"{value:,.0f} sq ft"
    if unit == "bhk":
        return f"{value:.0f} BHK"
    if unit == "rank":
        return f"#{value:.0f}"
    return safe_display(str(value).title() if unit == "text" else str(value))


def _date(value: Any) -> str | None:
    if isinstance(value, datetime):
        return value.date().isoformat()
    return str(value) if value else None


def _is_access_distance(field_name: str) -> bool:
    from backend.app.rag.access import ACCESS_FEATURES  # access imports this module

    feature = ACCESS_FEATURES.get(field_name)
    return feature is not None and feature.unit == "m"


@dataclass
class Evidence:
    id: str
    kind: str  # feature | listing_stat | city_stat | engine | derived | knowledge | unavailable | constraint
    group: str
    locality: str | None
    field: str
    label: str
    value: Any
    display: str
    source: str
    as_of: str | None = None
    note: str | None = None
    # (relation, winner, loser) for code-computed comparisons; used by the
    # validator to catch answers that flip a comparison.
    relation: tuple[str, str, str] | None = None
    # Claim topic (validation.CLAIM_TOPICS) this value is evidence for, e.g.
    # "metro" for a metro-distance feature; lets the validator accept
    # cited sentences about that topic.
    topic: str | None = None

    def prompt_line(self) -> str:
        who = f"{self.locality} | " if self.locality else ""
        extra = f" ({self.note})" if self.note else ""
        when = f" @{self.as_of}" if self.as_of else ""
        if self.kind == "knowledge":
            return f"[{self.id}] {self.label}: {self.display}"
        display = self.display
        if self.kind == "feature" and _is_access_distance(self.field):
            # Put the qualifier on the value the model copies, not only in the note.
            display += " (straight-line)"
        return f"[{self.id}] {who}{self.label} = {display}{extra} | src: {self.source}{when}"

    def source_label(self) -> str:
        """Plain-language provenance for the UI; internal table names stay server-side."""
        if self.kind == "knowledge":
            return "NIVAAS methodology notes"
        if self.kind == "engine" or self.source.startswith("recommendation_engine"):
            return "NIVAAS recommendation engine"
        if self.kind == "derived":
            return "Calculated from the cited figures"
        if "OpenStreetMap" in self.source:
            return "OpenStreetMap, mapped places"
        if self.kind == "city_stat":
            if self.group == "freshness":
                return "Load dates in the NIVAAS database"
            return f"NIVAAS listing sample, all localities, {rent_data.DATASET_PUBLISHED} data"
        return f"NIVAAS listing sample, {rent_data.DATASET_PUBLISHED} data"

    def public(self, with_label: bool = False) -> dict[str, Any]:
        """The evidence item as data. ``with_label`` adds the display label for API
        responses; the LLM prompt context leaves it out."""
        d = asdict(self)
        d.pop("relation", None)
        if with_label:
            d["source_label"] = self.source_label()
        if isinstance(d["value"], float):
            d["value"] = round(d["value"], 2)
        if self.kind == "knowledge":
            d["display"] = d["display"][:280]
        return d


class EvidenceSet:
    def __init__(self, max_items: int = 40):
        self.items: list[Evidence] = []
        self.max_items = max_items
        self._n_e = 0
        self._n_k = 0
        self._keys: set[tuple] = set()

    def add(self, kind: str, group: str, locality: str | None, field: str, label: str,
            value: Any, display: str, source: str, as_of: str | None = None,
            note: str | None = None, relation: tuple[str, str, str] | None = None,
            topic: str | None = None) -> Evidence | None:
        key = (kind, locality, field)
        if key in self._keys or len(self.items) >= self.max_items:
            return None
        self._keys.add(key)
        if kind == "knowledge":
            self._n_k += 1
            eid = f"K{self._n_k}"
        else:
            self._n_e += 1
            eid = f"E{self._n_e}"
        ev = Evidence(eid, kind, group, safe_display(locality) if locality else None, field,
                      label, value, display, source, as_of, note, relation, topic)
        self.items.append(ev)
        return ev

    def get(self, eid: str) -> Evidence | None:
        return next((e for e in self.items if e.id == eid), None)

    def find(self, locality: str | None, field: str) -> Evidence | None:
        return next((e for e in self.items if e.locality == locality and e.field == field), None)

    def of_kind(self, *kinds: str) -> list[Evidence]:
        return [e for e in self.items if e.kind in kinds]

    @property
    def ids(self) -> set[str]:
        return {e.id for e in self.items}

    def __len__(self) -> int:
        return len(self.items)

    def render(self, fmt_name: str = "compact") -> str:
        if fmt_name == "json":
            return json.dumps([e.public() for e in self.items], ensure_ascii=False, default=str, indent=1)
        return "\n".join(e.prompt_line() for e in self.items)


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------

FEATURE_SOURCE = "feature_store.locality_feature"
LISTING_SOURCE = "core.listing + core.property (live aggregate)"
ENGINE_SOURCE = "recommendation_engine (recommendation_service.py)"


def add_profile(ev: EvidenceSet, profile, listing_stats: dict[str, Any] | None, fields: list[str]) -> None:
    name = profile.name
    as_of = _date(profile.features_computed_at)
    stats = listing_stats or {}
    listing_count = profile.features.get("listing_count")
    for f in fields:
        if f in FEATURE_META:
            group, label, unit = FEATURE_META[f]
            value = profile.features.get(f)
            if value is None:
                continue
            note = None
            if f == "listing_count" and value < LOW_SAMPLE_LISTINGS:
                note = f"small sample: fewer than {LOW_SAMPLE_LISTINGS} listings, averages are indicative only"
            ev.add("feature", group, name, f, label, value, fmt(value, unit), FEATURE_SOURCE, as_of, note)
        elif f == "final_rank" and profile.final_rank:
            ev.add("feature", "score", name, "final_rank", "city-wide rank by final score",
                   profile.final_rank, f"#{profile.final_rank} of {profile.localities_ranked}",
                   FEATURE_SOURCE + " (RANK over final_score)", as_of)
        elif f in LISTING_STAT_META:
            group, label, unit = LISTING_STAT_META[f]
            value = stats.get(f)
            if value is None:
                continue
            note = None
            if f == "median_rent_per_sqft":
                note = f"from {stats.get('listings_with_area', 0):.0f} listings with floor area"
            # No as_of: the listings' only timestamp is their import, not the date of the rents.
            ev.add("listing_stat", group, name, f, label, value, fmt(value, unit), LISTING_SOURCE, None, note)
    if listing_count is not None and not ev.find(name, "listing_count") and listing_count < LOW_SAMPLE_LISTINGS:
        ev.add("feature", "availability", name, "listing_count", "rental listings", listing_count,
               fmt(listing_count, "count"), FEATURE_SOURCE, as_of,
               f"small sample: fewer than {LOW_SAMPLE_LISTINGS} listings, averages are indicative only")


def fields_for(attributes: list[str], default: list[str]) -> list[str]:
    if not attributes:
        return list(default)
    out: list[str] = []
    for a in attributes:
        for f in GROUP_FIELDS.get(a, []):
            if f not in out:
                out.append(f)
    return out


def add_comparison_facts(ev: EvidenceSet, profiles: list, stats: dict[str, dict], attributes: list[str]) -> None:
    """Pairwise derived facts for the first two localities (computed in code)."""
    if len(profiles) < 2:
        return
    a, b = profiles[0], profiles[1]
    groups = set(attributes) or {"rent", "availability", "score"}
    fa, fb = a.features, b.features

    if "rent" in groups and fa.get("avg_rent") and fb.get("avg_rent"):
        cheap, dear = (a, b) if fa["avg_rent"] <= fb["avg_rent"] else (b, a)
        diff = dear.features["avg_rent"] - cheap.features["avg_rent"]
        pct = diff / dear.features["avg_rent"] * 100 if dear.features["avg_rent"] else 0
        if diff < 1:
            disp = f"{a.name} and {b.name} have the same average asking rent"
        else:
            disp = (f"{cheap.name} is cheaper on average by ₹{diff:,.0f}/month "
                    f"({pct:.0f}% below {dear.name})")
        ev.add("derived", "rent", None, "rent_gap", "average rent comparison", diff, disp,
               "computed from avg_rent", relation=("rent", cheap.name, dear.name) if diff >= 1 else None)
    if groups & {"availability", "rent", "score"} and fa.get("listing_count") is not None and fb.get("listing_count") is not None:
        more, fewer = (a, b) if fa["listing_count"] >= fb["listing_count"] else (b, a)
        disp = (f"{more.name} has more listings ({more.features['listing_count']:.0f} vs "
                f"{fewer.features['listing_count']:.0f})") if fa["listing_count"] != fb["listing_count"] \
            else f"both have {fa['listing_count']:.0f} listings"
        ev.add("derived", "availability", None, "listing_gap", "listing availability comparison",
               abs(fa["listing_count"] - fb["listing_count"]), disp, "computed from listing_count",
               relation=("listings", more.name, fewer.name) if fa["listing_count"] != fb["listing_count"] else None)
    if groups & {"score", "rent", "availability"} and fa.get("final_score") is not None and fb.get("final_score") is not None:
        hi, lo = (a, b) if fa["final_score"] >= fb["final_score"] else (b, a)
        disp = (f"{hi.name} ranks higher on final score ({hi.features['final_score']:.1f} vs "
                f"{lo.features['final_score']:.1f}; city rank #{hi.final_rank} vs #{lo.final_rank})")
        ev.add("derived", "score", None, "final_score_gap", "final score comparison",
               hi.features["final_score"] - lo.features["final_score"], disp, "computed from final_score",
               relation=("score", hi.name, lo.name) if fa["final_score"] != fb["final_score"] else None)
    if "activity" in groups and fa.get("density_score") is not None and fb.get("density_score") is not None:
        hi, lo = (a, b) if fa["density_score"] >= fb["density_score"] else (b, a)
        disp = (f"{hi.name} has more rental activity ({hi.features['density_score']:.1f} vs "
                f"{lo.features['density_score']:.1f} density score; this counts listed properties, not crowds)")
        ev.add("derived", "activity", None, "density_gap", "rental activity comparison",
               hi.features["density_score"] - lo.features["density_score"], disp, "computed from density_score")
    if "rent_per_sqft" in groups:
        sa, sb = stats.get(a.locality_id, {}), stats.get(b.locality_id, {})
        if sa.get("median_rent_per_sqft") and sb.get("median_rent_per_sqft"):
            lo_, hi_ = (a, b) if sa["median_rent_per_sqft"] <= sb["median_rent_per_sqft"] else (b, a)
            ev.add("derived", "rent_per_sqft", None, "rent_per_sqft_gap", "rent per sq ft comparison", None,
                   f"{lo_.name} is cheaper per square foot", "computed from median_rent_per_sqft")


def add_budget_fit(ev: EvidenceSet, profiles: list, budget_min: float | None, budget_max: float | None) -> None:
    if budget_max is None and budget_min is None:
        return
    for p in profiles:
        rent = p.features.get("avg_rent")
        if rent is None:
            continue
        lo, hi = budget_min or 0, budget_max or float("inf")
        inside = lo <= rent <= hi
        bound = f"₹{hi:,.0f}" if budget_max else f"from ₹{lo:,.0f}"
        where = "within" if inside else ("above" if rent > hi else "below")
        disp = f"average rent {fmt(rent, 'inr_month')} is {where} the budget ({bound})"
        ev.add("derived", "rent", p.name, "budget_fit", "budget check", 1.0 if inside else 0.0, disp,
               "computed from avg_rent and the stated budget")


def add_score_contributions(ev: EvidenceSet, profiles: list) -> None:
    """Explain final_score as weight x component, per locality (code-computed)."""
    if len(profiles) == 1:
        p = profiles[0]
        parts = []
        for comp, w in FINAL_SCORE_WEIGHTS.items():
            v = p.features.get(comp)
            if v is not None:
                parts.append(f"{comp} {v:.1f} × {w:.2f} = {v * w:.1f}")
        ev.add("derived", "score", p.name, "final_score_breakdown", "final score breakdown", p.features.get("final_score"),
               "; ".join(parts) + f" → final score {p.features.get('final_score', 0):.1f}",
               "computed with generate_overall_scores.py weights")
        return
    a, b = profiles[0], profiles[1]
    gaps = []
    for comp, w in FINAL_SCORE_WEIGHTS.items():
        va, vb = a.features.get(comp), b.features.get(comp)
        if va is None or vb is None:
            continue
        ca, cb = va * w, vb * w
        gaps.append((ca - cb, comp, w, va, vb, ca, cb))
        ev.add("derived", "score", None, f"contribution_{comp}", f"{comp} contribution (weight {w:.2f})", ca - cb,
               f"{a.name} {va:.1f} × {w:.2f} = {ca:.1f} vs {b.name} {vb:.1f} × {w:.2f} = {cb:.1f} (gap {ca - cb:+.1f})",
               "computed with generate_overall_scores.py weights")
    if gaps:
        top = max(gaps, key=lambda g: abs(g[0]))
        leader = a.name if top[0] > 0 else b.name
        ev.add("derived", "score", None, "largest_driver", "largest driver of the score gap", top[0],
               f"{top[1]} contributes most to the gap, in {leader}'s favour ({abs(top[0]):.1f} points)",
               "computed with generate_overall_scores.py weights")
    add_family_score_note(ev, profiles[:2])


# Stored locality scores behind each engine lifestyle profile (recommendation_service.lifestyle_fit).
LIFESTYLE_FIELDS: dict[str, list[str]] = {
    "family": ["family_score"],
    "student": ["student_score"],
    "couple": ["family_score", "density_score"],
    "young professional": ["density_score", "inventory_score"],
}


def add_lifestyle_comparison(ev: EvidenceSet, profiles: list, lifestyle: str, fields: list[str]) -> None:
    """Which locality is higher on each stored score behind a lifestyle (computed in code)."""
    for f in fields:
        vals = [(p.name, p.features.get(f)) for p in profiles if p.features.get(f) is not None]
        if len(vals) < 2:
            continue
        group, label, _unit = FEATURE_META[f]
        ordered = sorted(vals, key=lambda x: -x[1])
        if ordered[0][1] == ordered[-1][1]:
            text = f"{' and '.join(n for n, _ in ordered)} have the same {label} ({ordered[0][1]:.1f})"
            relation = None
        else:
            text = f"{ordered[0][0]} has the highest {label}: " + ", ".join(f"{n} {v:.1f}" for n, v in ordered)
            relation = (f"lifestyle:{f}", ordered[0][0], ordered[-1][0])
        ev.add("derived", group, None, f"{f}_lifestyle_gap", f"{label} comparison ({lifestyle})",
               ordered[0][1] - ordered[-1][1], text, f"computed from {f}", relation=relation)
    if "family_score" in fields:
        add_family_score_note(ev, profiles)


def add_family_score_note(ev: EvidenceSet, profiles: list) -> None:
    """State that family_score duplicates inventory_score when the data shows it."""
    pairs = [(p.features.get("family_score"), p.features.get("inventory_score")) for p in profiles]
    if not pairs or any(f is None or i is None or abs(f - i) > 1e-6 for f, i in pairs):
        return
    w = FINAL_SCORE_WEIGHTS
    inv_direct = w["inventory_score"] + w["family_score"]
    inv_student = w["student_score"] * 0.3
    rent_student = w["student_score"] * 0.7
    ev.add("derived", "score", None, "family_equals_inventory", "family score note", None,
           f"family_score is currently a copy of inventory_score (generate_lifestyle_scores.py), so listing "
           f"availability carries {inv_direct:.2f} of the final-score weight directly and {inv_student:.3f} "
           f"through the student score ({inv_direct + inv_student:.3f} in total), against "
           f"{w['rent_score'] + rent_student:.3f} for rent",
           "computed from generate_overall_scores.py and generate_lifestyle_scores.py")


def add_city_context(ev: EvidenceSet, city: dict[str, Any], include_median: bool = True) -> None:
    as_of = _date(city.get("features_computed_at"))
    if city.get("localities_tracked"):
        ev.add("city_stat", "city", None, "localities_tracked", "localities with rental features",
               city["localities_tracked"], fmt(city["localities_tracked"], "count"), FEATURE_SOURCE, as_of)
    if include_median and city.get("median_locality_avg_rent"):
        ev.add("city_stat", "city", None, "median_locality_avg_rent", "median of locality average rents",
               city["median_locality_avg_rent"], fmt(city["median_locality_avg_rent"], "inr_month"), FEATURE_SOURCE, as_of)


def add_city_rent(ev: EvidenceSet, s: dict[str, Any]) -> None:
    """City-wide asking-rent statistics over every listing in the sample."""
    if not s.get("listings"):
        return
    src = "core.listing (monthly asking rent)"
    n, locs = int(s["listings"]), int(s.get("localities") or 0)
    ev.add("city_stat", "city_rent", None, "city_rent_sample", "listings in the sample", n,
           f"{n:,} listings across {locs:,} localities", src)
    for field, label in (("median_rent", "median asking rent"), ("mean_rent", "average asking rent"),
                         ("min_rent", "lowest asking rent"), ("max_rent", "highest asking rent")):
        if s.get(field) is not None:
            ev.add("city_stat", "city_rent", None, f"city_{field}", label, s[field], fmt(s[field], "inr_month"),
                   src, topic="rent")


def add_rent_period(ev: EvidenceSet) -> None:
    """How old the rents are, as citable evidence. Call it last: it is added even when the set is full,
    because an answer that quotes rents must be able to say they are historical."""
    if not any("₹" in e.display for e in ev.items):
        return
    ev.max_items = max(ev.max_items, len(ev.items) + 1)
    ev.add("constraint", "rent", None, "rent_period", "age of the rent data", None, rent_data.HISTORICAL_RENTS,
           "core.listing", note=f"{rent_data.SOURCE}, imported into NIVAAS in {rent_data.IMPORTED}")


def _day(iso: str | None) -> str | None:
    if not iso:
        return None
    from datetime import datetime

    d = datetime.fromisoformat(iso)
    return f"{d.day} {d.strftime('%b %Y')}"


def add_freshness(ev: EvidenceSet, rows: list[dict[str, Any]]) -> None:
    """Load timestamps per data source (services/data_freshness.py), as citable evidence."""
    for r in rows:
        if r["source"] == "pipeline_runs" or r["status"] != "available":
            continue
        start, end, last = _day(r["period_start"]), _day(r["period_end"]), _day(r["last_refreshed_at"])
        when = (f"collected {start}" if start == end else f"collected {start} to {end}") if start else None
        if r["source"] == "rental_listings":
            text = (f"{r['record_count']:,} historical asking-rent listings from a dataset published in "
                    f"{r['dataset_published']} ({r['dataset_source']}), imported {_day(r['imported_at'])}; "
                    "not current market prices")
        elif r["source"] == "platform_scores":
            text = f"{r['record_count']:,} locality scores, last calculated {last}"
        elif r["source"] == "locality_features":
            text = f"{r['record_count']:,} feature values, computed between {start} and {end}"
        else:
            text = f"{r['record_count']:,} records, " + (when or f"last loaded {last}")
        ev.add("city_stat", "freshness", None, f"freshness:{r['source']}", r["label"], r["record_count"],
               text, "load timestamps in the NIVAAS database",
               note=f"refreshed {r['refresh_mode']}ly, not on a schedule")


def add_unavailable(ev: EvidenceSet, attribute: str, localities: list[str] | None = None) -> None:
    who = f" for {', '.join(localities)}" if localities else ""
    ev.add("unavailable", "unavailable", None, f"unavailable:{attribute}", f"{attribute} data",
           None, f"NIVAAS has no locality-level {attribute} data{who}", "data coverage audit (knowledge: data_coverage)")


# "Source:" lines in the knowledge notes name code files for maintainers. Lines
# that only point at code are dropped from user-facing evidence; the others
# (e.g. "computed live from core.listing") keep their content without the label.
_CODE_SOURCE_LINE = re.compile(r"^Source:.*(?:\.py\b|backend/).*$", re.MULTILINE)


def knowledge_text(raw: str) -> str:
    text = _CODE_SOURCE_LINE.sub("", raw)
    text = re.sub(r"^Source:\s*", "", text, flags=re.MULTILINE)
    return re.sub(r"\s+", " ", text).strip()


def add_knowledge(ev: EvidenceSet, hits) -> None:
    for hit in hits:
        text = knowledge_text(hit.chunk.text)
        ev.add("knowledge", "methodology", None, hit.chunk.chunk_id, f"{hit.chunk.title} ({hit.chunk.chunk_id})",
               None, text[:1200], f"knowledge/{hit.chunk.doc}.md")


def add_engine_results(ev: EvidenceSet, items: list, inputs_display: str, limit: int,
                       not_considered: list[str] | None = None, explain: int = 1, first_rank: int = 1) -> None:
    """Engine order, the score breakdown of the first ``explain`` results, and what the engine ignores.

    ``first_rank`` numbers a later page of the same order ("show me something else")."""
    ev.add("constraint", "engine", None, "engine_inputs", "recommendation engine inputs", None,
           inputs_display, ENGINE_SOURCE)
    for rank, item in enumerate(items[:limit], start=first_rank):
        note = None
        if item.listing_count < LOW_SAMPLE_LISTINGS:
            note = f"small sample: {item.listing_count} listings, fewer than {LOW_SAMPLE_LISTINGS}"
        ev.add("engine", "engine", item.locality, "engine_rank", f"engine rank #{rank}", float(rank),
               f"#{rank} {item.locality}: match score {item.final_score:.1f}, average rent "
               f"{fmt(item.avg_rent, 'inr_month')}, {item.listing_count} listings",
               # The legacy highlight tags ("Student Friendly", "Active Area", ...) are not
               # evidence-backed descriptions of a locality, so NivBot does not repeat them.
               ENGINE_SOURCE, None, note)
    for item in items[:min(explain, limit)]:
        # The engine's own one-sentence reason (v3), built from the same inputs as its score.
        if getattr(item, "explanation", None):
            ev.add("engine", "engine", item.locality, "engine_explanation", "why the engine matched it",
                   None, item.explanation.rstrip("."), ENGINE_SOURCE)
        if item.score_components:
            ev.add("engine", "engine", item.locality, "engine_breakdown", "match score breakdown",
                   item.final_score, engine_breakdown(item), ENGINE_SOURCE)
    if not_considered:
        ev.add("constraint", "engine", None, "engine_not_considered", "not used by the recommendation engine",
               None, "; ".join(not_considered), ENGINE_SOURCE)


def add_exclusions(ev: EvidenceSet, excluded: list[str]) -> None:
    """Localities the user excluded; the engine's order of the rest is unchanged."""
    if excluded:
        ev.add("constraint", "engine", None, "engine_exclusions", "localities excluded by the user", len(excluded),
               "left out at your request: " + ", ".join(safe_display(n) for n in excluded)
               + "; the order of the others is unchanged", ENGINE_SOURCE)


def add_unresolved(ev: EvidenceSet, unresolved: list[tuple[str, str]], work_groups: list[str],
                   lifestyles: list[str]) -> None:
    """Constraints the user stated that NIVAAS could not map: stated, never silently dropped."""
    for kind, phrase in unresolved:
        if kind == "work area":
            display = (f"\"{safe_display(phrase.title())}\" is not a NIVAAS work-area group or a scored locality, so "
                       f"the work-area bonus was not applied; the work-area groups are {', '.join(work_groups)}")
        else:
            display = (f"NIVAAS has no \"{safe_display(phrase)}\" profile, so it was not applied; the engine's "
                       f"lifestyle profiles are {', '.join(lifestyles)}")
        ev.add("constraint", "engine", None, f"unresolved:{kind}", f"{kind} not applied", phrase, display,
               ENGINE_SOURCE)


def add_bhk_counts(ev: EvidenceSet, bhk: int, names_ids: list[tuple[str, str]],
                   counts: dict[str, dict[str, int]]) -> None:
    """Listings of the requested BHK per locality, from the listing sample (evidence only)."""
    for name, lid in names_ids:
        c = counts.get(lid)
        if not c or not c["listings"]:
            ev.add("listing_stat", "availability", name, "bhk_listings", f"{bhk} BHK listings", None,
                   f"{safe_display(name)} has no listings in the NIVAAS sample", LISTING_SOURCE)
            continue
        n, total, known = c["matching"], c["listings"], c["with_bhk"]
        display = f"{n} of {total} listing{'' if total == 1 else 's'} {'is' if n == 1 else 'are'} {bhk} BHK"
        if known < total:
            display += f" ({total - known} listing{'' if total - known == 1 else 's'} give no BHK)"
        note = None
        if total < LOW_SAMPLE_LISTINGS:
            note = f"small sample: {total} listing{'' if total == 1 else 's'}"
        ev.add("listing_stat", "availability", name, "bhk_listings", f"{bhk} BHK listings", n, display,
               LISTING_SOURCE, note=note)


def add_engine_coverage(ev: EvidenceSet, coverage: dict[str, int], shown: int, start: int = 0) -> None:
    """How many localities the engine scored, how many are shown, and how many it skipped as low-sample."""
    total, skipped = coverage.get("candidates", 0), coverage.get("skipped_low_sample", 0)
    if not total and not skipped:
        return
    parts = [f"{total} {'locality fits' if total == 1 else 'localities fit'} these inputs"]
    if start and shown:
        parts.append(f"showing matches {start + 1} to {start + shown}")
    elif start:
        parts.append(f"none left after the {start} already shown")
    elif total > shown:
        parts.append(f"showing the top {shown}")
    if skipped:
        parts.append(f"{skipped} more {'has' if skipped == 1 else 'have'} an average rent in the budget but fewer "
                     f"than {LOW_SAMPLE_LISTINGS} listings, which the engine skips for budgets under ₹60,000")
    ev.add("constraint", "engine", None, "engine_coverage", "recommendation engine coverage", total,
           "; ".join(parts), ENGINE_SOURCE)


RENT_FILTER_SHOW = 25        # reliable rows listed in full up to this many
RENT_FILTER_SHOW_SMALL = 60  # low-sample rows listed when the user asks for them


def add_rent_filter(ev: EvidenceSet, rows: list[dict], low: float | None, high: float | None,
                    include_small: bool) -> list[str]:
    """Every scored locality whose average rent is in the range, split by sample size.

    Returns the names listed in the answer, in order."""
    reliable = [r for r in rows if r["listing_count"] >= LOW_SAMPLE_LISTINGS]
    small = [r for r in rows if r["listing_count"] < LOW_SAMPLE_LISTINGS]
    if low and high and high < 1e7:
        band = f"an average asking rent from {fmt(low, 'inr_month')} to {fmt(high, 'inr_month')}"
    elif high and high < 1e7:
        band = f"an average asking rent of at most {fmt(high, 'inr_month')}"
    else:
        band = f"an average asking rent of at least {fmt(low or 0, 'inr_month')}"
    parts = [f"{len(rows)} scored {'locality has' if len(rows) == 1 else 'localities have'} {band}",
             f"{len(reliable)} of them with at least {LOW_SAMPLE_LISTINGS} listings"]
    if small:
        lo_n = min(r["listing_count"] for r in small)
        hi_n = max(r["listing_count"] for r in small)
        span = f"{lo_n:.0f}" if lo_n == hi_n else f"{lo_n:.0f} to {hi_n:.0f}"
        parts.append(f"{len(small)} with fewer ({span} listings each), whose averages rest on very few homes")
    ev.add("constraint", "rent", None, "rent_filter", "rent filter result", len(rows), "; ".join(parts),
           FEATURE_SOURCE)
    # Rows must fit in the evidence set (its cap bounds the LLM prompt), with
    # room left for the truncation note and an unavailable-data item, so a cut
    # is always stated rather than silent.
    room = max(ev.max_items - len(ev) - 3, 0)
    shown_rows = reliable[:min(RENT_FILTER_SHOW, room)]
    small_rows = small[:min(RENT_FILTER_SHOW_SMALL, room - len(shown_rows))] if include_small else []
    for group, items in (("reliable", shown_rows), ("small", small_rows)):
        for i, r in enumerate(items, start=1):
            ev.add("feature", "rent", r["name"], "avg_rent", f"average asking rent (rent filter, {group} #{i})",
                   r["avg_rent"], f"{safe_display(r['name'])}: {fmt(r['avg_rent'], 'inr_month')} average rent, "
                   f"{r['listing_count']:.0f} listing{'' if r['listing_count'] == 1 else 's'}", FEATURE_SOURCE)
    if len(reliable) > len(shown_rows) or (include_small and len(small) > len(small_rows)):
        ev.add("constraint", "rent", None, "rent_filter_truncated", "rent filter truncation", None,
               f"the list shows the cheapest {len(shown_rows)} of {len(reliable)} localities with at least "
               f"{LOW_SAMPLE_LISTINGS} listings" + (f" and the cheapest {len(small_rows)} of {len(small)} with fewer"
                                                    if include_small else ""), FEATURE_SOURCE)
    return [r["name"] for r in shown_rows + small_rows]


def add_engine_explanation(ev: EvidenceSet, items: list, inputs_display: str, localities: list[str]) -> bool:
    """Engine position and match-score breakdown of named localities from an earlier recommendation."""
    found = False
    for name in localities:
        pos = next((i for i, it in enumerate(items) if it.locality == name), None)
        if pos is None:
            continue
        if not found:
            ev.add("constraint", "engine", None, "engine_inputs", "recommendation engine inputs", None,
                   inputs_display, ENGINE_SOURCE)
            found = True
        item = items[pos]
        ev.add("engine", "engine", item.locality, "engine_rank", f"engine rank #{pos + 1}", float(pos + 1),
               f"#{pos + 1} {item.locality}: match score {item.final_score:.1f}", ENGINE_SOURCE)
        if getattr(item, "explanation", None):
            ev.add("engine", "engine", item.locality, "engine_explanation", "why the engine matched it",
                   None, item.explanation.rstrip("."), ENGINE_SOURCE)
        if item.score_components:
            ev.add("engine", "engine", item.locality, "engine_breakdown", "match score breakdown",
                   item.final_score, engine_breakdown(item), ENGINE_SOURCE)
    return found


def engine_breakdown(item) -> str:
    parts = []
    for c in item.score_components:
        detail = c.detail.replace(" (", ", ").replace(")", "")
        if c.key in ("work_area", "similarity"):
            if c.points:
                parts.append(f"{c.label.lower()} +{c.points:.1f} ({detail})")
            continue
        parts.append(f"{c.label.lower()} {c.input:.1f} × {c.weight:.2f} = {c.points:.1f} ({detail})")
    total = item.uncapped_score
    capped = f", capped at {item.final_score:.0f}" if total is not None and total > item.final_score + 0.05 else ""
    return "; ".join(parts) + (f"; total {total:.1f}{capped}" if total is not None else "")


def add_ranking(ev: EvidenceSet, feature: str, direction: str, rows: list[dict], min_listings: int) -> None:
    group, label, unit = FEATURE_META[feature]
    order = "lowest first" if direction == "ASC" else "highest first"
    ev.add("constraint", group, None, f"ranking:{feature}", "ranking definition", None,
           f"localities with at least {min_listings} listings, ordered by {label} ({order})", FEATURE_SOURCE)
    for i, r in enumerate(rows, start=1):
        ev.add("feature", group, r["name"], feature, f"{label} (rank #{i})", r["value"],
               f"#{i} {safe_display(r['name'])}: {fmt(r['value'], unit)} ({r['listing_count']:.0f} listings)",
               FEATURE_SOURCE, _date(r.get("computed_at")))
