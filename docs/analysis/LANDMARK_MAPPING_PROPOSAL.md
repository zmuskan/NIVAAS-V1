# Proposal: landmark → work-cluster mapping (for review, not implemented)

Status (2026-12-16): **partly implemented** in `backend/app/services/landmarks.py`. Active: entries with multi-stop evidence (Manyata Tech Park, ITPL long names, GR Tech Park, Wipro Electronic City, Embassy Golf Links). Inactive (single OSM stop): Prestige Technostar, Bagmane Rio, Infosys Electronic City. Bare company names stay unmapped and are reported as "not applied" (no clarification question was added). The alias `egl` was dropped as too short. Engine formula and weights are unchanged. Switch off: `LANDMARKS_ENABLED = False`.

## What problem it solves

`recommendation_service.WORK_CLUSTERS` has four commute groups (whitefield, electronic_city, koramangala, hebbal). A user who says "I work at Manyata Tech Park" names a workplace, not a locality, so today NivBot says the work area was **not applied** (Phase C, D3) and the commute bonus is not given. A small, curated alias table would let such workplaces select an **existing** cluster. It does not add clusters, change `COMMUTE_BONUS`, or change how the bonus is scored.

Note for approval: once mapped, a query that mentions e.g. Manyata gets the existing hebbal-cluster bonus where today it gets none. That is the engine's existing semantics applied to a newly understood input, but the visible ranking for those queries will differ from today's.

## Evidence method (no invented geography)

Reproduce with `PYTHONIOENCODING=utf-8 .venv/Scripts/python eval/landmark_evidence.py` (read-only, refuses non-local databases).

* **Landmark position**: the mean of OpenStreetMap bus stops / metro stations in the local `core.amenity` table whose name *is* the landmark (stops are named after the gate they serve). The number of stops and their spread are shown; a single stop is weaker evidence.
* **Cluster position**: only cluster members with a resolved, high/medium-confidence anchor in `core.locality_anchor`. Members without one (Itpl, Electronics City, Nagawara, Krishnarajapura, Whitefield Hope Farm Junction) are not used for distance.
* **Rule**: map to cluster C only if the nearest member of C is **≤ 3 km** away **and** the next-nearest cluster is **at least 2× farther**. Otherwise unmapped. The thresholds are a proposal; changing them is a one-line change in the script.

## Result (local database, 2026-12-15)

| landmark | OSM stops (spread m) | nearest member per cluster (km) | proposal |
|---|---|---|---|
| Manyata Tech Park | 4 (217) | hebbal: HBR Layout 1.4; whitefield 9.4; koramangala 11.7; electronic_city 21.7 | **hebbal** |
| ITPL (International Tech Park) | 5 (348) | whitefield: Whitefield 2.5; hebbal 12.6; koramangala 13.3; electronic_city 17.0 | **whitefield** |
| GR Tech Park | 2 (44) | whitefield: Whitefield 2.0; hebbal 13.6; koramangala 14.1; electronic_city 17.4 | **whitefield** |
| Prestige Technostar | 1 (0) | whitefield: Brookefield 1.2; koramangala 10.3; hebbal 11.1; electronic_city 14.6 | **whitefield** (single stop) |
| Bagmane (stop "Bagmane Rio") | 1 (0) | whitefield: Mahadevapura 1.0; hebbal 8.9; koramangala 9.1; electronic_city 15.0 | **whitefield** (single stop) |
| Bagmane (stop "Bagmane Tech Park") | 2 (22) | whitefield: Mahadevapura 3.8; koramangala 6.1; hebbal 6.5 | unmapped (> 3 km) |
| Infosys, Electronic City | 1 (0) | electronic_city: Electronic City Phase 1 0.2; koramangala 7.3 | **electronic_city** (single stop) |
| Wipro, Electronic City | 6 (365) | electronic_city: Electronic City Phase 1 1.4; koramangala 8.3 | **electronic_city** |
| Wipro (stop "Wipro Mori Gate") | 2 (25) | koramangala: HSR Layout 4.9; whitefield 7.0; electronic_city 7.1 | unmapped (> 3 km) |
| Ecospace | 2 (17) | koramangala: HSR Layout 4.9; whitefield: Brookefield 5.7 | unmapped (> 3 km) |
| Embassy Golf Links | 3 (8) | koramangala: Koramangala 2.4; whitefield 7.0 | **koramangala** |

Searched but **not found** as named stops in the local OSM data, so not proposed: RMZ Ecoworld, Embassy Tech Village, Prestige Tech Park, Global Tech Park, Kalyani Tech Park, Cessna Business Park. They are left as "not applied" rather than placed from memory.

## Proposed table

| canonical | aliases (matched as whole phrases, case-insensitive) | cluster |
|---|---|---|
| Manyata Tech Park | manyata, manyatha, manyata tech park, manyata embassy business park, embassy manyata | hebbal |
| ITPL | itpl, international tech park, international tech park bangalore | whitefield (already resolves via the "Itpl" member; adds the long names only) |
| GR Tech Park | gr tech park | whitefield |
| Prestige Technostar | prestige technostar | whitefield |
| Bagmane Rio | bagmane rio | whitefield |
| Infosys Electronic City | infosys electronic city, infosys ec | electronic_city |
| Wipro Electronic City | wipro electronic city, wipro ec | electronic_city |
| Embassy Golf Links | embassy golf links, egl | koramangala |

## Ambiguity handling

* **Bare company or developer names are ambiguous** and are never mapped on their own: "Wipro" (Electronic City gate vs. "Wipro Mori Gate"), "Bagmane" (two different sites 4 km apart, only one of which maps), "Infosys", "Embassy", "Prestige". NivBot asks a clarification question listing the known sites, plus "somewhere else". Example: *"Which Wipro office do you mean: Electronic City, or another location? NIVAAS only has a commute group for Electronic City."*
* **Unmapped landmarks** (Ecospace, "Bagmane Tech Park" stop, Wipro Mori Gate, anything not in the table) keep today's Phase C behaviour: stated as *not applied* with the available work groups listed. No nearest-cluster guess.
* **Precedence**: an exact locality or cluster name (e.g. "Hebbal") wins over a landmark alias. A landmark plus an explicit cluster that disagree (e.g. "Manyata, Whitefield side") gives a clarification question, not a choice.
* **Bus-stop caveat**: a stop marks a gate, not the campus. Large campuses (ITPL, spread 348 m) are represented by several stops; the 3 km / 2× rule leaves a wide margin for this.

## Where it would live

A data module `backend/app/services/landmarks.py` (canonical, aliases, cluster, evidence note), read by `resolve_work_cluster` and by the parser's `_resolve_work_phrase`. No database table and no migration: the production DB has no `locality_anchor` table, so the mapping must not depend on it at runtime. The evidence script is for review only.

## Tests (to be written first, when implementation is approved)

1. Each alias in the table resolves to its cluster (unit, `resolve_work_cluster`).
2. Bare "Wipro", "Bagmane", "Infosys", "Embassy", "Prestige" → clarification with options; no cluster.
3. Ecospace / "Bagmane Tech Park" / unknown park → `unresolved ("work area", …)`, stated as not applied.
4. "Hebbal" still resolves directly; an exact locality beats an alias.
5. "Tech park" alone and "park" amenity questions are unaffected (Phase C D5 tests still pass).
6. Integration: a Manyata recommendation gets the hebbal bonus and the engine order equals `recommend(work_area="hebbal")` exactly.
7. Every alias is checked against the gazetteer so no alias shadows a locality name.
8. The evidence script runs and every mapped row still satisfies the rule (guards against data drift).
