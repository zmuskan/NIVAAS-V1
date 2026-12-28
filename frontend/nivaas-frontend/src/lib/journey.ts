/**
 * The questionnaire's choices (restored from the original journey, b65e471/95a0b40,
 * with the supported priorities). Display words only: what each choice does to the
 * ranking is decided by the backend engine, never here.
 */

import type { MultiPriority } from "@/lib/api";

export const BUDGETS = [
    { key: "under15", label: "Under ₹15k", min: 0, max: 15000 },
    { key: "15to25", label: "₹15k – 25k", min: 15000, max: 25000 },
    { key: "25to40", label: "₹25k – 40k", min: 25000, max: 40000 },
    { key: "40to60", label: "₹40k – 60k", min: 40000, max: 60000 },
    { key: "60plus", label: "₹60k+", min: 60000, max: 200000 },
] as const;

export const PRIORITY_OPTIONS: { key: MultiPriority; label: string }[] = [
    { key: "affordable", label: "Affordable rent" },
    { key: "commute", label: "Near your work area" },
    { key: "food", label: "Food options nearby" },
    { key: "parks", label: "Parks and green spaces nearby" },
    { key: "essentials", label: "Everyday essentials nearby" },
];

export const WHO_OPTIONS = [
    { key: "student", label: "Student" },
    { key: "professional", label: "Young professional" },
    { key: "couple", label: "Couple" },
    { key: "family", label: "Family" },
] as const;

export const MAX_PRIORITIES = 2;

export type DestinationChoice = {
    /** An id from /places (the server re-resolves it); null for typed text the user did not match. */
    id: string | null;
    text: string;
    placeType?: string | undefined;
    area?: string | null | undefined;
};

export type Answers = {
    name: string;
    budget: (typeof BUDGETS)[number] | null;
    destination: DestinationChoice | null;
    priorities: MultiPriority[];
    who: string | null;
};

export const EMPTY_ANSWERS: Answers = { name: "", budget: null, destination: null, priorities: [], who: null };

export function budgetLabel(min: number, max: number): string {
    const preset = BUDGETS.find((b) => b.min === min && b.max === max);
    if (preset) return preset.label;
    return `₹${Math.round(min / 1000)}k – ${Math.round(max / 1000)}k`;
}

export function priorityLabel(key: string): string {
    return PRIORITY_OPTIONS.find((p) => p.key === key)?.label ?? key;
}

export function whoLabel(key: string | null): string | null {
    return WHO_OPTIONS.find((w) => w.key === key)?.label ?? null;
}

/** Answers as URL search parameters: the shareable state of a search (no name). */
export function toParams(a: Answers): URLSearchParams {
    const p = new URLSearchParams();
    if (a.budget) {
        p.set("min", String(a.budget.min));
        p.set("max", String(a.budget.max));
    }
    if (a.who) p.set("who", a.who);
    if (a.priorities.length) p.set("p", a.priorities.join(","));
    if (a.destination?.text) p.set("to", a.destination.text);
    if (a.destination?.id) p.set("dest", a.destination.id);
    return p;
}
