# Scoring and ranking

## Final score (platform composite)
Source: backend/app/feature_engineering/generate_overall_scores.py, stored as final_score.
Formula: final_score = 0.30 × rent_score + 0.20 × inventory_score + 0.20 × density_score + 0.15 × student_score + 0.15 × family_score.
Rent therefore carries 30% directly, and more indirectly through student_score, which is itself 70% rent_score. Listing availability enters through inventory_score, family_score (equal to inventory_score) and student_score. NivBot's city-wide "rank" for a locality is its position when all tracked localities are sorted by final_score.
The website calls final_score the NIVAAS score: it is the stored score shown on the Explore, Compare and locality pages, and it is calculated the same way for everyone. It is different from the personalised match score of the recommendation engine. Accessibility features (metro, hospitals, parks and other amenities) are not part of the NIVAAS score.

## Why one locality ranks above another
A locality ranks higher on final_score when its weighted components add up to more. To explain a gap, compare each component's contribution: weight × component value. NivBot computes these contributions in code from the stored feature values. The language model never estimates them.
Typical drivers are listing availability (inventory_score is capped at 100 when a locality has 34 or more listings) and rent (rent_score).

## Recommendation engine (personalised ranking)
Source: backend/app/services/recommendation_service.py, the same engine behind POST /recommend.
Step 1, candidates: localities whose average listing rent lies within the requested budget range. When the maximum budget is below 60,000, localities with fewer than 5 listings are skipped.
Step 2, score: 0.25 × final_score + 0.20 × lifestyle score + 0.25 × priority score + 0.20 × budget fit + 0.10 × inventory_score, plus a commute bonus of 35 if the locality belongs to the work-area cluster. The result is clamped to 0-100.
Step 3, similarity: + 5 × cosine similarity between an ideal profile [100, 100, 100] and the locality's [lifestyle-relevant score, rent_score, inventory_score], clamped to 100.
The resulting number is the match score shown on the Find page. It depends on your budget, lifestyle, priority and work area, so the same locality can have a high NIVAAS score and a low match score. Accessibility features do not enter the match score.
NivBot calls this engine directly. It shows the engine's order and never re-ranks it.

## Budget fit
Source: recommendation_service.py.
Budget fit is 100 when the locality's average rent is inside the budget range. Below the minimum it is max(60, 100 − (min − avg) ÷ min × 40). Above the maximum it is max(0, 100 − (avg − max) ÷ max × 100).
In practice the engine's candidate query only admits localities whose average rent is inside the budget range, so every recommended locality gets a budget fit of 100. The 0.20 budget weight therefore adds the same 20 points to every candidate and does not change the order: the budget decides which localities are considered, not how they rank. This is a known, documented property of the current engine; alternative budget-fit formulas have been analysed offline and have not been adopted.
When a user says "limited budget" without a number, NivBot uses the median of locality average rents as the ceiling and says so in the answer.

## Lifestyle and priority mapping
Source: recommendation_service.py.
Lifestyle score: student uses student_score. Family uses family_score. Couple uses 0.5 × family_score + 0.5 × density_score. Young professional uses 0.6 × density_score + 0.4 × inventory_score. Otherwise it is 50.
Priority score: affordable uses rent_score. Choices uses inventory_score. Active uses density_score. Quiet uses 100 − density_score. Otherwise it is 50.
Because density_score measures rental activity, "quiet" here means fewer listed properties, not measured noise.

## Commute bonus
Source: recommendation_service.py, WORK_CLUSTERS.
If the user's work area (where their office or workplace is) is Whitefield, Electronic City, Koramangala or Hebbal, localities in that cluster get +35 before clamping. Examples: the Koramangala cluster contains Koramangala, Hsr Layout and Btm Layout. The Whitefield cluster contains Whitefield, Kadugodi, Mahadevapura, Krishnarajapura, Brookefield and others.
There is no travel-time or distance model. Commute is approximated only by these clusters.
