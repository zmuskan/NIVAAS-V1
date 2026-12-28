"""What the rental listings are, and how old: the one place the backend states it.

The database only records when the listings were imported. The dataset itself was
published in June 2021 (THIRD_PARTY_NOTICES.md has the evidence), so an import
timestamp must never be shown as the date of the rents. If the listings are ever
replaced, change these values and frontend/nivaas-frontend/src/lib/rentData.ts.
"""

DATASET_PUBLISHED = "June 2021"
IMPORTED = "August 2026"
SOURCE = "Kaggle dataset of Makaan.com listings"

# Completes "Rents shown are ...".
HISTORICAL_RENTS = (f"historical asking rents from a dataset published in {DATASET_PUBLISHED}, "
                    "not current market prices")
