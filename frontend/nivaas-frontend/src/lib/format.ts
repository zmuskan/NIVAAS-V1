import type { AccessFeature, NivBotResponse } from "@/lib/api";

export const NA = "–";

export function inr(value: number | null | undefined): string {
    if (value === null || value === undefined || Number.isNaN(value)) return NA;
    return `₹${Math.round(value).toLocaleString("en-IN")}`;
}

export function score(value: number | null | undefined, digits = 1): string {
    if (value === null || value === undefined) return NA;
    return value.toFixed(digits);
}

export function distance(metres: number | null | undefined): string {
    if (metres === null || metres === undefined) return NA;
    return metres >= 1000 ? `${(metres / 1000).toFixed(1)} km` : `${Math.round(metres)} m`;
}

export function count(value: number | null | undefined): string {
    if (value === null || value === undefined) return NA;
    return Math.round(value).toLocaleString("en-IN");
}

/** URL path for a locality; the backend accepts the name or its slug. */
export function localityPath(name: string): string {
    return `/locality/${encodeURIComponent(name.toLowerCase().replace(/\s+/g, "-"))}`;
}

export function comparePath(names: string[]): string {
    const params = new URLSearchParams();
    names.forEach((n) => params.append("l", n));
    return `/compare?${params.toString()}`;
}

export function capitalise(text: string): string {
    return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Display names for the five components of the NIVAAS (final) score. */
export const SCORE_LABELS: Record<string, string> = {
    rent_score: "Rent score",
    inventory_score: "Listing inventory",
    density_score: "Rental activity",
    student_score: "Student score",
    family_score: "Family score",
};

/** An accessibility value in its unit; "–" when not measured. */
export function accessValue(feature: AccessFeature): string {
    if (feature.value === null) return NA;
    return feature.unit === "m" ? distance(feature.value) : count(feature.value);
}

/**
 * Why the server fell back to its data-only answer (NivBotResponse.fallback_reason).
 * Unknown reasons get no note rather than a guess.
 */
export function fallbackNote(reason: NivBotResponse["fallback_reason"]): string | null {
    if (!reason) return null;
    if (reason === "prompt_injection_detected")
        return "NivBot ignored instructions in the question and answered from NIVAAS data only.";
    if (reason === "validation_failed")
        return "A written draft did not match the NIVAAS figures, so this answer was assembled directly from the data.";
    if (reason.startsWith("llm_"))
        return "The writing service was unavailable, so this answer was assembled directly from NIVAAS data.";
    return null;
}
