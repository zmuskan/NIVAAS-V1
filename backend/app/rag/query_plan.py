"""QueryPlan: the only thing the planner LLM may return, and how it is checked.

The LLM interprets a question into a QueryPlan. Nothing in it is executed:
every field is validated, and each value is either an enum, a position in the
conversation's last ranked list, or a string that must (a) appear in the
user's own text and (b) resolve through the existing gazetteer or work-area
resolver. Accepted values are written into the same ``ParsedQuery`` the
deterministic parser produces, *before* conversation-state resolution, so all
existing state rules apply unchanged.

Authority rules (see docs/analysis/PHASE_D_DESIGN.md):
* numbers: the regex extractors win; an LLM number is used only when the regex
  found none and the value is literally present in the text;
* entities: deterministic matches win; LLM names only add what was missed;
* intent: the deterministic classifier runs on the merged query; the LLM
  intent is used only when that result is unknown / out_of_scope, and only
  where the intent's preconditions hold (``intent_override``).

There is no SQL, tool, score, rank or answer text in the schema.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.app.rag.constraints import _BHK_WORDS, normalize_budget_text
from backend.app.rag.gazetteer import normalize
from backend.app.rag.nlu import (_MORE_RESULTS_RE, SUPPORTED_ATTRIBUTES, UNSUPPORTED_ATTRIBUTES, ParsedQuery,
                                 QueryParser, Turn)
from backend.app.services.landmarks import find_landmark
from backend.app.services.recommendation_service import resolve_work_cluster

Intent = Literal["recommendation", "comparison", "locality_overview", "ranking", "ranking_explanation",
                 "rent_filter", "score", "methodology", "data_coverage", "greeting", "help", "out_of_scope",
                 "clarification"]
Lifestyle = Literal["student", "family", "couple", "professional", "young professional"]
Priority = Literal["affordable", "choices", "active", "quiet"]
Attribute = Literal[tuple(SUPPORTED_ATTRIBUTES)]  # type: ignore[valid-type]
Unsupported = Literal[tuple(UNSUPPORTED_ATTRIBUTES)]  # type: ignore[valid-type]
Name = Field(max_length=60)


class Reference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["none", "ordinal", "last_n", "top_n", "set", "singular", "pronoun"]
    index: int | None = Field(ge=-50, le=50)  # 1-based; -1 = last
    count: int | None = Field(ge=1, le=10)


class QueryPlan(BaseModel):
    """Every field is required (nullable where it can be absent): a missing field is a schema error."""

    model_config = ConfigDict(extra="forbid")
    intent: Intent
    localities: list[str] = Field(max_length=4)
    excluded: list[str] = Field(max_length=10)
    included: list[str] = Field(max_length=10)
    reference: Reference
    budget_min: int | None = Field(ge=500, le=1_000_000)
    budget_max: int | None = Field(ge=500, le=1_000_000)
    bhk: int | None = Field(ge=1, le=10)
    clear_bhk: bool
    lifestyle: Lifestyle | None
    lifestyle_phrase: str | None = Field(max_length=60)
    priority: Priority | None
    priority_phrase: str | None = Field(max_length=60)
    work_area: str | None = Field(max_length=60)
    attributes: list[Attribute] = Field(max_length=12)
    unsupported: list[Unsupported] = Field(max_length=10)
    ignore_attributes: list[Attribute] = Field(max_length=12)
    ranking_direction: Literal["asc", "desc"] | None
    more_results: bool
    needs_clarification: bool
    clarification_reason: str | None = Field(max_length=120)


def _strictify(node: Any, defs: dict) -> Any:
    """Pydantic JSON schema -> the subset strict structured-output decoders accept.

    Refs are inlined, ``Optional[X]`` becomes ``type: [X, "null"]``, every object
    property is required and closed. Length and range limits are dropped from
    what is *sent*; Pydantic still enforces them on what comes back."""
    if isinstance(node, list):
        return [_strictify(n, defs) for n in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        return _strictify(defs[node["$ref"].split("/")[-1]], defs)
    if "anyOf" in node:
        options = [_strictify(o, defs) for o in node["anyOf"]]
        non_null = [o for o in options if o.get("type") != "null"]
        if len(non_null) == 1 and len(options) == 2:
            merged = dict(non_null[0])
            merged["type"] = [merged["type"], "null"]
            if "enum" in merged:
                merged["enum"] = [*merged["enum"], None]
            return merged
        return {"anyOf": options}
    out = {}
    for k, v in node.items():
        if k in ("title", "default", "$defs", "maxLength", "minLength", "maxItems", "minItems", "minimum",
                 "maximum", "description"):
            continue
        out[k] = _strictify(v, defs)
    if out.get("type") == "object" and "properties" in out:
        out["required"] = list(out["properties"])
        out["additionalProperties"] = False
    return out


def plan_json_schema() -> dict:
    raw = QueryPlan.model_json_schema()
    return _strictify(raw, raw.get("$defs", {}))


class PlanError(Exception):
    def __init__(self, reason: str, detail: str = ""):
        super().__init__(reason)
        self.reason = reason  # planner_invalid_json | planner_schema_invalid
        self.detail = detail


def parse_plan(text: str) -> QueryPlan:
    """Model output -> QueryPlan, or PlanError with the fallback reason."""
    import json

    raw = (text or "").strip()
    # Tolerate a fenced reply; anything else that is not one JSON object is rejected.
    fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", raw, re.S)
    if fence:
        raw = fence.group(1)
    try:
        data = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise PlanError("planner_invalid_json", type(exc).__name__) from exc
    if not isinstance(data, dict):
        raise PlanError("planner_invalid_json", "not an object")
    try:
        return QueryPlan.model_validate(data)
    except ValidationError as exc:
        fields = sorted({".".join(str(p) for p in e["loc"]) or "<root>" for e in exc.errors()})
        raise PlanError("planner_schema_invalid", ", ".join(fields[:6])) from exc


# ---------------------------------------------------------------------------
# Grounding helpers
# ---------------------------------------------------------------------------

def _in_text(phrase: str | None, norm_text: str) -> bool:
    p = normalize(phrase or "")
    return bool(p) and re.search(rf"(?<![a-z0-9]){re.escape(p)}(?![a-z0-9])", norm_text) is not None


_NUM_RE = re.compile(r"(\d+(?:[.,]\d+)*)\s*(k|thousand|l|lakh|lakhs|lac)?\b")


def grounded_amounts(text: str) -> set[int]:
    """Every rupee amount the text can be read as (same unit rules as extract_budget)."""
    values: set[int] = set()
    for m in _NUM_RE.finditer(normalize_budget_text(text)):
        try:
            v = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        unit = (m.group(2) or "").lower()
        if unit in ("k", "thousand"):
            values.add(round(v * 1_000))
        elif unit in ("l", "lakh", "lakhs", "lac"):
            values.add(round(v * 100_000))
        else:
            values.add(round(v))
            if v < 200:
                values.add(round(v * 1_000))  # "under 25" in a rent context means 25k
    return values


def _bhk_grounded(value: int, text: str) -> bool:
    low = text.lower()
    words = [w for w, n in _BHK_WORDS.items() if n == value]
    return re.search(rf"(?<!\d){value}(?!\d)", low) is not None or any(re.search(rf"\b{w}\b", low) for w in words)


# ---------------------------------------------------------------------------
# Validation + merge
# ---------------------------------------------------------------------------

@dataclass
class MergeReport:
    accepted: dict[str, str] = field(default_factory=dict)   # field -> "llm"
    dropped: list[tuple[str, str]] = field(default_factory=list)  # (field, reason)
    disagreements: list[str] = field(default_factory=list)   # regex value kept over a different LLM value
    intent_override: str | None = None

    def summary(self) -> dict[str, Any]:
        return {"accepted": dict(self.accepted), "dropped": [f"{f}:{r}" for f, r in self.dropped][:20],
                "disagreements": list(self.disagreements), "intent_override": self.intent_override}


_SIZE_WORDS = re.compile(r"\b(bhk|size|sizes|sized|bed|beds|bedroom|bedrooms|room|rooms|rk|studio|configuration|"
                         r"flat type|big|bigger|smaller|small)\b")


def merge_plan(plan: QueryPlan, pq: ParsedQuery, parser: QueryParser, state: Turn | None) -> MergeReport:
    """Write the validated parts of ``plan`` into ``pq`` (before resolve_context)."""
    rep = MergeReport()
    text, norm = pq.text, pq.normalized
    gz = parser.gazetteer

    def resolve(names: list[str], what: str) -> list:
        refs = []
        for s in names:
            if not _in_text(s, norm):
                rep.dropped.append((what, "not_in_text"))
                continue
            ref = gz.resolve_name(s)
            if ref is None:
                rep.dropped.append((what, "unknown_locality"))
                continue
            refs.append(ref)
        return refs

    # ---- exclusions / inclusions first, so an excluded name never becomes the subject
    excl = [r for r in resolve(plan.excluded, "excluded") if r not in pq.excluded and r not in pq.included]
    if excl:
        pq.excluded += excl
        pq.localities = [r for r in pq.localities if r not in excl]
        rep.accepted["excluded"] = "llm"
    incl = [r for r in resolve(plan.included, "included") if r not in pq.included and r not in pq.excluded]
    if incl:
        pq.included += incl
        pq.localities = [r for r in pq.localities if r not in incl]
        rep.accepted["included"] = "llm"
    blocked = set(pq.excluded) | set(pq.included)
    locs = [r for r in resolve(plan.localities, "localities") if r not in pq.localities and r not in blocked]
    if locs:
        pq.localities += locs
        pq.locality_source = "explicit"
        rep.accepted["localities"] = "llm"

    # ---- numbers: regex authoritative
    amounts = grounded_amounts(text)
    for key in ("budget_min", "budget_max"):
        want, have = getattr(plan, key), getattr(pq, key)
        if want is None:
            continue
        if have is not None:
            if abs(float(have) - want) > 1:
                rep.disagreements.append(key)
            continue
        if want in amounts:
            setattr(pq, key, float(want))
            rep.accepted[key] = "llm"
        else:
            rep.dropped.append((key, "ungrounded_number"))
    if pq.budget_min and pq.budget_max and pq.budget_min >= pq.budget_max:
        for key in ("budget_min", "budget_max"):
            if rep.accepted.pop(key, None):
                setattr(pq, key, None)
                rep.dropped.append((key, "inconsistent_range"))
    if (pq.budget_max or pq.budget_min) and "rent" not in pq.attributes:
        pq.attributes.insert(0, "rent")
    if plan.bhk is not None:
        if pq.bhk is not None:
            if pq.bhk != plan.bhk:
                rep.disagreements.append("bhk")
        elif _bhk_grounded(plan.bhk, text):
            pq.bhk = plan.bhk
            rep.accepted["bhk"] = "llm"
        else:
            rep.dropped.append(("bhk", "ungrounded_number"))
    if plan.clear_bhk and pq.bhk is None:
        # Dropping a stored size requirement needs the user to have talked about size;
        # a plan alone never removes a constraint (seen in real Groq shadow runs).
        if _SIZE_WORDS.search(norm):
            pq.clear_bhk_hint = True
            rep.accepted["clear_bhk"] = "llm"
        else:
            rep.dropped.append(("clear_bhk", "not_in_text"))

    # ---- lifestyle / priority: enum value plus the user's own wording
    if plan.lifestyle:
        value = "young professional" if plan.lifestyle == "professional" else plan.lifestyle
        if pq.lifestyle:
            if pq.lifestyle != value:
                rep.disagreements.append("lifestyle")
        elif any(k == "lifestyle" for k, _ in pq.unresolved):
            rep.dropped.append(("lifestyle", "unmapped_lifestyle_stated"))  # "bachelor" is not guessed
        elif _in_text(plan.lifestyle_phrase, norm):
            pq.lifestyle = value
            rep.accepted["lifestyle"] = "llm"
        else:
            rep.dropped.append(("lifestyle", "not_in_text"))
    if plan.priority:
        if pq.priority:
            if pq.priority != plan.priority:
                rep.disagreements.append("priority")
        elif _in_text(plan.priority_phrase, norm):
            pq.priority = plan.priority
            rep.accepted["priority"] = "llm"
        else:
            rep.dropped.append(("priority", "not_in_text"))

    # ---- work area: resolved by the existing resolver, else stated as not applied
    if plan.work_area and pq.work_area is None:
        if not _in_text(plan.work_area, norm):
            rep.dropped.append(("work_area", "not_in_text"))
        else:
            phrase = normalize(plan.work_area)
            landmark = find_landmark(phrase)
            ref = gz.resolve_name(phrase)
            if landmark:
                pq.work_area = landmark.canonical
            elif resolve_work_cluster(phrase):
                pq.work_area = phrase
            elif ref is not None:
                pq.work_area = ref.name
                pq.localities = [r for r in pq.localities if r != ref]  # a constraint, not the subject
            if pq.work_area:
                pq.work_area_source = "work"
                pq.unresolved = [u for u in pq.unresolved if u[0] != "work area"]
                rep.accepted["work_area"] = "llm"
            elif ("work area", phrase) not in pq.unresolved:
                pq.unresolved.append(("work area", phrase))
                rep.accepted["work_area_unresolved"] = "llm"

    # ---- attributes (enum keys only)
    new_attrs = [a for a in plan.attributes if a not in pq.attributes and a not in plan.ignore_attributes]
    if new_attrs:
        pq.attributes += new_attrs
        rep.accepted["attributes"] = "llm"
    new_unsup = [a for a in plan.unsupported if a not in pq.unsupported]
    if new_unsup:
        pq.unsupported += new_unsup
        rep.accepted["unsupported"] = "llm"
    ignored = [a for a in plan.ignore_attributes if a in pq.attributes]
    if ignored and not (pq.budget_max or pq.budget_min):
        # "I don't care about rent": the attribute is not asked about (a stated budget still stands).
        pq.attributes = [a for a in pq.attributes if a not in ignored]
        if "rent" in ignored and pq.priority == "affordable" and not pq.budget_qualitative:
            pq.priority = None
        rep.accepted["ignore_attributes"] = "llm"
    if plan.ranking_direction and pq.ranking_direction is None:
        pq.ranking_direction = plan.ranking_direction
        rep.accepted["ranking_direction"] = "llm"
    if plan.more_results:
        # "Make it a 1BHK" edits the search; it is not a request for the next page (seen in a
        # real Groq run). Without a paging cue in the text, a size change wins over paging.
        if (pq.bhk is not None or pq.clear_bhk_hint) and not _MORE_RESULTS_RE.search(norm):
            rep.dropped.append(("more_results", "constraint_change"))
        else:
            pq.more_results_hint = True  # applied by resolve_context only after a recommendation
            rep.accepted["more_results"] = "llm"

    # ---- positional references, against the validated client state
    _merge_reference(plan, pq, parser, state, rep)
    return rep


def _merge_reference(plan: QueryPlan, pq: ParsedQuery, parser: QueryParser, state: Turn | None,
                     rep: MergeReport) -> None:
    ref = plan.reference
    if ref.kind in ("none", "pronoun", "singular") or pq.localities:
        return  # pronouns and "that one" stay with the existing resolver
    trusted = parser.trusted_state(state)
    pool = [r for r in (parser.gazetteer.resolve_name(n) for n in (trusted.ranked or trusted.localities))
            if r] if trusted else []
    if not pool:
        rep.dropped.append(("reference", "no_list_in_context"))
        return
    if ref.kind == "ordinal" and ref.index is not None:
        i = ref.index - 1 if ref.index > 0 else len(pool) + ref.index
        if 0 <= i < len(pool):
            picked = [pool[i]]
        else:
            pq.clarify, pq.clarify_options, pq.is_followup = "which locality", [r.name for r in pool], True
            rep.accepted["reference"] = "clarify_out_of_range"
            return
    elif ref.kind in ("top_n", "last_n") and ref.count:
        if ref.count > len(pool):
            pq.clarify, pq.clarify_options, pq.is_followup = "which localities", [r.name for r in pool], True
            rep.accepted["reference"] = "clarify_out_of_range"
            return
        picked = pool[:ref.count] if ref.kind == "top_n" else pool[-ref.count:]
    elif ref.kind == "set" and ref.count:
        context = [r for r in (parser.gazetteer.resolve_name(n) for n in trusted.localities) if r]
        if len(context) != ref.count:
            pq.clarify, pq.clarify_options, pq.is_followup = "which localities", [r.name for r in pool], True
            rep.accepted["reference"] = "clarify_set_size"
            return
        picked = context
    else:
        rep.dropped.append(("reference", "incomplete"))
        return
    picked = [r for r in picked if r not in pq.excluded]
    if picked:
        pq.localities, pq.locality_source, pq.is_followup = picked, "state", True
        rep.accepted["reference"] = "llm"


# Intents the LLM may supply when the deterministic classifier could not, with
# the precondition each needs on the merged query. Anything else is ignored.
_OVERRIDABLE = ("unknown", "out_of_scope")
_PRECONDITIONS = {
    "recommendation": lambda pq: True,
    "comparison": lambda pq: len(pq.localities) >= 2,
    "locality_overview": lambda pq: len(pq.localities) >= 1,
    "score": lambda pq: len(pq.localities) >= 1,
    "ranking": lambda pq: bool(pq.attributes or pq.unsupported),
    "methodology": lambda pq: True,
    "data_coverage": lambda pq: True,
    "help": lambda pq: not pq.localities,
}


def intent_override(plan: QueryPlan, pq: ParsedQuery, rep: MergeReport) -> None:
    """After deterministic classification: use the LLM intent only for an unknown / out-of-scope parse."""
    if pq.intent not in _OVERRIDABLE or pq.off_topic or pq.injection_flags:
        return
    check = _PRECONDITIONS.get(plan.intent)
    if check is None or plan.intent == pq.intent:
        return
    if not check(pq):
        rep.dropped.append(("intent", "precondition_failed"))
        return
    pq.intent, pq.intent_reason = plan.intent, "query planner (deterministic parse was unsure)"
    rep.intent_override = plan.intent


def preview(pq: ParsedQuery, parser: QueryParser, state: Turn | None, page_locality: str,
            compare_names: list[str]) -> ParsedQuery:
    """The deterministic result for this question, computed on a copy (used for gating)."""
    probe = copy.deepcopy(pq)
    parser.resolve_context(probe, state, page_locality, compare_names)
    parser.classify(probe)
    return probe
