import { PHOTOS, type PhotoName } from "@/components/PhotoBackdrop";

/**
 * A decorative image for a locality card. NIVAAS has no photographs of individual
 * localities: these four AI-generated dusk scenes set the atmosphere only. The
 * choice is stable per name (so a card keeps its picture) and every place that
 * shows one labels it as AI-generated.
 */
const ORDER: PhotoName[] = ["towers", "avenue", "courtyard", "metro"];

export function photoFor(name: string): string {
    const sum = [...name].reduce((total, ch) => total + ch.charCodeAt(0), 0);
    return PHOTOS[ORDER[sum % ORDER.length] ?? "towers"];
}

export const AI_IMAGE = "AI-generated illustration";
export const ILLUSTRATIVE = `${AI_IMAGE}, not a photograph of this locality`;
