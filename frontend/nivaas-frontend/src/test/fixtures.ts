import { vi } from "vitest";

import type {
    LocalityDetail,
    LocalityList,
    LocalitySummary,
    NivBotResponse,
    RecommendationOptions,
    RecommendationResult,
} from "@/lib/api";

/** Fixtures are shaped like real API responses; the values are test data, not NIVAAS figures. */

export function summary(over: Partial<LocalitySummary> & { locality: string }): LocalitySummary {
    return {
        avg_rent: 20000,
        listing_count: 10,
        overall_score: 50,
        final_score: 60,
        final_rank: 1,
        rank_total: 3,
        reliable_sample: true,
        has_location: true,
        nearest_metro_station_m: 1000,
        hospitals_2km: 5,
        supermarkets_1km: 3,
        parks_1km: 2,
        ...over,
    };
}

/** A /localities response; the threshold is the backend's MIN_RELIABLE_LISTINGS. */
export function list(items: LocalitySummary[], min_reliable_listings = 5): LocalityList {
    return { items, total: items.length, min_reliable_listings };
}

export function detail(over: Partial<LocalityDetail> & { name: string }): LocalityDetail {
    return {
        min_rent: 10000,
        avg_rent: 20000,
        median_rent: 19000,
        max_rent: 30000,
        listing_count: 10,
        property_count: 9,
        reliable_sample: true,
        min_reliable_listings: 5,
        overall_score: 50,
        final_score: 60,
        final_rank: 1,
        rank_total: 3,
        rent_score: 60,
        inventory_score: 60,
        density_score: 60,
        student_score: 60,
        family_score: 60,
        family_score_is_inventory_copy: true,
        final_score_components: [
            { feature: "rent_score", weight: 0.3, value: 60, points: 18 },
            { feature: "inventory_score", weight: 0.2, value: 60, points: 12 },
            { feature: "density_score", weight: 0.2, value: 60, points: 12 },
            { feature: "student_score", weight: 0.15, value: 60, points: 9 },
            { feature: "family_score", weight: 0.15, value: 60, points: 9 },
        ],
        accessibility: [
            {
                feature: "nearest_metro_station_m",
                topic: "metro",
                label: "nearest mapped metro station",
                unit: "m",
                value: 1200,
                status: "ok",
                reason: null,
                as_of: "2026-12-12",
            },
            {
                feature: "gyms_1km",
                topic: "gyms",
                label: "mapped gyms within 1 km",
                unit: "count",
                value: null,
                status: "ingestion_failed",
                reason: "the latest OpenStreetMap refresh for this category failed",
                as_of: null,
            },
        ],
        final_score_expansion: { rent_score: 0.405, inventory_score: 0.395, density_score: 0.2 },
        location: null,
        features_computed_at: "2026-09-02",
        ...over,
    };
}

export const recommendation: RecommendationResult = {
    items: [
        {
            locality: "Alpha",
            rank: 1,
            min_rent: 10000,
            avg_rent: 15000,
            max_rent: 20000,
            listing_count: 12,
            final_score: 100,
            uncapped_score: 104.5,
            platform_score: 60,
            commute_bonus: 0,
            highlights: [],
            score_components: [
                { key: "platform", label: "Platform score", input: 60, weight: 0.25, points: 15, detail: "NIVAAS final score" },
                { key: "budget", label: "Budget fit", input: 100, weight: 0.2, points: 20, detail: "inside your range" },
            ],
        },
    ],
    total: 1,
    candidates: 7,
    work_area_group: null,
    not_considered: ["Metro, bus, hospitals, schools, parks, groceries and other amenities"],
};

export function chat(over: Partial<NivBotResponse> = {}): NivBotResponse {
    return {
        answer: "Alpha: average asking rent ₹15,000/month [E1].",
        intent: "locality_overview",
        localities: ["Alpha"],
        is_followup: false,
        citations: [
            {
                id: "E1",
                kind: "feature",
                group: "rent",
                locality: "Alpha",
                field: "avg_rent",
                label: "average asking rent",
                value: 15000,
                display: "₹15,000/month",
                source: "feature_store.locality_feature",
                source_label: "NIVAAS listing sample",
                as_of: null,
                note: null,
            },
        ],
        unavailable: [],
        grounded: true,
        provider: "deterministic",
        fallback_reason: null,
        state: {
            localities: ["Alpha"],
            intent: "locality_overview",
            attributes: ["rent"],
            budget_min: null,
            budget_max: null,
            budget_qualitative: false,
            lifestyle: null,
            priority: null,
            discussed: ["rent"],
            turns: 0,
            ranked: [],
        },
        ...over,
    };
}

/** A /recommend/options response; the detail strings stand in for the engine's own descriptions. */
export const options: RecommendationOptions = {
    work_areas: [{ key: "electronic_city", label: "Electronic City", localities: [] }],
    lifestyles: ["student", "family", "couple", "professional", "young professional"],
    priorities: ["affordable", "choices", "active", "quiet"],
    weights: {},
    not_considered: [],
    lifestyle_details: {
        student: "student score (70% rent score + 30% inventory score)",
        family: "family score (currently equal to the inventory score)",
        couple: "50% family score + 50% rental-activity score",
        professional: "60% rental-activity score + 40% inventory score",
        "young professional": "60% rental-activity score + 40% inventory score",
    },
    priority_details: {
        affordable: "rent score",
        choices: "inventory score",
        active: "rental-activity score",
        quiet: "100 minus rental-activity score",
    },
    default_priority: "choices",
    no_lifestyle_detail: "no lifestyle given (neutral 50)",
    neutral_fit: 50,
    min_listings: 5,
    min_listings_budget_cap: 60000,
    commute_bonus: 35,
};

type Route = (url: string, init?: RequestInit) => unknown;

/** Replace fetch with a router over path prefixes; returns the mock for call inspection. */
export function mockFetch(routes: Record<string, Route>) {
    const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const path = new URL(url).pathname;
        const key = Object.keys(routes)
            .sort((a, b) => b.length - a.length)
            .find((k) => path.startsWith(k));
        if (!key) return new Response(JSON.stringify({ detail: "Not Found" }), { status: 404 });
        const body = routes[key]!(url, init);
        if (body instanceof Response) return body;
        return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    });
    vi.stubGlobal("fetch", fn);
    return fn;
}
