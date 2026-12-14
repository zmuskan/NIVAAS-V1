/**
 * The one HTTP client for the NIVAAS backend. Types mirror the FastAPI
 * response models; keep them in step with backend/app/schemas and
 * backend/app/services/locality_catalog.py.
 */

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

async function request<T>(path: string, init: RequestInit = {}, signal?: AbortSignal): Promise<T> {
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
    return (await response.json()) as T;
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
};

export type ScoreTerm = { feature: string; weight: number; value: number | null; points: number | null };

export type AccessStatus =
    | "ok"
    | "zero_in_source"
    | "missing_anchor"
    | "low_confidence_anchor"
    | "outside_coverage"
    | "ingestion_failed"
    | "not_computed";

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
    final_score_components: ScoreTerm[];
    accessibility: AccessFeature[];
    location: { lat: number; lon: number; confidence: string; source: string; matched_name: string } | null;
    features_computed_at: string | null;
};

export const getLocalities = (signal?: AbortSignal) =>
    request<{ items: LocalitySummary[]; total: number }>("/localities", {}, signal).then((r) => r.items);

export const getLocality = (name: string, signal?: AbortSignal) =>
    request<LocalityDetail>(`/localities/${encodeURIComponent(name)}`, {}, signal);

/* ------------------------------------------------------- recommendation */

export type Priority = "affordable" | "choices" | "active" | "quiet";

export type RecommendationOptions = {
    work_areas: { key: string; label: string; localities: string[] }[];
    lifestyles: string[];
    priorities: Priority[];
    weights: Record<string, number>;
    not_considered: string[];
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
};

export type RecommendationResult = {
    items: Recommendation[];
    total: number;
    candidates: number | null;
    work_area_group: string | null;
    not_considered: string[];
};

export type RecommendationQuery = {
    min_budget: number;
    max_budget: number;
    user_type: string | null;
    office_locality: string | null;
    priority: Priority | null;
    limit?: number;
};

export const getRecommendationOptions = (signal?: AbortSignal) =>
    request<RecommendationOptions>("/recommend/options", {}, signal);

export const getRecommendations = (query: RecommendationQuery, signal?: AbortSignal) =>
    request<RecommendationResult>("/recommend", { method: "POST", body: JSON.stringify(query) }, signal);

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
    work_area?: string | null;
    discussed: string[];
    turns: number;
    ranked: string[];
};

export type NivBotResponse = {
    answer: string;
    intent: string;
    localities: string[];
    is_followup: boolean;
    citations: NivBotEvidence[];
    unavailable: string[];
    grounded: boolean;
    state: NivBotState;
};

export const askNivBot = (
    question: string,
    context: { locality?: string | undefined; compare?: string[]; state: NivBotState | null },
    signal?: AbortSignal,
) =>
    request<NivBotResponse>(
        "/nivbot/chat",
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
