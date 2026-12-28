/**
 * What the rental listings are, and how old: the one place the frontend states it.
 * The API's timestamps say when the listings were imported, so they are never shown
 * as the date of the rents. Evidence: THIRD_PARTY_NOTICES.md. If the listings are
 * replaced, change this and backend/app/services/rent_data.py together.
 */
export const RENT_DATE = "June 2021";
export const RENT_SOURCE =
    "Source: a Kaggle dataset of Makaan.com listings, published in June 2021 and imported into NIVAAS in August 2026.";
export const RENT_HISTORICAL = "Rents are historical asking rents from June 2021 data, not current market prices.";
