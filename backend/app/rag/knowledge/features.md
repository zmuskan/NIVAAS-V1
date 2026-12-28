# Locality features

## Average, minimum and maximum rent
Source: backend/app/feature_engineering/generate_locality_features.py, stored in feature_store.locality_feature as avg_rent, min_rent and max_rent.
avg_rent is the mean monthly asking rent (INR) of all listings in core.listing whose property (core.property) belongs to the locality. min_rent and max_rent are the lowest and highest asking rents among those listings.
These are historical asking rents from scraped listings published in June 2021, not agreed rents or current prices, and a locality with few listings can have an unrepresentative average.

## Listing count and property count
Source: generate_locality_features.py, stored as listing_count and property_count.
listing_count is the number of rental listings for the locality. property_count is the number of distinct properties.
NivBot reports listing_count with rent figures so the sample size behind every average is visible.

## Rent score (affordability)
Source: backend/app/feature_engineering/generate_recommendation_features.py, stored as rent_score.
Formula: rent_score = 100 × (1 − avg_rent ÷ highest avg_rent among all tracked localities).
Higher means cheaper relative to the most expensive tracked locality. Because one very expensive locality sets the denominator, most localities score close to 100, so small differences in rent_score can still mean real rent differences.

## Inventory score (availability)
Source: generate_recommendation_features.py, stored as inventory_score.
Formula: inventory_score = min(listing_count × 3, 100).
It measures how many listings are available, capped at 100. It says nothing about property quality.

## Density score (rental activity)
Source: backend/app/feature_engineering/density_feature_generator.py, stored as density_score.
Formula: density_score = ln(1 + property_count) ÷ ln(1 + highest property_count among localities) × 100.
Important: this measures how many rental properties are listed in the locality (log-scaled). It is NOT population density, crowding or noise, and NIVAAS has no data on how busy or quiet a neighbourhood actually feels.

## Student score
Source: backend/app/feature_engineering/generate_lifestyle_scores.py, stored as student_score.
Formula: student_score = 0.70 × rent_score + 0.30 × inventory_score.
It favours cheap localities with available listings. It does not use colleges, transport or any student-specific amenity data.

## Family score
Source: generate_lifestyle_scores.py, stored as family_score.
Formula: family_score = inventory_score (a direct copy).
The family score currently equals the inventory score. It does not include schools, hospitals, parks or safety, because that data is not available.

## Rent per square foot
Source: computed live at question time from core.listing.rent_amount ÷ core.property.area_sqft (median across the locality's listings). It is not stored in the feature store.
The column analytics.locality_metrics.avg_rent_per_sqft exists but is not populated, so NivBot computes the median directly from listings.

## Home mix (BHK, furnishing, property type)
Source: computed live from core.property for the locality's listings: the most common BHK, the share of furnished, semi-furnished and unfurnished homes, and the most common property type.
