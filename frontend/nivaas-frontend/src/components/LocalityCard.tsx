import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import type { Highlight } from "@/lib/api";
import { inr, localityPath } from "@/lib/format";
import { AI_IMAGE, ILLUSTRATIVE, photoFor } from "@/lib/photos";
import { RENT_DATE } from "@/lib/rentData";

export const NOT_MAPPED = "Amenity information not yet mapped for this locality.";

/** Measured highlights as short lines; the consumer label (when earned) leads. */
export function HighlightList({ highlights, measured, limit = 3 }: { highlights: Highlight[]; measured: boolean; limit?: number }) {
    if (!measured) return <p className="text-body-sm text-text-tertiary">{NOT_MAPPED}</p>;
    if (!highlights.length) return <p className="text-body-sm text-text-tertiary">Few amenities mapped nearby.</p>;
    return (
        <ul className="space-y-1.5">
            {highlights.slice(0, limit).map((h) => (
                <li key={h.category} className="flex gap-2.5 text-body-sm text-text-secondary">
                    <span aria-hidden className="mt-2 size-1 shrink-0 rounded-full bg-brass-300" />
                    <span>
                        {h.label && <span className="text-text-primary">{h.label}: </span>}
                        {h.label ? h.fact.charAt(0).toLowerCase() + h.fact.slice(1) : h.fact}
                    </span>
                </li>
            ))}
        </ul>
    );
}

/**
 * An illustrated locality card (Explore, and the results grid). The image is
 * decorative and labelled so; everything else is measured data or the engine's output.
 */
export function LocalityCard({
    name,
    rent,
    rentNote,
    highlights,
    measured,
    badge,
    children,
    footer,
}: {
    name: string;
    rent: number | null;
    rentNote?: string | undefined;
    highlights: Highlight[];
    measured: boolean;
    badge?: ReactNode;
    children?: ReactNode;
    footer?: ReactNode;
}) {
    return (
        <article className="group flex flex-col overflow-hidden rounded-2xl border border-white/10 bg-ink-raised/80 transition-transform duration-300 hover:-translate-y-1">
            <div className="relative h-36 overflow-hidden">
                <img
                    src={photoFor(name)}
                    alt=""
                    title={ILLUSTRATIVE}
                    loading="lazy"
                    decoding="async"
                    className="h-full w-full object-cover transition-transform duration-700 group-hover:scale-105"
                />
                <div className="veil absolute inset-0 opacity-80" />
                {badge && <div className="absolute left-4 top-4">{badge}</div>}
                <span className="absolute right-3 top-2 text-[0.65rem] text-white/80">{AI_IMAGE}</span>
                <h3 className="absolute bottom-3 left-4 right-4 text-[1.35rem] leading-tight text-text-primary">
                    <Link to={localityPath(name)} className="after:absolute after:inset-0 hover:underline">
                        {name}
                    </Link>
                </h3>
            </div>
            <div className="flex flex-1 flex-col gap-4 p-5">
                <p className="text-body-sm text-text-secondary">
                    Typical asking rent <span className="font-medium text-text-primary">{inr(rent)}</span>
                    {rent !== null && <span className="text-text-tertiary"> a month <span className="whitespace-nowrap">({RENT_DATE})</span></span>}
                    {rentNote && <span className="block text-caption font-normal text-text-tertiary">{rentNote}</span>}
                </p>
                {children}
                <HighlightList highlights={highlights} measured={measured} limit={2} />
                {footer && <div className="relative z-10 mt-auto pt-1">{footer}</div>}
            </div>
        </article>
    );
}

export function MatchBadge({ label }: { label: string }) {
    return (
        <span className="rounded-full bg-ink/80 px-3 py-1.5 text-[0.6rem] tracking-[0.18em] text-text-primary uppercase backdrop-blur-md">
            {label}
        </span>
    );
}
