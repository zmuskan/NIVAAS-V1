# D2: BHK, offline comparison of three approaches

Generated 2026-12-15 01:47 UTC from the local database by `eval/analysis_budget_bhk.py`. Read-only; the engine was not changed. Option C is what NivBot does now.

## Data coverage

500 listings in scored localities; 0 without a BHK value.

| BHK | listings | localities with ≥1 | with ≥3 | localities with ≥5 listings in total that have ≥1 |
|---|---|---|---|---|
| 1 | 152 | 81 | 19 | 21 of 26 |
| 2 | 211 | 109 | 20 | 26 of 26 |
| 3 | 118 | 76 | 10 | 22 of 26 |
| 4 | 14 | 13 | 0 | 4 of 26 |
| 5 | 4 | 4 | 0 | 0 of 26 |
| 6 | 1 | 1 | 0 | 1 of 26 |

## Options

- **A. Hard filter:** drop candidates with no listing of the requested BHK.
- **B. Ranking factor:** add up to 10 points: 10 × the share of the locality's listings with that BHK (an illustrative weight; any weight is a new scoring decision).
- **C. Evidence only (implemented):** the engine order is unchanged; NivBot reports, for each shown locality, how many of its listings have that BHK and flags small samples.

## Measured effect

| scenario | BHK | candidates | A: removed | A: top-5 overlap | B: top-5 overlap | C: shown top 5 with ≥1 such listing |
|---|---|---|---|---|---|---|
| ≤ ₹15,000 / no lifestyle | 1 | 7 | 0 | 5/5 | 4/5 | 5/5 |
| ≤ ₹15,000 / no lifestyle | 2 | 7 | 0 | 5/5 | 5/5 | 5/5 |
| ≤ ₹15,000 / no lifestyle | 3 | 7 | 3 | 3/5 | 4/5 | 3/5 |
| ≤ ₹20,000 / student | 1 | 13 | 2 | 5/5 | 4/5 | 5/5 |
| ≤ ₹20,000 / student | 2 | 13 | 0 | 5/5 | 3/5 | 5/5 |
| ≤ ₹20,000 / student | 3 | 13 | 4 | 5/5 | 4/5 | 5/5 |
| ≤ ₹25,000 / family | 1 | 17 | 2 | 5/5 | 4/5 | 5/5 |
| ≤ ₹25,000 / family | 2 | 17 | 0 | 5/5 | 3/5 | 5/5 |
| ≤ ₹25,000 / family | 3 | 17 | 4 | 5/5 | 4/5 | 5/5 |
| ≤ ₹30,000 / couple | 1 | 22 | 4 | 5/5 | 4/5 | 5/5 |
| ≤ ₹30,000 / couple | 2 | 22 | 0 | 5/5 | 4/5 | 5/5 |
| ≤ ₹30,000 / couple | 3 | 22 | 4 | 5/5 | 4/5 | 5/5 |

(counts in brackets: listings with that BHK / all listings)

Example, ≤ ₹25,000 / family, 2 BHK:

- current / C: Mahadevapura (7/20), Indira Nagar (9/15), Marathahalli (4/13), Btm Layout (3/10), Krishnarajapura (3/10)
- A: Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura
- B: Mahadevapura, Indira Nagar, Marathahalli, Electronic City Phase 1, Kadugodi

## Assessment (from the measurements above)

- **A** removed 0 to 4 candidates per query and changed the top 5 in 1 of 12 queries. Its effect is small at these budgets because the engine already skips localities with fewer than 5 listings below ₹60,000. Every removal rests on a small sample: the removed localities had 5 to 9 listings in total (median 6), so "no listing of that BHK in the sample" is weak evidence that the locality has no such homes.
- **B**, even with a small 10-point weight, changed the top 5 in 11 of 12 queries, on the BHK mix of a handful of listings per locality. It also adds a new scoring term, which changes ranking semantics.
- **C** keeps the engine authoritative and makes the evidence and its sample size visible. It is the only option the current sample size supports. Revisit A or B only with a much larger listing sample (for example, at least 5 listings of the requested BHK in most candidate localities).
