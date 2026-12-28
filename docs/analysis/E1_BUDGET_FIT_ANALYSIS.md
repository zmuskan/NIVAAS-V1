# E1: budget-fit term, offline comparison

Generated 2026-12-15 01:47 UTC from the local database by `eval/analysis_budget_bhk.py`. Read-only; the engine was not changed.

**Decision (2026-12-15): keep the current budget term unchanged.** The engine and its rankings are not modified; the constant 20 points is documented in `docs/02_ARCHITECTURE.md` and `backend/app/rag/knowledge/scoring.md`. This analysis is kept for future review.

## The problem

`recommendation_service.budget_fit` returns 100 for any average rent inside the budget, and `fetch_candidates` admits only localities whose average rent is inside the budget. Every candidate therefore gets the same 100 x 0.20 = 20 points: the term never changes an order. The table below measures that on real queries ("spread" is max - min of the budget points across candidates).

| scenario | candidates | 1 current: budget points min-max (sd) | 2 proximity: budget points min-max (sd) | 3 headroom: budget points min-max (sd) | 4 listings in budget: budget points min-max (sd) |
|---|---|---|---|---|---|
| ≤ ₹15,000 / no lifestyle / affordable | 7 | 20.0-20.0 (0.0) | 13.6-19.9 (2.0) | 0.1-6.4 (2.0) | 4.6-11.5 (2.0) |
| ≤ ₹20,000 / student / affordable | 13 | 20.0-20.0 (0.0) | 10.2-19.4 (2.8) | 0.6-9.8 (2.8) | 7.1-12.7 (1.8) |
| ≤ ₹25,000 / family / affordable | 17 | 20.0-20.0 (0.0) | 8.2-18.1 (3.0) | 1.9-11.8 (3.0) | 7.8-12.8 (1.4) |
| ≤ ₹30,000 / couple / affordable | 22 | 20.0-20.0 (0.0) | 6.8-19.9 (3.9) | 0.1-13.2 (3.9) | 6.9-14.4 (1.9) |
| ≤ ₹40,000 / no lifestyle / choices | 25 | 20.0-20.0 (0.0) | 5.1-19.9 (4.0) | 0.1-14.9 (4.0) | 6.9-17.1 (2.2) |
| ≤ ₹25,000 / young professional / choices | 17 | 20.0-20.0 (0.0) | 8.2-18.1 (3.0) | 1.9-11.8 (3.0) | 7.8-12.8 (1.4) |

Sanity check: re-scoring with the current term reproduces the engine's order in every scenario: **yes**.

## The four approaches

All are 0-100 and keep the 0.20 weight. *r* = locality average rent, *B* = the budget ceiling.

| # | definition | at r = B | missing rent | no budget given (B = ₹1 crore) | incentive |
|---|---|---|---|---|---|
| 1 current | 100 if r ≤ B (else a linear penalty, unreachable after the SQL filter) | 100 | not a candidate (SQL) | 100 for all | none: constant, so the 0.20 weight is dead |
| 2 proximity | 100·r/B | 100 | not a candidate | ≈0 for all (constant) | rewards the dearest localities the budget allows; fights the rent term and the 'affordable' priority |
| 3 headroom | 100·(B−r)/B | 0 | not a candidate | ≈100 for all (constant) | rewards the cheapest; double-counts rent, which the platform score (rent 0.405 effective) and the 'affordable' priority already reward; a locality exactly at the ceiling scores 0 |
| 4 listings in budget | 0.5·(100·share of the locality's listings with rent ≤ B) + 0.5·min(100, 3·count of those listings) | depends on the listings, not the average | 0 (no listings) | share = 100% for all; count part = inventory (constant-ish) | rewards places where many actual listings fit the budget; penalises thin samples, which the inventory term also does |

## How much each approach changes the current order

| approach | mean top-5 overlap with current | mean displacement of current top 10 |
|---|---|---|
| 1 current | 5.0/5 | 0.0 |
| 2 proximity | 3.7/5 | 21.5 |
| 3 headroom | 4.0/5 | 17.8 |
| 4 listings in budget | 4.5/5 | 10.0 |

## Recommendation (needs your approval; nothing is implemented)

- **Do not adopt 2 (proximity).** It moves the order the most (top-5 overlap 3.7/5) and pushes users towards the dearest localities their budget allows, against the rent term and the 'affordable' priority.
- **Do not adopt 3 (headroom).** It double-counts rent (overlap 4.0/5) and gives 0 to a locality exactly at the ceiling, which users will read as "does not fit my budget".
- **Prefer 4 (listings in budget)** if the term is to become informative. It is the least disruptive (overlap 4.5/5, displacement 10.0) and the only one that uses information the other terms lack: how many actual listings, not the average, fit the budget. Caveats: its count half overlaps the inventory term, and with no budget given it is near-constant again. A cleaner variant to evaluate is the share part alone.
- **Or keep 1 and say so.** The term is harmless but dead; if it stays, the methodology notes and the match-score breakdown should state that budget only filters, and the 0.20 weight could be documented as a constant offset.
- Either change alters match scores and some orders, so it needs the golden engine fixture (`tests/fixtures/engine_golden.json`) regenerated and an announcement that match scores changed.

## Per-scenario detail

### ≤ ₹15,000 / no lifestyle / affordable

| approach | top 5 | top-5 overlap with current | displacement of current top 10 |
|---|---|---|---|
| 1 current | Btm Layout, Electronics City, Kadugodi, J. P. Nagar, Kaggadasapura | 5/5 | 0 |
| 2 proximity | Btm Layout, Kadugodi, J. P. Nagar, Kaggadasapura, Electronics City | 5/5 | 8 |
| 3 headroom | Electronics City, Munnekollal, Kadugodi, Btm Layout, J. P. Nagar | 4/5 | 10 |
| 4 listings in budget | Electronics City, Btm Layout, Kadugodi, Munnekollal, J. P. Nagar | 4/5 | 6 |

### ≤ ₹20,000 / student / affordable

| approach | top 5 | top-5 overlap with current | displacement of current top 10 |
|---|---|---|---|
| 1 current | Marathahalli, Btm Layout, Krishnarajapura, Electronics City, Kadugodi | 5/5 | 0 |
| 2 proximity | Marathahalli, Electronic City Phase 1, Krishnarajapura, Btm Layout, Murugeshpalya | 3/5 | 22 |
| 3 headroom | Electronics City, Marathahalli, Kadugodi, Munnekollal, Btm Layout | 4/5 | 24 |
| 4 listings in budget | Marathahalli, Electronics City, Kadugodi, Btm Layout, Krishnarajapura | 5/5 | 24 |

### ≤ ₹25,000 / family / affordable

| approach | top 5 | top-5 overlap with current | displacement of current top 10 |
|---|---|---|---|
| 1 current | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 5/5 | 0 |
| 2 proximity | Mahadevapura, Indira Nagar, Whitefield Hope Farm Junction, Marathahalli, Electronic City Phase 1 | 3/5 | 23 |
| 3 headroom | Mahadevapura, Marathahalli, Electronics City, Indira Nagar, Btm Layout | 4/5 | 23 |
| 4 listings in budget | Mahadevapura, Marathahalli, Indira Nagar, Btm Layout, Electronics City | 4/5 | 15 |

### ≤ ₹30,000 / couple / affordable

| approach | top 5 | top-5 overlap with current | displacement of current top 10 |
|---|---|---|---|
| 1 current | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Btm Layout | 5/5 | 0 |
| 2 proximity | Hsr Layout, Mahadevapura, Indira Nagar, Whitefield Hope Farm Junction, Marathahalli | 4/5 | 26 |
| 3 headroom | Hsr Layout, Mahadevapura, Marathahalli, Electronics City, Indira Nagar | 4/5 | 20 |
| 4 listings in budget | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 4/5 | 8 |

### ≤ ₹40,000 / no lifestyle / choices

| approach | top 5 | top-5 overlap with current | displacement of current top 10 |
|---|---|---|---|
| 1 current | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Btm Layout | 5/5 | 0 |
| 2 proximity | Hsr Layout, Mahadevapura, Indira Nagar, Frazer Town, Cooke Town | 3/5 | 34 |
| 3 headroom | Hsr Layout, Mahadevapura, Marathahalli, Indira Nagar, Electronics City | 4/5 | 14 |
| 4 listings in budget | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Btm Layout | 5/5 | 0 |

### ≤ ₹25,000 / young professional / choices

| approach | top 5 | top-5 overlap with current | displacement of current top 10 |
|---|---|---|---|
| 1 current | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 5/5 | 0 |
| 2 proximity | Mahadevapura, Indira Nagar, Marathahalli, Whitefield Hope Farm Junction, Krishnarajapura | 4/5 | 16 |
| 3 headroom | Mahadevapura, Marathahalli, Indira Nagar, Electronics City, Btm Layout | 4/5 | 16 |
| 4 listings in budget | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 5/5 | 7 |

## Edge cases common to all

- **No candidates:** the SQL filter runs first, so every approach returns the same empty list; NivBot then says so and suggests widening the budget.
- **Sparse localities:** below ₹60,000 the engine skips localities with fewer than 5 listings before scoring, under every approach.
- **Minimum budget:** the SQL filter also drops localities below the minimum, so the existing below-minimum penalty is unreachable too.
