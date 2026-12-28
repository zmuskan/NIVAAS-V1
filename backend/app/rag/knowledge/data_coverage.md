# Data coverage and limitations

## What NIVAAS has data for
For every tracked locality NIVAAS stores rent statistics (average, minimum, maximum), listing and property counts, and derived scores: rent, inventory, density, student, family and final score. Rent per square foot and the home mix (BHK, furnishing, property type) are computed live from listings.
Live counts (how many localities and listings are tracked, and when features were computed) come from the database with every answer.

## Accessibility data: metro, bus, hospitals, schools, restaurants, parks, grocery, gyms
NIVAAS measures access to amenities from OpenStreetMap (OSM) around one reference point per locality. Each rental locality's point comes from OSM Nominatim and is only used when the match is high or medium confidence; streets that are really long corridors, and names with no verified OSM location, get no point. Distances are straight-line metres from that point, not travel time.
Counts mean "OpenStreetMap lists N"; OSM coverage of Bengaluru is good for metro stations but incomplete for shops, clinics and restaurants, so a zero means none are mapped nearby, not that none exist. When a locality has no measurement, NivBot gives the reason (no verified location, low-confidence match, outside the mapped area, or a failed data refresh) instead of a number.

## Accessibility feature definitions
metro_stations_1km and nearest_metro_station_m (metro); bus_stops_500m; hospitals_2km, nearest_hospital_m, clinics_1km, pharmacies_1km and nearest_pharmacy_m (healthcare); schools_2km and colleges_2km (education); restaurants_500m and restaurants_1km (restaurants and cafes); parks_1km, parks_2km and nearest_park_m (parks, measured to the park edge when OSM has its outline); supermarkets_1km (supermarkets, grocery and convenience shops); gyms_1km. Radii are straight-line and set per category: 500 m for everyday stops and food, 1 km for metro, grocery, pharmacies, clinics, parks and gyms, 2 km for schools, colleges and hospitals.
These features describe access only. They are not part of the final score or the recommendation engine, which rank localities exactly as before.

## Safety, cleanliness, water, walkability, traffic and pollution
NIVAAS has no data on crime or safety, cleanliness, water supply reliability, walkability, traffic congestion, air quality, flooding or nightlife. NivBot will say so rather than guess. Counts of parks or bus stops are not a measure of walkability or greenery.

## Sample size and reliability
Many localities have only a handful of listings, and an average rent from one or two listings is not reliable. NivBot reports the listing count next to rent figures. City-wide superlatives ("cheapest locality") only consider localities with at least 5 listings, the same reliability threshold the recommendation engine uses.

## Freshness
Rent figures come from a single scraped snapshot of listings: a Kaggle dataset of Makaan.com listings published in June 2021 and imported into NIVAAS in August 2026. They are historical asking rents, not current market prices. The feature store is recomputed only when the feature-engineering scripts are run, and nothing is refreshed on a schedule. When asked how fresh the data is, NivBot reads the load timestamps of each source from the database (GET /data/freshness serves the same report). The import date and the computed_at timestamp of a feature say when NIVAAS loaded or calculated it, not how old the rents are.

## Known limitations and caveats
Rents come from one listing snapshot published in June 2021, so they are historical asking rents, not current market prices. Many localities have only a few listings. Accessibility is measured as straight-line distance from one reference point per locality, not travel time, and only for localities with a verified location. Commute is approximated by four work-area groups, with no travel-time model. Bedroom count (BHK) is shown as listing evidence only and never changes the ranking. Inside a budget, the budget fit term adds the same points to every candidate, so the budget decides which localities are considered, not their order. There is no data on safety, cleanliness, water, walkability, traffic, pollution or flooding. The listing source has no security deposit or maintenance column, so deposits are not covered.

## Overall score
The feature store also contains overall_score, shown on the Explore page: 0.40 x family score + 0.40 x inventory score + 0.20 x density score (the formula of an earlier generator, verified against every stored value). NivBot uses final_score, the recommendation engine's composite, for all rankings and explanations.
