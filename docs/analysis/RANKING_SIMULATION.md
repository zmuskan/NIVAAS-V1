# Ranking simulations: two priorities and work/study destinations

Generated 20261224T230707Z by `python -m eval.ranking_simulation` on the local database (100 of 183 scored localities have amenity measurements; 103 have a verified anchor). Raw results: `eval/results/ranking_simulation_20261224T230707Z.json`.

Nothing here changes production. The engine implements Part A's rules for requests that send the new `priorities` field; legacy single-`priority` requests are unchanged. Of Part B only the existing group bonus is implemented; the distance, hybrid and nearest-group variants are simulations for review.

## Lifestyle labels: how many measured localities earn each

| Label | Rule | Earned / measured |
|---|---|---|
| Food options nearby | at least 28 restaurants and cafés mapped within 1 km | 52 / 100 |
| Parks and green spaces nearby | at least 12 parks and gardens mapped within 1 km | 52 / 100 |
| Everyday essentials nearby | at least 9 grocery stores and 5 pharmacies mapped within 1 km | 45 / 100 |
| Metro nearby | a mapped metro station within 1 km in a straight line | 29 / 100 |
| Bus stops nearby | at least 5 bus stops mapped within 500 m | 35 / 100 |
| Healthcare facilities nearby | at least 27 hospitals mapped within 2 km | 40 / 100 |
| Schools and colleges nearby | at least 28 schools and 7 colleges mapped within 2 km | 36 / 100 |
| Gyms nearby | at least 3 gyms mapped within 1 km | 34 / 100 |

## Part A: two-priority rules

Rule checks against actual engine outputs (every budget × household):

- `affordable_equals_legacy`: **pass**
- `commute_only_neutral`: **pass**
- `commute_food_equals_food`: **pass**
- `unmeasured_neutral`: **pass**

Representative scenarios (top 5; overlap with the legacy `affordable` ranking of the same budget and household; unmeasured localities in the top 10 / among all candidates):

| Budget | Household | Priorities | Top 5 | Overlap@5 / @10 vs legacy | Unmeasured top10 / cand. |
|---|---|---|---|---|---|
| ₹0–15,000 | student | affordable | Btm Layout, Electronics City, Kadugodi, J. P. Nagar, Kaggadasapura | 5 / 7 | 2 / 2 |
| ₹0–15,000 | student | food | Btm Layout, J. P. Nagar, Electronics City, Rajajinagar, Munnekollal | 3 / 7 | 2 / 2 |
| ₹0–15,000 | student | food + parks | Btm Layout, J. P. Nagar, Electronics City, Rajajinagar, Munnekollal | 3 / 7 | 2 / 2 |
| ₹0–15,000 | student | parks + essentials | Btm Layout, J. P. Nagar, Rajajinagar, Electronics City, Munnekollal | 3 / 7 | 2 / 2 |
| ₹0–15,000 | student | commute | Btm Layout, Electronics City, Kadugodi, J. P. Nagar, Kaggadasapura | 5 / 7 | 2 / 2 |
| ₹0–15,000 | student | commute + food | Btm Layout, J. P. Nagar, Electronics City, Rajajinagar, Munnekollal | 3 / 7 | 2 / 2 |
| ₹0–15,000 | student | affordable + food | Btm Layout, J. P. Nagar, Electronics City, Rajajinagar, Munnekollal | 3 / 7 | 2 / 2 |
| ₹0–15,000 | student | affordable + essentials | Btm Layout, J. P. Nagar, Rajajinagar, Electronics City, Kaggadasapura | 4 / 7 | 2 / 2 |
| ₹0–15,000 | student | (none) | Btm Layout, Electronics City, Kadugodi, J. P. Nagar, Kaggadasapura | 5 / 7 | 2 / 2 |
| ₹0–15,000 | family | affordable | Btm Layout, Electronics City, Kadugodi, J. P. Nagar, Kaggadasapura | 5 / 7 | 2 / 2 |
| ₹0–15,000 | family | food | Btm Layout, J. P. Nagar, Electronics City, Rajajinagar, Munnekollal | 3 / 7 | 2 / 2 |
| ₹0–15,000 | family | food + parks | Btm Layout, J. P. Nagar, Electronics City, Rajajinagar, Munnekollal | 3 / 7 | 2 / 2 |
| ₹0–15,000 | family | parks + essentials | Btm Layout, J. P. Nagar, Rajajinagar, Electronics City, Munnekollal | 3 / 7 | 2 / 2 |
| ₹0–15,000 | family | commute | Btm Layout, Electronics City, Kadugodi, J. P. Nagar, Kaggadasapura | 5 / 7 | 2 / 2 |
| ₹0–15,000 | family | commute + food | Btm Layout, J. P. Nagar, Electronics City, Rajajinagar, Munnekollal | 3 / 7 | 2 / 2 |
| ₹0–15,000 | family | affordable + food | Btm Layout, J. P. Nagar, Electronics City, Rajajinagar, Munnekollal | 3 / 7 | 2 / 2 |
| ₹0–15,000 | family | affordable + essentials | Btm Layout, J. P. Nagar, Electronics City, Rajajinagar, Kaggadasapura | 4 / 7 | 2 / 2 |
| ₹0–15,000 | family | (none) | Btm Layout, Electronics City, Kadugodi, J. P. Nagar, Kaggadasapura | 5 / 7 | 2 / 2 |
| ₹15,000–25,000 | student | affordable | Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | student | food | Indira Nagar, Marathahalli, Mahadevapura, Electronic City Phase 1, Krishnarajapura | 4 / 10 | 4 / 4 |
| ₹15,000–25,000 | student | food + parks | Indira Nagar, Mahadevapura, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | student | parks + essentials | Indira Nagar, Mahadevapura, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | student | commute | Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | student | commute + food | Indira Nagar, Marathahalli, Mahadevapura, Electronic City Phase 1, Krishnarajapura | 4 / 10 | 4 / 4 |
| ₹15,000–25,000 | student | affordable + food | Indira Nagar, Mahadevapura, Marathahalli, Electronic City Phase 1, Krishnarajapura | 4 / 10 | 4 / 4 |
| ₹15,000–25,000 | student | affordable + essentials | Indira Nagar, Mahadevapura, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | student | (none) | Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | professional | affordable | Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | professional | food | Indira Nagar, Marathahalli, Mahadevapura, Electronic City Phase 1, Krishnarajapura | 4 / 10 | 4 / 4 |
| ₹15,000–25,000 | professional | food + parks | Indira Nagar, Mahadevapura, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | professional | parks + essentials | Indira Nagar, Mahadevapura, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | professional | commute | Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | professional | commute + food | Indira Nagar, Marathahalli, Mahadevapura, Electronic City Phase 1, Krishnarajapura | 4 / 10 | 4 / 4 |
| ₹15,000–25,000 | professional | affordable + food | Indira Nagar, Mahadevapura, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | professional | affordable + essentials | Indira Nagar, Mahadevapura, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | professional | (none) | Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | couple | affordable | Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | couple | food | Indira Nagar, Marathahalli, Mahadevapura, Electronic City Phase 1, Krishnarajapura | 4 / 10 | 4 / 4 |
| ₹15,000–25,000 | couple | food + parks | Indira Nagar, Mahadevapura, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | couple | parks + essentials | Indira Nagar, Mahadevapura, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | couple | commute | Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | couple | commute + food | Indira Nagar, Marathahalli, Mahadevapura, Electronic City Phase 1, Krishnarajapura | 4 / 10 | 4 / 4 |
| ₹15,000–25,000 | couple | affordable + food | Indira Nagar, Mahadevapura, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | couple | affordable + essentials | Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | couple | (none) | Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | family | affordable | Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | family | food | Indira Nagar, Mahadevapura, Marathahalli, Electronic City Phase 1, Krishnarajapura | 4 / 10 | 4 / 4 |
| ₹15,000–25,000 | family | food + parks | Indira Nagar, Mahadevapura, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | family | parks + essentials | Indira Nagar, Mahadevapura, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | family | commute | Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | family | commute + food | Indira Nagar, Mahadevapura, Marathahalli, Electronic City Phase 1, Krishnarajapura | 4 / 10 | 4 / 4 |
| ₹15,000–25,000 | family | affordable + food | Indira Nagar, Mahadevapura, Marathahalli, Krishnarajapura, Electronic City Phase 1 | 4 / 10 | 4 / 4 |
| ₹15,000–25,000 | family | affordable + essentials | Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹15,000–25,000 | family | (none) | Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 5 / 10 | 4 / 4 |
| ₹25,000–40,000 | student | affordable | Hsr Layout, Cooke Town, Bellandur, Frazer Town, Thanisandra | 5 / 8 | 1 / 1 |
| ₹25,000–40,000 | student | food | Hsr Layout, Koramangala, Frazer Town, Cooke Town, Bellandur | 4 / 8 | 1 / 1 |
| ₹25,000–40,000 | student | food + parks | Hsr Layout, Koramangala, Frazer Town, Bellandur, Cooke Town | 4 / 8 | 1 / 1 |
| ₹25,000–40,000 | student | parks + essentials | Hsr Layout, Frazer Town, Koramangala, Cooke Town, Bellandur | 4 / 8 | 1 / 1 |
| ₹25,000–40,000 | student | commute | Hsr Layout, Cooke Town, Frazer Town, Bellandur, Thanisandra | 5 / 8 | 1 / 1 |
| ₹25,000–40,000 | student | commute + food | Hsr Layout, Koramangala, Frazer Town, Cooke Town, Bellandur | 4 / 8 | 1 / 1 |
| ₹25,000–40,000 | student | affordable + food | Hsr Layout, Frazer Town, Cooke Town, Koramangala, Bellandur | 4 / 8 | 1 / 1 |
| ₹25,000–40,000 | student | affordable + essentials | Hsr Layout, Cooke Town, Frazer Town, Koramangala, Hbr Layout | 3 / 8 | 1 / 1 |
| ₹25,000–40,000 | student | (none) | Hsr Layout, Cooke Town, Frazer Town, Bellandur, Thanisandra | 5 / 8 | 1 / 1 |
| ₹25,000–40,000 | family | affordable | Hsr Layout, Cooke Town, Frazer Town, Bellandur, Thanisandra | 5 / 8 | 1 / 1 |
| ₹25,000–40,000 | family | food | Hsr Layout, Koramangala, Frazer Town, Cooke Town, Bellandur | 4 / 8 | 1 / 1 |
| ₹25,000–40,000 | family | food + parks | Hsr Layout, Frazer Town, Koramangala, Bellandur, Cooke Town | 4 / 8 | 1 / 1 |
| ₹25,000–40,000 | family | parks + essentials | Hsr Layout, Frazer Town, Koramangala, Cooke Town, Bellandur | 4 / 8 | 1 / 1 |
| ₹25,000–40,000 | family | commute | Hsr Layout, Cooke Town, Frazer Town, Bellandur, Thanisandra | 5 / 8 | 1 / 1 |
| ₹25,000–40,000 | family | commute + food | Hsr Layout, Koramangala, Frazer Town, Cooke Town, Bellandur | 4 / 8 | 1 / 1 |
| ₹25,000–40,000 | family | affordable + food | Hsr Layout, Cooke Town, Frazer Town, Koramangala, Bellandur | 4 / 8 | 1 / 1 |
| ₹25,000–40,000 | family | affordable + essentials | Hsr Layout, Cooke Town, Frazer Town, Koramangala, Thanisandra | 4 / 8 | 1 / 1 |
| ₹25,000–40,000 | family | (none) | Hsr Layout, Cooke Town, Frazer Town, Bellandur, Thanisandra | 5 / 8 | 1 / 1 |
| ₹40,000–60,000 | student | affordable | Hebbal, Jogupalya, Kalyan Nagar, Sampangiram Nagar, Amarjyoti Layout | 5 / 8 | 4 / 4 |
| ₹40,000–60,000 | student | food | Ashok Nagar, Kalyan Nagar, Jogupalya, Sampangiram Nagar, Amarjyoti Layout | 4 / 8 | 4 / 4 |
| ₹40,000–60,000 | student | food + parks | Ashok Nagar, Jogupalya, Kalyan Nagar, Sampangiram Nagar, Hebbal | 4 / 8 | 4 / 4 |
| ₹40,000–60,000 | student | parks + essentials | Jogupalya, Ashok Nagar, Kalyan Nagar, Sampangiram Nagar, Hebbal | 4 / 8 | 4 / 4 |
| ₹40,000–60,000 | student | commute | Hebbal, Jogupalya, Kalyan Nagar, Sampangiram Nagar, Ashok Nagar | 4 / 8 | 4 / 4 |
| ₹40,000–60,000 | student | commute + food | Ashok Nagar, Kalyan Nagar, Jogupalya, Sampangiram Nagar, Amarjyoti Layout | 4 / 8 | 4 / 4 |
| ₹40,000–60,000 | student | affordable + food | Kalyan Nagar, Ashok Nagar, Jogupalya, Hebbal, Sampangiram Nagar | 4 / 8 | 4 / 4 |
| ₹40,000–60,000 | student | affordable + essentials | Jogupalya, Ashok Nagar, Kalyan Nagar, Hebbal, Sampangiram Nagar | 4 / 8 | 4 / 4 |
| ₹40,000–60,000 | student | (none) | Hebbal, Jogupalya, Kalyan Nagar, Sampangiram Nagar, Ashok Nagar | 4 / 8 | 4 / 4 |
| ₹40,000–60,000 | family | affordable | Hebbal, Jogupalya, Kalyan Nagar, Sampangiram Nagar, Ashok Nagar | 5 / 8 | 4 / 4 |
| ₹40,000–60,000 | family | food | Ashok Nagar, Kalyan Nagar, Jogupalya, Sampangiram Nagar, Hebbal | 5 / 8 | 4 / 4 |
| ₹40,000–60,000 | family | food + parks | Ashok Nagar, Jogupalya, Kalyan Nagar, Hebbal, Sampangiram Nagar | 5 / 8 | 4 / 4 |
| ₹40,000–60,000 | family | parks + essentials | Jogupalya, Ashok Nagar, Kalyan Nagar, Hebbal, Sampangiram Nagar | 5 / 8 | 4 / 4 |
| ₹40,000–60,000 | family | commute | Hebbal, Jogupalya, Kalyan Nagar, Sampangiram Nagar, Ashok Nagar | 5 / 8 | 4 / 4 |
| ₹40,000–60,000 | family | commute + food | Ashok Nagar, Kalyan Nagar, Jogupalya, Sampangiram Nagar, Hebbal | 5 / 8 | 4 / 4 |
| ₹40,000–60,000 | family | affordable + food | Ashok Nagar, Kalyan Nagar, Jogupalya, Hebbal, Sampangiram Nagar | 5 / 8 | 4 / 4 |
| ₹40,000–60,000 | family | affordable + essentials | Jogupalya, Ashok Nagar, Hebbal, Kalyan Nagar, Sampangiram Nagar | 5 / 8 | 4 / 4 |
| ₹40,000–60,000 | family | (none) | Hebbal, Jogupalya, Kalyan Nagar, Sampangiram Nagar, Ashok Nagar | 5 / 8 | 4 / 4 |

### Commute + amenity: amenity alone (implemented) vs mean with neutral 50 (alternative)

| Budget | Household | Top 5, amenity alone | Top 5, mean with 50 | Overlap@10 |
|---|---|---|---|---|
| ₹0–15,000 | student | Btm Layout, J. P. Nagar, Electronics City, Rajajinagar, Munnekollal | Btm Layout, J. P. Nagar, Electronics City, Rajajinagar, Munnekollal | 7 |
| ₹0–15,000 | professional | Btm Layout, J. P. Nagar, Electronics City, Rajajinagar, Munnekollal | Btm Layout, J. P. Nagar, Electronics City, Rajajinagar, Kaggadasapura | 7 |
| ₹0–15,000 | couple | Btm Layout, J. P. Nagar, Electronics City, Rajajinagar, Munnekollal | Btm Layout, J. P. Nagar, Electronics City, Rajajinagar, Kaggadasapura | 7 |
| ₹0–15,000 | family | Btm Layout, J. P. Nagar, Electronics City, Rajajinagar, Munnekollal | Btm Layout, J. P. Nagar, Electronics City, Rajajinagar, Kadugodi | 7 |
| ₹15,000–25,000 | student | Indira Nagar, Marathahalli, Mahadevapura, Electronic City Phase 1, Krishnarajapura | Indira Nagar, Mahadevapura, Marathahalli, Electronic City Phase 1, Krishnarajapura | 10 |
| ₹15,000–25,000 | professional | Indira Nagar, Marathahalli, Mahadevapura, Electronic City Phase 1, Krishnarajapura | Indira Nagar, Mahadevapura, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 10 |
| ₹15,000–25,000 | couple | Indira Nagar, Marathahalli, Mahadevapura, Electronic City Phase 1, Krishnarajapura | Indira Nagar, Mahadevapura, Marathahalli, Krishnarajapura, Whitefield Hope Farm Junction | 10 |
| ₹15,000–25,000 | family | Indira Nagar, Mahadevapura, Marathahalli, Electronic City Phase 1, Krishnarajapura | Indira Nagar, Mahadevapura, Marathahalli, Krishnarajapura, Electronic City Phase 1 | 10 |
| ₹25,000–40,000 | student | Hsr Layout, Koramangala, Frazer Town, Cooke Town, Bellandur | Hsr Layout, Frazer Town, Cooke Town, Koramangala, Bellandur | 8 |
| ₹25,000–40,000 | professional | Hsr Layout, Koramangala, Frazer Town, Cooke Town, Bellandur | Hsr Layout, Frazer Town, Cooke Town, Koramangala, Bellandur | 8 |
| ₹25,000–40,000 | couple | Hsr Layout, Koramangala, Frazer Town, Cooke Town, Bellandur | Hsr Layout, Frazer Town, Cooke Town, Koramangala, Bellandur | 8 |
| ₹25,000–40,000 | family | Hsr Layout, Koramangala, Frazer Town, Cooke Town, Bellandur | Hsr Layout, Frazer Town, Cooke Town, Koramangala, Bellandur | 8 |
| ₹40,000–60,000 | student | Ashok Nagar, Kalyan Nagar, Jogupalya, Sampangiram Nagar, Amarjyoti Layout | Ashok Nagar, Kalyan Nagar, Jogupalya, Hebbal, Sampangiram Nagar | 8 |
| ₹40,000–60,000 | professional | Ashok Nagar, Kalyan Nagar, Jogupalya, Sampangiram Nagar, Hebbal | Ashok Nagar, Kalyan Nagar, Jogupalya, Hebbal, Sampangiram Nagar | 8 |
| ₹40,000–60,000 | couple | Ashok Nagar, Kalyan Nagar, Jogupalya, Sampangiram Nagar, Hebbal | Ashok Nagar, Kalyan Nagar, Jogupalya, Hebbal, Sampangiram Nagar | 8 |
| ₹40,000–60,000 | family | Ashok Nagar, Kalyan Nagar, Jogupalya, Sampangiram Nagar, Hebbal | Ashok Nagar, Kalyan Nagar, Jogupalya, Hebbal, Sampangiram Nagar | 8 |

## Part B: geographic matching (simulation only)

Bonus variants: **group** (existing, 35 points to members of the group the destination names), **distance** `35 × clamp((10 − d)/7, 0, 1)` on straight-line km to the locality anchor (0 without an anchor), **hybrid** `max(group, distance)`, **nearest_group** (the 3 km / 2× landmark rule applied to the point). Priority: affordable.

### Manyata Tech Park — ₹15,000–40,000, professional

Source: OSM bus stop 'Manyata Embassy Business Park'. Resolves to group by name: `hebbal`; nearest-group rule gives `hebbal`. 18 candidates, 5 without an anchor.

| Variant | Top 5 | Unanchored in top 10 | Within 10 km in top 10 |
|---|---|---|---|
| none | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 2 | 4 |
| group | Thanisandra, Hbr Layout, Hsr Layout, Mahadevapura, Indira Nagar | 2 | 5 |
| distance | Thanisandra, Hbr Layout, Cooke Town, Banaswadi, Frazer Town | 1 | 7 |
| hybrid | Thanisandra, Hbr Layout, Cooke Town, Banaswadi, Frazer Town | 1 | 7 |
| nearest_group | Thanisandra, Hbr Layout, Hsr Layout, Mahadevapura, Indira Nagar | 2 | 5 |

Hybrid vs group, top-10 moves: Cooke Town 10→3, Banaswadi 12→4, Frazer Town 13→5, Hsr Layout 3→6, Indira Nagar 5→7, Mahadevapura 4→8, Marathahalli 6→9, Krishnarajapura 7→10.

### Manyata Tech Park — ₹0–25,000, student

Source: OSM bus stop 'Manyata Embassy Business Park'. Resolves to group by name: `hebbal`; nearest-group rule gives `hebbal`. 17 candidates, 6 without an anchor.

| Variant | Top 5 | Unanchored in top 10 | Within 10 km in top 10 |
|---|---|---|---|
| none | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 2 |
| group | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 2 |
| distance | Banaswadi, Indira Nagar, Mahadevapura, Marathahalli, Kaggadasapura | 3 | 4 |
| hybrid | Banaswadi, Indira Nagar, Mahadevapura, Marathahalli, Kaggadasapura | 3 | 4 |
| nearest_group | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 2 |

Hybrid vs group, top-10 moves: Banaswadi 11→1, Mahadevapura 1→3, Marathahalli 3→4, Kaggadasapura 13→5, Btm Layout 4→6, Krishnarajapura 5→7, Electronics City 6→8, Kadugodi 7→9, Whitefield Hope Farm Junction 8→10.

### Electronic City Phase 1 — ₹15,000–40,000, professional

Source: locality anchor. Resolves to group by name: `electronic_city`; nearest-group rule gives `electronic_city`. 18 candidates, 5 without an anchor.

| Variant | Top 5 | Unanchored in top 10 | Within 10 km in top 10 |
|---|---|---|---|
| none | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 2 | 2 |
| group | Electronic City Phase 1, Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli | 2 | 2 |
| distance | Electronic City Phase 1, Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli | 2 | 3 |
| hybrid | Electronic City Phase 1, Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli | 2 | 3 |
| nearest_group | Electronic City Phase 1, Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli | 2 | 2 |

Hybrid vs group, top-10 moves: Bellandur 13→8, Cooke Town 8→9, Whitefield 9→10.

### Electronic City Phase 1 — ₹0–25,000, student

Source: locality anchor. Resolves to group by name: `electronic_city`; nearest-group rule gives `electronic_city`. 17 candidates, 6 without an anchor.

| Variant | Top 5 | Unanchored in top 10 | Within 10 km in top 10 |
|---|---|---|---|
| none | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 3 |
| group | Electronics City, Electronic City Phase 1, Mahadevapura, Indira Nagar, Marathahalli | 3 | 3 |
| distance | Electronic City Phase 1, Mahadevapura, Indira Nagar, Btm Layout, Marathahalli | 3 | 3 |
| hybrid | Electronics City, Electronic City Phase 1, Mahadevapura, Indira Nagar, Btm Layout | 3 | 3 |
| nearest_group | Electronics City, Electronic City Phase 1, Mahadevapura, Indira Nagar, Marathahalli | 3 | 3 |

Hybrid vs group, top-10 moves: Btm Layout 6→5, Marathahalli 5→6.

### ITPL Whitefield — ₹15,000–40,000, professional

Source: OSM bus stop 'ITPL'. Resolves to group by name: `whitefield`; nearest-group rule gives `whitefield`. 18 candidates, 5 without an anchor.

| Variant | Top 5 | Unanchored in top 10 | Within 10 km in top 10 |
|---|---|---|---|
| none | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 2 | 4 |
| group | Mahadevapura, Krishnarajapura, Whitefield Hope Farm Junction, Whitefield, Itpl | 3 | 3 |
| distance | Mahadevapura, Whitefield, Marathahalli, Hsr Layout, Indira Nagar | 2 | 5 |
| hybrid | Mahadevapura, Krishnarajapura, Whitefield Hope Farm Junction, Whitefield, Marathahalli | 3 | 4 |
| nearest_group | Mahadevapura, Krishnarajapura, Whitefield Hope Farm Junction, Whitefield, Itpl | 3 | 3 |

Hybrid vs group, top-10 moves: Marathahalli 8→5, Itpl 5→6, Hsr Layout 6→7, Indira Nagar 7→8, Bellandur 14→9, Electronic City Phase 1 9→10.

### ITPL Whitefield — ₹0–25,000, student

Source: OSM bus stop 'ITPL'. Resolves to group by name: `whitefield`; nearest-group rule gives `whitefield`. 17 candidates, 6 without an anchor.

| Variant | Top 5 | Unanchored in top 10 | Within 10 km in top 10 |
|---|---|---|---|
| none | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 3 |
| group | Mahadevapura, Krishnarajapura, Kadugodi, Whitefield Hope Farm Junction, Whitefield | 3 | 4 |
| distance | Kadugodi, Mahadevapura, Whitefield, Marathahalli, Kaggadasapura | 3 | 5 |
| hybrid | Mahadevapura, Krishnarajapura, Kadugodi, Whitefield Hope Farm Junction, Whitefield | 3 | 5 |
| nearest_group | Mahadevapura, Krishnarajapura, Kadugodi, Whitefield Hope Farm Junction, Whitefield | 3 | 4 |

Hybrid vs group, top-10 moves: Marathahalli 7→6, Kaggadasapura 13→7, Indira Nagar 6→8, Btm Layout 8→9, Electronics City 9→10.

### Koramangala — ₹15,000–40,000, professional

Source: locality anchor. Resolves to group by name: `koramangala`; nearest-group rule gives `koramangala`. 18 candidates, 5 without an anchor.

| Variant | Top 5 | Unanchored in top 10 | Within 10 km in top 10 |
|---|---|---|---|
| none | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 2 | 6 |
| group | Hsr Layout, Koramangala, Mahadevapura, Indira Nagar, Marathahalli | 2 | 6 |
| distance | Hsr Layout, Indira Nagar, Koramangala, Mahadevapura, Marathahalli | 2 | 8 |
| hybrid | Hsr Layout, Indira Nagar, Koramangala, Mahadevapura, Marathahalli | 2 | 8 |
| nearest_group | Hsr Layout, Koramangala, Mahadevapura, Indira Nagar, Marathahalli | 2 | 6 |

Hybrid vs group, top-10 moves: Indira Nagar 4→2, Koramangala 2→3, Mahadevapura 3→4, Bellandur 14→6, Frazer Town 12→7, Cooke Town 9→8, Krishnarajapura 6→9, Whitefield Hope Farm Junction 7→10.

### Koramangala — ₹0–25,000, student

Source: locality anchor. Resolves to group by name: `koramangala`; nearest-group rule gives `koramangala`. 17 candidates, 6 without an anchor.

| Variant | Top 5 | Unanchored in top 10 | Within 10 km in top 10 |
|---|---|---|---|
| none | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 5 |
| group | Btm Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 3 | 5 |
| distance | Btm Layout, Indira Nagar, J. P. Nagar, Marathahalli, Mahadevapura | 2 | 7 |
| hybrid | Btm Layout, Indira Nagar, J. P. Nagar, Marathahalli, Mahadevapura | 2 | 7 |
| nearest_group | Btm Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 3 | 5 |

Hybrid vs group, top-10 moves: Indira Nagar 3→2, J. P. Nagar 10→3, Mahadevapura 2→5, Kaggadasapura 13→6, Banaswadi 11→7, Krishnarajapura 5→8, Electronics City 6→9, Kadugodi 7→10.

### Ecospace (Bellandur ORR) — ₹15,000–40,000, professional

Source: OSM bus stop 'Ecospace'. Resolves to group by name: `None`; nearest-group rule gives `None`. 18 candidates, 5 without an anchor.

| Variant | Top 5 | Unanchored in top 10 | Within 10 km in top 10 |
|---|---|---|---|
| none | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 2 | 6 |
| group | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 2 | 6 |
| distance | Hsr Layout, Marathahalli, Bellandur, Mahadevapura, Indira Nagar | 2 | 8 |
| hybrid | Hsr Layout, Marathahalli, Bellandur, Mahadevapura, Indira Nagar | 2 | 8 |
| nearest_group | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 2 | 6 |

Hybrid vs group, top-10 moves: Marathahalli 4→2, Bellandur 13→3, Mahadevapura 2→4, Indira Nagar 3→5, Koramangala 18→6, Whitefield 9→8, Krishnarajapura 5→9, Whitefield Hope Farm Junction 6→10.

### Ecospace (Bellandur ORR) — ₹0–25,000, student

Source: OSM bus stop 'Ecospace'. Resolves to group by name: `None`; nearest-group rule gives `None`. 17 candidates, 6 without an anchor.

| Variant | Top 5 | Unanchored in top 10 | Within 10 km in top 10 |
|---|---|---|---|
| none | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 6 |
| group | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 6 |
| distance | Marathahalli, Mahadevapura, Indira Nagar, Kaggadasapura, Btm Layout | 2 | 8 |
| hybrid | Marathahalli, Mahadevapura, Indira Nagar, Kaggadasapura, Btm Layout | 2 | 8 |
| nearest_group | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 6 |

Hybrid vs group, top-10 moves: Marathahalli 3→1, Mahadevapura 1→2, Indira Nagar 2→3, Kaggadasapura 13→4, Btm Layout 4→5, Electronic City Phase 1 9→6, Whitefield 12→7, J. P. Nagar 10→8, Krishnarajapura 5→9, Electronics City 6→10.

### Bagmane Tech Park — ₹15,000–40,000, professional

Source: OSM bus stop 'Bagmane Tech Park'. Resolves to group by name: `None`; nearest-group rule gives `None`. 18 candidates, 5 without an anchor.

| Variant | Top 5 | Unanchored in top 10 | Within 10 km in top 10 |
|---|---|---|---|
| none | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 2 | 6 |
| group | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 2 | 6 |
| distance | Mahadevapura, Indira Nagar, Hsr Layout, Marathahalli, Banaswadi | 0 | 10 |
| hybrid | Mahadevapura, Indira Nagar, Hsr Layout, Marathahalli, Banaswadi | 0 | 10 |
| nearest_group | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 2 | 6 |

Hybrid vs group, top-10 moves: Mahadevapura 2→1, Indira Nagar 3→2, Hsr Layout 1→3, Banaswadi 10→5, Cooke Town 8→6, Frazer Town 11→7, Bellandur 13→8, Koramangala 18→9, Hbr Layout 16→10.

### Bagmane Tech Park — ₹0–25,000, student

Source: OSM bus stop 'Bagmane Tech Park'. Resolves to group by name: `None`; nearest-group rule gives `None`. 17 candidates, 6 without an anchor.

| Variant | Top 5 | Unanchored in top 10 | Within 10 km in top 10 |
|---|---|---|---|
| none | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 4 |
| group | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 4 |
| distance | Mahadevapura, Indira Nagar, Kaggadasapura, Banaswadi, Marathahalli | 3 | 6 |
| hybrid | Mahadevapura, Indira Nagar, Kaggadasapura, Banaswadi, Marathahalli | 3 | 6 |
| nearest_group | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 4 |

Hybrid vs group, top-10 moves: Kaggadasapura 13→3, Banaswadi 11→4, Marathahalli 3→5, Btm Layout 4→6, Krishnarajapura 5→7, Electronics City 6→8, Kadugodi 7→9, Whitefield Hope Farm Junction 8→10.

### Christ University — ₹15,000–40,000, professional

Source: OSM college way/38774082. Resolves to group by name: `None`; nearest-group rule gives `koramangala`. 18 candidates, 5 without an anchor.

| Variant | Top 5 | Unanchored in top 10 | Within 10 km in top 10 |
|---|---|---|---|
| none | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 2 | 3 |
| group | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 2 | 3 |
| distance | Hsr Layout, Indira Nagar, Koramangala, Mahadevapura, Frazer Town | 2 | 6 |
| hybrid | Hsr Layout, Indira Nagar, Koramangala, Mahadevapura, Frazer Town | 2 | 6 |
| nearest_group | Hsr Layout, Koramangala, Mahadevapura, Indira Nagar, Marathahalli | 2 | 4 |

Hybrid vs group, top-10 moves: Indira Nagar 3→2, Koramangala 18→3, Mahadevapura 2→4, Frazer Town 11→5, Cooke Town 8→6, Marathahalli 4→7, Bellandur 13→8, Krishnarajapura 5→9, Whitefield Hope Farm Junction 6→10.

### Christ University — ₹0–25,000, student

Source: OSM college way/38774082. Resolves to group by name: `None`; nearest-group rule gives `koramangala`. 17 candidates, 6 without an anchor.

| Variant | Top 5 | Unanchored in top 10 | Within 10 km in top 10 |
|---|---|---|---|
| none | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 3 |
| group | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 3 |
| distance | Btm Layout, J. P. Nagar, Indira Nagar, Mahadevapura, Rajajinagar | 2 | 5 |
| hybrid | Btm Layout, J. P. Nagar, Indira Nagar, Mahadevapura, Rajajinagar | 2 | 5 |
| nearest_group | Btm Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 3 | 3 |

Hybrid vs group, top-10 moves: Btm Layout 4→1, J. P. Nagar 10→2, Indira Nagar 2→3, Mahadevapura 1→4, Rajajinagar 17→5, Marathahalli 3→6, Kaggadasapura 13→7, Krishnarajapura 5→8, Electronics City 6→9, Kadugodi 7→10.

### MG Road metro — ₹15,000–40,000, professional

Source: NIVAAS metro list 'MG Road'. Resolves to group by name: `None`; nearest-group rule gives `None`. 18 candidates, 5 without an anchor.

| Variant | Top 5 | Unanchored in top 10 | Within 10 km in top 10 |
|---|---|---|---|
| none | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 2 | 5 |
| group | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 2 | 5 |
| distance | Indira Nagar, Frazer Town, Hsr Layout, Cooke Town, Koramangala | 1 | 8 |
| hybrid | Indira Nagar, Frazer Town, Hsr Layout, Cooke Town, Koramangala | 1 | 8 |
| nearest_group | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 2 | 5 |

Hybrid vs group, top-10 moves: Indira Nagar 3→1, Frazer Town 11→2, Hsr Layout 1→3, Cooke Town 8→4, Koramangala 18→5, Mahadevapura 2→6, Banaswadi 10→7, Hbr Layout 16→8, Marathahalli 4→9, Krishnarajapura 5→10.

### MG Road metro — ₹0–25,000, student

Source: NIVAAS metro list 'MG Road'. Resolves to group by name: `None`; nearest-group rule gives `None`. 17 candidates, 6 without an anchor.

| Variant | Top 5 | Unanchored in top 10 | Within 10 km in top 10 |
|---|---|---|---|
| none | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 4 |
| group | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 4 |
| distance | Indira Nagar, Rajajinagar, Btm Layout, Banaswadi, Mahadevapura | 2 | 7 |
| hybrid | Indira Nagar, Rajajinagar, Btm Layout, Banaswadi, Mahadevapura | 2 | 7 |
| nearest_group | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 4 |

Hybrid vs group, top-10 moves: Indira Nagar 2→1, Rajajinagar 17→2, Btm Layout 4→3, Banaswadi 11→4, Mahadevapura 1→5, J. P. Nagar 10→6, Kaggadasapura 13→7, Marathahalli 3→8, Krishnarajapura 5→9, Electronics City 6→10.

### Indian Institute of Science — ₹15,000–40,000, professional

Source: OSM college relation/9676004. Resolves to group by name: `None`; nearest-group rule gives `None`. 18 candidates, 5 without an anchor.

| Variant | Top 5 | Unanchored in top 10 | Within 10 km in top 10 |
|---|---|---|---|
| none | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 2 | 3 |
| group | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 2 | 3 |
| distance | Hsr Layout, Frazer Town, Cooke Town, Mahadevapura, Indira Nagar | 2 | 5 |
| hybrid | Hsr Layout, Frazer Town, Cooke Town, Mahadevapura, Indira Nagar | 2 | 5 |
| nearest_group | Hsr Layout, Mahadevapura, Indira Nagar, Marathahalli, Krishnarajapura | 2 | 3 |

Hybrid vs group, top-10 moves: Frazer Town 11→2, Cooke Town 8→3, Mahadevapura 2→4, Indira Nagar 3→5, Hbr Layout 16→6, Thanisandra 14→7, Marathahalli 4→8, Krishnarajapura 5→9, Whitefield Hope Farm Junction 6→10.

### Indian Institute of Science — ₹0–25,000, student

Source: OSM college relation/9676004. Resolves to group by name: `None`; nearest-group rule gives `None`. 17 candidates, 6 without an anchor.

| Variant | Top 5 | Unanchored in top 10 | Within 10 km in top 10 |
|---|---|---|---|
| none | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 1 |
| group | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 1 |
| distance | Rajajinagar, Mahadevapura, Indira Nagar, Marathahalli, Btm Layout | 3 | 3 |
| hybrid | Rajajinagar, Mahadevapura, Indira Nagar, Marathahalli, Btm Layout | 3 | 3 |
| nearest_group | Mahadevapura, Indira Nagar, Marathahalli, Btm Layout, Krishnarajapura | 3 | 1 |

Hybrid vs group, top-10 moves: Rajajinagar 17→1, Mahadevapura 1→2, Indira Nagar 2→3, Marathahalli 3→4, Btm Layout 4→5, Krishnarajapura 5→6, Banaswadi 11→7, Electronics City 6→8, Kadugodi 7→9, Whitefield Hope Farm Junction 8→10.

## Part C: every place a user can type (simulation only)

All 3,319 named OpenStreetMap places in the destination catalogue with coordinates that do not already resolve to a work-area group by name (85 railway station, 128 metro station, 1,417 school, 1,094 hospital, 595 college or university), each in the scenarios 15000-40000 professional, 0-25000 student, priority affordable. The nearest-group rule assigns a group to 996 of them.

| Variant | Mean top-5 kept (of 5) | Top 5 changed | Unanchored in top 10 (mean) | Worst rank jump | Mean worst jump |
|---|---|---|---|---|---|
| none | 5.0 | 0% | 2.5 | 0 | 0.0 |
| nearest_group | 4.61 | 27% | 2.54 | 16 | 2.63 |
| distance | 3.46 | 85% | 2.18 | 16 | 9.98 |

### Recommendation for geocoded destinations

**Adopt the nearest-group rule; do not adopt distance or hybrid scoring.** A geocoded destination that lies within 3 km of an anchored member of a work-area group, with the next group at least twice as far, is treated as that group, and the existing 35-point group bonus applies exactly as it does for a named group. Otherwise no work-area bonus applies (today's behaviour for every geocoded destination), and straight-line distances are shown for information only.

- *Fair to unanchored localities.* The bonus follows group membership, which needs no anchor, so unanchored members gain it like anchored ones: unanchored localities in the top 10 stay at 2.54 (none: 2.5). Distance scoring cannot score a locality without an anchor and drops them to 2.18; an imputed distance would be invented data.
- *Proportionate.* It changes the top 5 for 27% of places, against 85% for distance, whose mean worst move is 9.98 places.
- *No new formula.* It reuses the reviewed group bonus and the 3 km / 2× rule the landmark resolver already applies to named workplaces; nothing is weighted by straight-line distance, which in Bengaluru is a poor proxy for travel time.
- *Limitation.* A destination outside every group's reach (for example IISc or MG Road) still gets no bonus. That is honest: NIVAAS has no travel-time model to say what is near it.

Not implemented: enabling it changes rankings and needs the product owner's approval. The change is confined to `places.resolve_destination` (set the destination's group from the rule), and the explanation would read "near the X work-area group".

