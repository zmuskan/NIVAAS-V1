import { Link } from "react-router-dom";
import { motion, useReducedMotion } from "framer-motion";

import { CompareBar } from "@/components/CompareSelection";
import { EASE } from "@/components/journey/Chapter";
import { HighlightList, LocalityCard, MatchBadge } from "@/components/LocalityCard";
import { ScoreBreakdown } from "@/components/ScoreBreakdown";
import type { Recommendation, RecommendationResult } from "@/lib/api";
import { inr, localityPath } from "@/lib/format";
import { budgetLabel, priorityLabel, whoLabel } from "@/lib/journey";
import { AI_IMAGE, ILLUSTRATIVE, photoFor } from "@/lib/photos";
import { RENT_DATE, RENT_HISTORICAL } from "@/lib/rentData";
import { useCompareSelection, type CompareSelection } from "@/lib/useCompareSelection";

export type ResultsQuery = { min: number; max: number; who: string | null; priorities: string[]; destinationText: string | null };

/** Priorities the engine scores from mapped amenities (neutral when a locality is not measured). */
const AMENITY_PRIORITIES = ["food", "parks", "essentials"];

/**
 * The recommendations, restored from the original Results.tsx (b65e471): a
 * illustrated hero card for the first match and a grid for the rest, revealed
 * progressively. The order, match labels, explanations and highlights are the
 * backend engine's; nothing is scored here. Raw scores, listing counts and
 * weights live behind "How we ranked this".
 */
export function MatchResults({
    result,
    query,
    name,
    onRestart,
}: {
    result: RecommendationResult;
    query: ResultsQuery;
    name: string;
    onRestart: () => void;
}) {
    const reduce = useReducedMotion();
    const selection = useCompareSelection();
    const [first, ...rest] = result.items;
    const dest = result.destination ?? null;
    const reveal = (i: number) =>
        reduce ? {} : { initial: { opacity: 0, y: 40 }, animate: { opacity: 1, y: 0 }, transition: { duration: 0.8, delay: 0.15 + i * 0.1, ease: EASE } };

    // Amenity priorities that no result has a measurement for: the engine used its neutral value for them.
    const unmapped = query.priorities.filter((p) => AMENITY_PRIORITIES.includes(p));
    const amenitiesIgnored = unmapped.length > 0 && result.items.length > 0 && result.items.every((i) => !i.amenity_measured);

    const asked = [
        `a budget of ${budgetLabel(query.min, query.max)}`,
        query.priorities.length ? query.priorities.map((p) => priorityLabel(p).toLowerCase()).join(" and ") : null,
        whoLabel(query.who)?.toLowerCase() ?? null,
    ].filter(Boolean);

    return (
        <section className="relative min-h-screen px-5 pb-32 pt-20">
            <div className="pointer-events-none absolute inset-x-0 top-0 h-[70vh] bg-[radial-gradient(ellipse_at_50%_0%,rgba(31,122,92,0.28),transparent_70%)]" />
            <div className="relative mx-auto max-w-6xl">
                <motion.div {...reveal(0)} className="max-w-2xl">
                    <p className="track-wide text-[0.6rem] text-brass-300">
                        {name ? `${name}, here's your Bengaluru` : "Here's your Bengaluru"}
                    </p>
                    <h2 className="mt-6 text-4xl leading-[1.05] text-text-primary sm:text-6xl">
                        Neighbourhoods where <span className="text-dusk-gradient">your home could be</span>
                    </h2>
                    <p className="mt-6 text-body-sm font-light text-text-secondary sm:text-body">
                        Ranked on {asked.join(", ")}.
                    </p>
                    {dest && <DestinationNote destination={dest} />}
                    {amenitiesIgnored && (
                        <p className="mt-4 text-body-sm text-brass-300" role="status">
                            {unmapped.map((p) => priorityLabel(p)).join(" and ")}: not yet mapped for these
                            neighbourhoods, so {unmapped.length === 1 ? "this priority" : "these priorities"} did not
                            set them apart.
                        </p>
                    )}
                </motion.div>

                {!first ? (
                    <div className="mt-16 max-w-xl">
                        <h3 className="text-3xl text-text-primary">No neighbourhood matched this budget.</h3>
                        <p className="mt-4 text-body-sm text-text-secondary">
                            Below ₹60k, NIVAAS only recommends localities with enough listings for a dependable rent
                            estimate, so a narrow budget can leave nothing. Try a wider range.
                        </p>
                    </div>
                ) : (
                    <>
                        <motion.div {...reveal(1)} className="mt-14">
                            <HeroMatch item={first} selection={selection} />
                        </motion.div>
                        {rest.length > 0 && (
                            <div className="mt-16">
                                <p className="track-wide text-[0.6rem] text-brass-300">More neighbourhoods worth exploring</p>
                                <div className="mt-6 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
                                    {rest.map((item, i) => (
                                        <motion.div key={item.locality} {...reveal(2 + Math.min(i, 6))}>
                                            <LocalityCard
                                                name={item.locality}
                                                rent={item.avg_rent}
                                                highlights={item.lifestyle_highlights ?? []}
                                                measured={item.amenity_measured ?? false}
                                                badge={item.match_label ? <MatchBadge label={item.match_label} /> : undefined}
                                                footer={<CompareToggle name={item.locality} selection={selection} />}
                                            >
                                                {item.explanation && (
                                                    <p className="text-body-sm font-light leading-relaxed text-text-secondary">{item.explanation}</p>
                                                )}
                                            </LocalityCard>
                                        </motion.div>
                                    ))}
                                </div>
                            </div>
                        )}
                        <HowWeRanked result={result} />
                    </>
                )}

                <div className="mt-16 text-center">
                    <button onClick={onRestart} className="track-wide text-[0.6rem] text-text-secondary transition-colors hover:text-text-primary">
                        Start the journey again
                    </button>
                </div>
            </div>
            <CompareBar selection={selection} />
        </section>
    );
}

function DestinationNote({ destination: d }: { destination: NonNullable<RecommendationResult["destination"]> }) {
    const tone = d.state === "unresolved" ? "text-brass-300" : "text-text-secondary";
    return (
        <p className={`mt-4 text-body-sm ${tone}`} role={d.state === "unresolved" ? "status" : undefined}>
            {d.state !== "unresolved" && d.name && (
                <span className="text-text-primary">
                    {d.name}
                    {d.place_type ? ` (${d.place_type.toLowerCase()})` : ""}:{" "}
                </span>
            )}
            {d.note}
        </p>
    );
}

function CompareToggle({ name, selection }: { name: string; selection: CompareSelection }) {
    const on = selection.has(name);
    return (
        <label className="inline-flex items-center gap-2 text-body-sm text-text-secondary">
            <input
                type="checkbox"
                checked={on}
                disabled={!on && selection.full}
                onChange={() => selection.toggle(name)}
                className="accent-signal-500"
            />
            Compare
        </label>
    );
}

function HeroMatch({ item, selection }: { item: Recommendation; selection: CompareSelection }) {
    return (
        <article className="glass overflow-hidden">
            <div className="grid md:grid-cols-5">
                <div className="relative h-60 md:col-span-2 md:h-full">
                    <img src={photoFor(item.locality)} alt="" title={ILLUSTRATIVE} className="h-full w-full object-cover" />
                    <div className="veil absolute inset-0 opacity-70" />
                    {item.match_label && (
                        <span className="absolute left-5 top-5">
                            <MatchBadge label={`${item.match_label} · your top match`} />
                        </span>
                    )}
                    <span className="absolute bottom-3 left-5 text-[0.65rem] text-white/80">{AI_IMAGE}</span>
                </div>
                <div className="p-7 sm:p-9 md:col-span-3">
                    <div className="flex flex-wrap items-baseline justify-between gap-3">
                        <h3 className="text-3xl text-text-primary sm:text-4xl">{item.locality}</h3>
                        <div className="text-right">
                            <p className="track-wide text-[0.55rem] text-text-tertiary">Typical asking rent, {RENT_DATE}</p>
                            <p className="mt-1 text-2xl font-light text-text-primary">
                                {inr(item.avg_rent)}
                                <span className="text-caption text-text-tertiary"> /month</span>
                            </p>
                            <p className="text-caption font-normal text-text-tertiary">
                                listed from {inr(item.min_rent)} to {inr(item.max_rent)}
                            </p>
                        </div>
                    </div>
                    {item.explanation && (
                        <p className="mt-5 text-body-sm font-light leading-relaxed text-text-secondary sm:text-body">{item.explanation}</p>
                    )}
                    <div className="mt-6">
                        <p className="track-wide mb-3 text-[0.55rem] text-brass-300">Nearby, from mapped data</p>
                        <HighlightList highlights={item.lifestyle_highlights ?? []} measured={item.amenity_measured ?? false} />
                    </div>
                    <div className="mt-8 flex flex-wrap items-center gap-5">
                        <Link to={localityPath(item.locality)} className="btn-dusk">
                            Explore {item.locality}
                        </Link>
                        <CompareToggle name={item.locality} selection={selection} />
                    </div>
                </div>
            </div>
        </article>
    );
}

function HowWeRanked({ result }: { result: RecommendationResult }) {
    return (
        <details className="mt-16 rounded-2xl border border-line-dark bg-ink-raised/60 p-6 text-body-sm text-text-secondary">
            <summary className="cursor-pointer text-text-primary">How we ranked this</summary>
            <p className="mt-4 max-w-3xl">
                The NIVAAS recommendation engine scores every locality whose typical asking rent fits your budget, from
                rent, the platform's locality scores, your priorities and who is moving in. Amenity priorities compare
                what OpenStreetMap maps around each locality with other mapped localities; a locality without mapped
                data counts as average, never as empty. The match label summarises the engine's score: Strong match from
                85, Good match from 70. {RENT_HISTORICAL}
                {result.candidates !== null && ` ${result.candidates} localities were eligible for this search.`}
            </p>
            <p className="mt-3 font-medium text-text-primary">Not considered</p>
            <ul className="mt-2 list-disc space-y-1 pl-5">
                {result.not_considered.map((n) => (
                    <li key={n}>{n}</li>
                ))}
            </ul>
            <div className="mt-6 space-y-3">
                {result.items.map((item) => (
                    <details key={item.locality} className="rounded border border-line-dark px-4 py-3">
                        <summary className="cursor-pointer text-text-primary">
                            {item.locality}: match score {item.final_score.toFixed(1)} of 100
                        </summary>
                        <ScoreBreakdown components={item.score_components} total={item.uncapped_score ?? item.final_score} />
                    </details>
                ))}
            </div>
        </details>
    );
}
