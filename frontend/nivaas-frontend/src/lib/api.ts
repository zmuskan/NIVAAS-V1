/**
 * The one HTTP client for the NIVAAS backend. Types mirror the FastAPI
 * response models (backend/app/schemas); every response is checked against
 * them at runtime (see validate.ts) before a page renders it.
 */

import {
    any,
    arr,
    bool,
    ContractError,
    nullable,
    num,
    obj,
    oneOf,
    optional,
    record,
    str,
    type Validator,
} from "@/lib/validate";

const BASE_URL = (import.meta.env.VITE_API_BASE_URL || "http://localhost:8000").replace(/\/$/, "");
const TIMEOUT_MS = Number(import.meta.env.VITE_API_TIMEOUT_MS) || 45_000;

export class ApiError extends Error {
    readonly status: number | null;

    constructor(message: string, status: number | null) {
        super(message);
        this.name = "ApiError";
        this.status = status;
    }
}

async function request<T>(path: string, parse: Validator<T>, init: RequestInit = {}, signal?: AbortSignal): Promise<T> {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort("timeout"), TIMEOUT_MS);
    signal?.addEventListener("abort", () => controller.abort(signal.reason));
    let response: Response;
    try {
        response = await fetch(`${BASE_URL}${path}`, {
            ...init,
            ...(init.body ? { headers: { "Content-Type": "application/json" } } : {}),
            signal: controller.signal,
        });
    } catch {
        if (controller.signal.reason === "timeout") {
            throw new ApiError("The server took too long to respond. Please try again.", null);
        }
        if (signal?.aborted) throw new ApiError("Request cancelled.", null);
        throw new ApiError("Could not reach the NIVAAS server. Check your connection and try again.", null);
    } finally {
        clearTimeout(timer);
    }
    if (!response.ok) {
        let detail: unknown = null;
        try {
            detail = (await response.json())?.detail;
        } catch {
            /* non-JSON error body */
        }
        const message =
            typeof detail === "string"
                ? detail
                : response.status === 422
                  ? "Some of the values sent were not accepted."
                  : response.status === 429
                    ? "Too many requests. Please wait a moment and try again."
                    : "Something went wrong on the server. Please try again.";
        throw new ApiError(message, response.status);
    }
    let body: unknown;
    try {
        body = await response.json();
    } catch {
        throw new ApiError("The server sent a response this page could not read.", response.status);
    }
    try {
        return parse(body);
    } catch (error) {
        if (error instanceof ContractError) {
            // The detail names the field, for developers; the user gets a plain message.
            console.error(`Unexpected response from ${path}: ${error.message}`);
            throw new ApiError("The server sent data in an unexpected format, so it is not shown.", response.status);
        }
        throw error;
    }
}

/* ------------------------------------------------------------ localities */

export type LocalitySummary = {
    locality: string;
    avg_rent: number | null;
    listing_count: number | null;
    overall_score: number | null;
    final_score: number | null;
    final_rank: number | null;
    rank_total: number;
    reliable_sample: boolean;
    has_location: boolean;
    nearest_metro_station_m: number | null;
    hospitals_2km: number | null;
    supermarkets_1km: number | null;
    parks_1km: number | null;
    /** v3 (optional: older servers omit them). From backend amenity_profile, the one source of labels. */
    amenity_measured?: boolean | undefined;
    lifestyle_labels?: string[] | undefined;
    highlights?: Highlight[] | undefined;
    has_anchor?: boolean | undefined;
};

/** A measured amenity fact; `label` is set when the locality earns the consumer label. */
export type Highlight = { category: string; label: string | null; fact: string };
export type AmenityFact = { category: string; title: string; fact: string | null; measured: boolean; label: string | null };

export type LocalityList = {
    items: LocalitySummary[];
    total: number;
    /** A locality with fewer listings has `reliable_sample` false. */
    min_reliable_listings: number;
};

export type ScoreTerm = { feature: string; weight: number; value: number | null; points: number | null };

export const ACCESS_STATUSES = [
    "ok",
    "zero_in_source",
    "missing_anchor",
    "low_confidence_anchor",
    "outside_coverage",
    "ingestion_failed",
    "not_computed",
] as const;
export type AccessStatus = (typeof ACCESS_STATUSES)[number];

/** Statuses whose value is a measurement (a zero here is a real zero in the mapped data). */
export const isMeasured = (status: AccessStatus) => status === "ok" || status === "zero_in_source";

export type AccessFeature = {
    feature: string;
    topic: string;
    label: string;
    unit: "count" | "m" | string;
    value: number | null;
    status: AccessStatus;
    reason: string | null;
    as_of: string | null;
};

export type LocalityDetail = {
    name: string;
    min_rent: number | null;
    avg_rent: number | null;
    median_rent: number | null;
    max_rent: number | null;
    listing_count: number | null;
    property_count: number | null;
    reliable_sample: boolean;
    min_reliable_listings: number;
    overall_score: number | null;
    final_score: number | null;
    final_rank: number | null;
    rank_total: number;
    rent_score: number | null;
    inventory_score: number | null;
    density_score: number | null;
    student_score: number | null;
    family_score: number | null;
    family_score_is_inventory_copy: boolean;
    /** final_score as weights on the base scores, while the family score copies inventory; else null. */
    final_score_expansion: Record<string, number> | null;
    final_score_components: ScoreTerm[];
    accessibility: AccessFeature[];
    location: { lat: number; lon: number; confidence: string; source: string; matched_name: string } | null;
    features_computed_at: string | null;
    location_origin?: string | null | undefined;
    location_verified_at?: string | null | undefined;
    amenity_measured?: boolean | undefined;
    amenities_as_of?: string | null | undefined;
    lifestyle_labels?: string[] | undefined;
    highlights?: Highlight[] | undefined;
    amenity_facts?: AmenityFact[] | undefined;
};

const n = nullable(num);
const s = nullable(str);
const highlight: Validator<Highlight> = obj({ category: str, label: s, fact: str });
const amenityFact: Validator<AmenityFact> = obj({ category: str, title: str, fact: s, measured: bool, label: s });

const localitySummary: Validator<LocalitySummary> = obj({
    locality: str,
    avg_rent: n,
    listing_count: n,
    overall_score: n,
    final_score: n,
    final_rank: n,
    rank_total: num,
    reliable_sample: bool,
    has_location: bool,
    nearest_metro_station_m: n,
    hospitals_2km: n,
    supermarkets_1km: n,
    parks_1km: n,
    amenity_measured: optional(bool),
    lifestyle_labels: optional(arr(str)),
    highlights: optional(arr(highlight)),
    has_anchor: optional(bool),
});

export const localityList: Validator<LocalityList> = obj({
    items: arr(localitySummary),
    total: num,
    min_reliable_listings: num,
});

export const localityDetail: Validator<LocalityDetail> = obj({
    name: str,
    min_rent: n,
    avg_rent: n,
    median_rent: n,
    max_rent: n,
    listing_count: n,
    property_count: n,
    reliable_sample: bool,
    min_reliable_listings: num,
    overall_score: n,
    final_score: n,
    final_rank: n,
    rank_total: num,
    rent_score: n,
    inventory_score: n,
    density_score: n,
    student_score: n,
    family_score: n,
    family_score_is_inventory_copy: bool,
    final_score_expansion: nullable(record(num)),
    final_score_components: arr(obj({ feature: str, weight: num, value: n, points: n })),
    accessibility: arr(
        obj({
            feature: str,
            topic: str,
            label: str,
            unit: str,
            value: n,
            status: oneOf(...ACCESS_STATUSES),
            reason: s,
            as_of: s,
        }),
    ),
    location: nullable(obj({ lat: num, lon: num, confidence: str, source: str, matched_name: str })),
    features_computed_at: s,
    location_origin: optional(s),
    location_verified_at: optional(s),
    amenity_measured: optional(bool),
    amenities_as_of: optional(s),
    lifestyle_labels: optional(arr(str)),
    highlights: optional(arr(highlight)),
    amenity_facts: optional(arr(amenityFact)),
});

export const getLocalities = (signal?: AbortSignal) => request("/localities", localityList, {}, signal);

export const getLocality = (name: string, signal?: AbortSignal) =>
    request(`/localities/${encodeURIComponent(name)}`, localityDetail, {}, signal);

/* ------------------------------------------------------ nearby amenities */

export const MAP_CATEGORIES = [
    "metro",
    "bus",
    "food",
    "grocery_pharmacy",
    "healthcare",
    "education",
    "parks",
    "gyms",
] as const;
export type MapCategory = (typeof MAP_CATEGORIES)[number];

export type AmenityItem = { name: string | null; kind: string; lat: number; lon: number; distance_m: number; osm: string | null };
export type NearbyAmenities = {
    locality: string;
    available: boolean;
    unavailable_reason: string | null;
    anchor: { lat: number; lon: number; confidence: string; source: string; matched_name: string } | null;
    anchor_origin: string | null;
    radius_m: number;
    categories: { key: string; label: string; noun: string; count_within_radius: number; items: AmenityItem[] }[];
    amenity_measured: boolean;
    source: string;
    attribution: string;
    note: string;
};

export const nearbyAmenities: Validator<NearbyAmenities> = obj({
    locality: str,
    available: bool,
    unavailable_reason: s,
    anchor: nullable(obj({ lat: num, lon: num, confidence: str, source: str, matched_name: str })),
    anchor_origin: s,
    radius_m: num,
    categories: arr(
        obj({
            key: str,
            label: str,
            noun: str,
            count_within_radius: num,
            items: arr(obj({ name: s, kind: str, lat: num, lon: num, distance_m: num, osm: s })),
        }),
    ),
    amenity_measured: bool,
    source: str,
    attribution: str,
    note: str,
});

export const getNearbyAmenities = (name: string, radius: number, signal?: AbortSignal) =>
    request(
        `/localities/${encodeURIComponent(name)}/amenities?radius=${radius}&limit=12`,
        nearbyAmenities,
        {},
        signal,
    );

/* ---------------------------------------------------- destination search */

export type Place = {
    id: string;
    name: string;
    place_type: string;
    area: string | null;
    lat: number | null;
    lon: number | null;
    source: string;
};
const place: Validator<Place> = obj({ id: str, name: str, place_type: str, area: s, lat: n, lon: n, source: str });

export type PlaceSearch = { query: string; results: Place[]; geocoder_available: boolean };
export type GeocodeResult = {
    query: string;
    status: string;
    message: string | null;
    results: Place[];
    attribution: string;
    disclosure: string;
};

export const searchPlaces = (q: string, signal?: AbortSignal) =>
    request(
        `/places/search?q=${encodeURIComponent(q)}`,
        obj({ query: str, results: arr(place), geocoder_available: bool }),
        {},
        signal,
    );

/** Sends the query to OpenStreetMap Nominatim (via the backend). Only for a search the user submitted. */
export const geocodePlace = (q: string, signal?: AbortSignal) =>
    request(
        `/places/geocode?q=${encodeURIComponent(q)}`,
        obj({ query: str, status: str, message: s, results: arr(place), attribution: str, disclosure: str }),
        {},
        signal,
    );

/* -------------------------------------------------------------- freshness */

export type FreshnessSource = {
    source: string;
    label: string;
    record_count: number | null;
    period_start: string | null;
    period_end: string | null;
    last_refreshed_at: string | null;
    status: string;
    reason?: string | null | undefined;
};

export const getFreshness = (signal?: AbortSignal) =>
    request(
        "/data/freshness",
        obj({
            sources: arr(
                obj({
                    source: str,
                    label: str,
                    record_count: n,
                    period_start: s,
                    period_end: s,
                    last_refreshed_at: s,
                    status: str,
                    reason: optional(s),
                }),
            ),
        }),
        {},
        signal,
    );

/* ------------------------------------------------------- recommendation */

export const PRIORITIES = ["affordable", "choices", "active", "quiet"] as const;
export type Priority = (typeof PRIORITIES)[number];

export type RecommendationOptions = {
    work_areas: { key: string; label: string; localities: string[] }[];
    lifestyles: string[];
    priorities: Priority[];
    weights: Record<string, number>;
    not_considered: string[];
    /** The engine's own description of each lifestyle and priority term. */
    lifestyle_details: Record<string, string>;
    priority_details: Record<string, string>;
    default_priority: Priority;
    no_lifestyle_detail: string;
    neutral_fit: number;
    min_listings: number;
    min_listings_budget_cap: number;
    commute_bonus: number;
};

export type ScoreComponent = {
    key: string;
    label: string;
    input: number;
    weight: number;
    points: number;
    detail: string;
};

export type Recommendation = {
    locality: string;
    rank: number | null;
    min_rent: number;
    avg_rent: number;
    max_rent: number;
    listing_count: number;
    final_score: number; // the match score (0-100), capped
    uncapped_score: number | null;
    platform_score: number | null;
    commute_bonus: number;
    highlights: string[];
    score_components: ScoreComponent[];
    /** v3: computed by the engine; the client never scores. */
    match_label?: string | null | undefined;
    explanation?: string | null | undefined;
    lifestyle_highlights?: Highlight[] | undefined;
    amenity_measured?: boolean | undefined;
    distance_km?: number | null | undefined;
};

export type Destination = {
    id: string | null;
    text: string;
    name: string | null;
    place_type: string | null;
    state: "group_match" | "geocoded" | "unresolved";
    source: string | null;
    lat: number | null;
    lon: number | null;
    work_area_group: string | null;
    note: string;
};

export type RecommendationResult = {
    items: Recommendation[];
    total: number;
    candidates: number | null;
    work_area_group: string | null;
    not_considered: string[];
    destination?: Destination | null | undefined;
    priorities?: string[] | null | undefined;
};

/** The questionnaire's priorities (choose up to two). */
export const MULTI_PRIORITIES = ["affordable", "commute", "food", "parks", "essentials"] as const;
export type MultiPriority = (typeof MULTI_PRIORITIES)[number];

export type RecommendationQuery = {
    min_budget: number;
    max_budget: number;
    user_type: string | null;
    office_locality: string | null;
    priority: Priority | null;
    limit?: number;
    priorities?: MultiPriority[];
    destination_id?: string | null;
    destination_text?: string | null;
};

export const recommendationOptions: Validator<RecommendationOptions> = obj({
    work_areas: arr(obj({ key: str, label: str, localities: arr(str) })),
    lifestyles: arr(str),
    priorities: arr(oneOf(...PRIORITIES)),
    weights: record(num),
    not_considered: arr(str),
    lifestyle_details: record(str),
    priority_details: record(str),
    default_priority: oneOf(...PRIORITIES),
    no_lifestyle_detail: str,
    neutral_fit: num,
    min_listings: num,
    min_listings_budget_cap: num,
    commute_bonus: num,
});

export const recommendationResult: Validator<RecommendationResult> = obj({
    items: arr(
        obj({
            locality: str,
            rank: n,
            min_rent: num,
            avg_rent: num,
            max_rent: num,
            listing_count: num,
            final_score: num,
            uncapped_score: n,
            platform_score: n,
            commute_bonus: num,
            highlights: arr(str),
            score_components: arr(obj({ key: str, label: str, input: num, weight: num, points: num, detail: str })),
            match_label: optional(s),
            explanation: optional(s),
            lifestyle_highlights: optional(arr(highlight)),
            amenity_measured: optional(bool),
            distance_km: optional(n),
        }),
    ),
    total: num,
    candidates: n,
    work_area_group: s,
    not_considered: arr(str),
    destination: optional(
        nullable(
            obj({
                id: s,
                text: str,
                name: s,
                place_type: s,
                state: oneOf("group_match", "geocoded", "unresolved"),
                source: s,
                lat: n,
                lon: n,
                work_area_group: s,
                note: str,
            }),
        ),
    ),
    priorities: optional(nullable(arr(str))),
});

export const getRecommendationOptions = (signal?: AbortSignal) =>
    request("/recommend/options", recommendationOptions, {}, signal);

export const getRecommendations = (query: RecommendationQuery, signal?: AbortSignal) =>
    request("/recommend", recommendationResult, { method: "POST", body: JSON.stringify(query) }, signal);

/* ---------------------------------------------------------------- NivBot */

export type NivBotEvidence = {
    id: string;
    kind: string;
    group: string;
    locality: string | null;
    field: string;
    label: string;
    value: unknown;
    display: string;
    source: string;
    /** Plain-language provenance, for display. */
    source_label: string;
    as_of: string | null;
    note: string | null;
};

/** Conversation memory: returned by the backend, echoed back on the next turn. */
export type NivBotState = {
    localities: string[];
    intent: string | null;
    attributes: string[];
    budget_min: number | null;
    budget_max: number | null;
    budget_qualitative: boolean;
    lifestyle: string | null;
    priority: string | null;
    work_area?: string | null | undefined;
    discussed: string[];
    turns: number;
    ranked: string[];
    /** Where `ranked` came from, and how many engine results were already shown. */
    ranked_source?: string | null | undefined;
    shown?: number | undefined;
    /** Localities the user excluded; active until lifted. */
    excluded?: string[] | undefined;
    /** Requested BHK: listing-count evidence only, never a ranking input. */
    bhk?: number | null | undefined;
    /** The questionnaire's request, so NivBot re-runs and explains the same ranking (re-checked by the server). */
    priorities?: string[] | undefined;
    destination_id?: string | null | undefined;
    destination_text?: string | null | undefined;
};

export type NivBotResponse = {
    answer: string;
    intent: string;
    localities: string[];
    is_followup: boolean;
    citations: NivBotEvidence[];
    /** Topics asked about that NIVAAS has no data for. */
    unavailable: string[];
    /** Whether the answer passed validation against the retrieved evidence. */
    grounded: boolean;
    /** "deterministic" or the LLM provider that wrote the answer. */
    provider: string;
    /** Why the answer was not the LLM draft, when an LLM was tried or skipped; else null. */
    fallback_reason: string | null;
    state: NivBotState;
    /** v3: the validated answer reformatted (summary, at most four bullets, note); never new content. */
    presentation?: NivBotPresentation | null | undefined;
};

export type PresentationPart = { text: string; citations: string[] };
export type NivBotPresentation = {
    summary: PresentationPart;
    bullets: PresentationPart[];
    note: PresentationPart | null;
    more: number;
};
const part: Validator<PresentationPart> = obj({ text: str, citations: arr(str) });

const nivBotState: Validator<NivBotState> = obj({
    localities: arr(str),
    intent: s,
    attributes: arr(str),
    budget_min: n,
    budget_max: n,
    budget_qualitative: bool,
    lifestyle: s,
    priority: s,
    work_area: optional(s),
    discussed: arr(str),
    turns: num,
    ranked: arr(str),
    ranked_source: optional(s),
    shown: optional(num),
    excluded: optional(arr(str)),
    bhk: optional(n),
    priorities: optional(arr(str)),
    destination_id: optional(s),
    destination_text: optional(s),
});

export const nivBotResponse: Validator<NivBotResponse> = obj({
    answer: str,
    intent: str,
    localities: arr(str),
    is_followup: bool,
    citations: arr(
        obj({
            id: str,
            kind: str,
            group: str,
            locality: s,
            field: str,
            label: str,
            value: any,
            display: str,
            source: str,
            source_label: str,
            as_of: s,
            note: s,
        }),
    ),
    unavailable: arr(str),
    grounded: bool,
    provider: str,
    fallback_reason: s,
    state: nivBotState,
    presentation: optional(nullable(obj({ summary: part, bullets: arr(part), note: nullable(part), more: num }))),
});

export const askNivBot = (
    question: string,
    context: { locality?: string | undefined; compare?: string[]; state: NivBotState | null },
    signal?: AbortSignal,
) =>
    request(
        "/nivbot/chat",
        nivBotResponse,
        {
            method: "POST",
            body: JSON.stringify({
                question,
                locality_name: context.locality ?? "",
                mode: context.compare?.length ? "recommendation" : "locality",
                compare_names: context.compare ?? [],
                state: context.state,
            }),
        },
        signal,
    );
