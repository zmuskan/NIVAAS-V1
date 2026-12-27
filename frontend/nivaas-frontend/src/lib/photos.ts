import { PHOTOS, type PhotoName } from "@/components/PhotoBackdrop";

/**
 * A decorative photograph for a locality card. NIVAAS has no photographs of
 * individual localities: these four dusk photographs of Bengaluru set the
 * atmosphere only. The choice is stable per name (so a card keeps its picture)
 * and every place that shows one labels it as illustrative.
 */
const ORDER: PhotoName[] = ["towers", "avenue", "courtyard", "metro"];

export function photoFor(name: string): string {
    const sum = [...name].reduce((total, ch) => total + ch.charCodeAt(0), 0);
    return PHOTOS[ORDER[sum % ORDER.length] ?? "towers"];
}

export const ILLUSTRATIVE = "Illustrative photograph of Bengaluru, not of this locality";
