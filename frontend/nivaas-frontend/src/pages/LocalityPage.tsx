import type { ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { motion, useReducedMotion } from "framer-motion";

import { AccessibilityTable } from "@/components/AccessibilityTable";
import { AmenityMap } from "@/components/AmenityMap";
import { CompareBar } from "@/components/CompareSelection";
import { DataFreshness } from "@/components/DataFreshness";
import { EASE } from "@/components/journey/Chapter";
import { HighlightList, NOT_MAPPED } from "@/components/LocalityCard";
import { ScoreBar } from "@/components/ScoreBar";
import { SiteHeader } from "@/components/SiteHeader";
import { ErrorMessage, Loading } from "@/components/Status";
import { NivBot } from "@/components/nivbot/NivBot";
import { getLocality, type LocalityDetail } from "@/lib/api";
import { inr, score, SCORE_LABELS } from "@/lib/format";
import { ILLUSTRATIVE, photoFor } from "@/lib/photos";
import { useApi } from "@/lib/useApi";
import { useCompareSelection } from "@/lib/useCompareSelection";
import NotFoundPage from "@/pages/NotFoundPage";

export default function LocalityPage() {
    const { slug = "" } = useParams();
    const locality = useApi((signal) => getLocality(slug, signal), slug);

    if (locality.error?.status === 404) return <NotFoundPage what="locality" />;

    return (
        <div className="relative min-h-screen bg-ink text-text-primary">
            <SiteHeader />
            {locality.loading && !locality.data && (
                <div className="mx-auto max-w-6xl px-5">
                    <Loading label="Loading locality" />
                </div>
            )}
            {locality.error && (
                <div className="mx-auto max-w-6xl px-5">
                    <ErrorMessage error={locality.error} onRetry={locality.retry} />
                </div>
            )}
            {locality.data && <LocalityView locality={locality.data} />}
            {locality.data && <NivBot locality={locality.data.name} contextKey={locality.data.name} />}
        </div>
    );
}

function Section({ title, children, note }: { title: string; children: ReactNode; note?: ReactNode }) {
    return (
        <section className="border-t border-line-dark pt-10">
            <h2 className="text-[1.75rem] text-text-primary">{title}</h2>
            {note && <div className="mt-2 max-w-3xl text-body-sm text-text-secondary">{note}</div>}
            <div className="mt-6">{children}</div>
        </section>
    );
}

function LocalityView({ locality: l }: { locality: LocalityDetail }) {
    const selection = useCompareSelection();
    const selected = selection.has(l.name);
    const reduce = useReducedMotion();
    const measured = l.amenity_measured ?? l.accessibility.some((a) => a.value !== null);
    const facts = l.amenity_facts ?? [];

    return (
        <article>
            <div className="relative h-[55vh] min-h-[22rem] overflow-hidden">
                <motion.img
                    initial={reduce ? false : { scale: 1.12, opacity: 0 }}
                    animate={{ scale: 1, opacity: 1 }}
                    transition={{ duration: 1.8, ease: EASE }}
                    src={photoFor(l.name)}
                    alt=""
                    title={ILLUSTRATIVE}
                    className="h-full w-full object-cover"
                />
                <div className="veil absolute inset-0" />
                <div className="absolute inset-x-0 bottom-0 mx-auto max-w-6xl px-5 pb-10">
                    <Link to="/explore" className="track-wide text-[0.6rem] text-text-secondary hover:text-text-primary">
                        ← All neighbourhoods
                    </Link>
                    <h1 className="mt-4 text-5xl text-text-primary sm:text-7xl">{l.name}</h1>
                    <p className="mt-4 text-body text-text-secondary">
                        Typical asking rent <span className="text-text-primary">{inr(l.avg_rent)}</span> a month
                        {l.min_rent !== null && l.max_rent !== null && ` · listed from ${inr(l.min_rent)} to ${inr(l.max_rent)}`}
                    </p>
                    <span className="mt-3 block text-[0.65rem] text-text-tertiary">Illustrative photograph, not of this locality</span>
                </div>
            </div>

            <div className="mx-auto max-w-6xl space-y-14 px-5 pb-28 pt-10">
                <div className="grid gap-10 md:grid-cols-[1fr_auto]">
                    <div>
                        <p className="track-wide text-[0.6rem] text-brass-300">At a glance</p>
                        <div className="mt-4">
                            <HighlightList highlights={l.highlights ?? []} measured={measured} />
                        </div>
                        {!l.reliable_sample && (
                            <p className="mt-4 text-body-sm text-brass-300">
                                The rent estimate rests on a small sample of listings: treat it as indicative.
                            </p>
                        )}
                    </div>
                    <div className="flex flex-col items-start gap-3">
                        <button
                            onClick={() => selection.toggle(l.name)}
                            disabled={!selected && selection.full}
                            aria-pressed={selected}
                            className="btn-secondary"
                        >
                            {selected ? "Added to comparison" : "Add to comparison"}
                        </button>
                    </div>
                </div>

                <Section
                    title="On the map"
                    note={
                        l.location
                            ? "Centred on the locality's verified reference point. Rental listings are not placed on the map, because the listing data has no verified coordinates."
                            : undefined
                    }
                >
                    <AmenityMap name={l.name} location={l.location} />
                    {l.location && (
                        <p className="mt-4 text-caption font-normal text-text-tertiary">
                            Reference point: OpenStreetMap match “{l.location.matched_name}” ({l.location.confidence} confidence
                            {l.location_verified_at ? `, verified ${l.location_verified_at}` : ""}). It is a point, not a boundary.
                        </p>
                    )}
                </Section>

                <Section title="What's nearby" note="Mapped OpenStreetMap places, not necessarily every facility that exists.">
                    {!measured ? (
                        <p className="text-body-sm text-text-tertiary">{NOT_MAPPED}</p>
                    ) : (
                        <dl className="grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
                            {facts.map((f) => (
                                <div key={f.category} className="rounded-2xl border border-line-dark bg-ink-raised/60 p-5">
                                    <dt className="track-wide text-[0.55rem] text-text-tertiary">{f.title}</dt>
                                    <dd className="mt-2 text-body-sm text-text-primary">{f.fact ?? "Not yet mapped"}</dd>
                                    {f.label && <dd className="mt-2 text-caption font-normal text-signal-300">{f.label}</dd>}
                                </div>
                            ))}
                        </dl>
                    )}
                </Section>

                <Section title="Rent">
                    <dl className="grid grid-cols-2 gap-6 md:grid-cols-3">
                        <Stat label="Typical (average) asking rent" value={inr(l.avg_rent)} />
                        <Stat label="Median asking rent" value={inr(l.median_rent)} />
                        <Stat label="Listed range" value={`${inr(l.min_rent)}–${inr(l.max_rent)}`} />
                    </dl>
                    <p className="mt-4 text-caption font-normal text-text-tertiary">
                        Asking rents of listings in the NIVAAS sample, all home sizes together; they may have changed since collection.
                    </p>
                </Section>

                <Section title="Data freshness and coverage">
                    <DataFreshness amenitiesAsOf={l.amenities_as_of ?? null} measured={measured} scoresAsOf={l.features_computed_at} />
                </Section>

                <details className="rounded-2xl border border-line-dark bg-ink-raised/60 p-6">
                    <summary className="cursor-pointer text-body text-text-primary">Data and methods</summary>
                    <div className="mt-6 space-y-10">
                        <div>
                            <h3 className="font-sans text-body font-medium text-text-primary">The NIVAAS locality score</h3>
                            <p className="mt-2 max-w-3xl text-body-sm text-text-secondary">
                                {score(l.final_score)} / 100{l.final_rank ? `, rank #${l.final_rank} of ${l.rank_total}` : ""}. A fixed
                                weighted sum of scores derived from the listing sample, used as one term of the recommendation
                                engine. It is not a measure of neighbourhood quality; amenities and travel time are not part of it.
                            </p>
                            <div className="mt-4">
                                <ScoreTable locality={l} />
                            </div>
                        </div>
                        <div>
                            <h3 className="font-sans text-body font-medium text-text-primary">Accessibility measurements</h3>
                            <div className="mt-4">
                                <AccessibilityTable features={l.accessibility} />
                            </div>
                        </div>
                    </div>
                </details>
            </div>
            <CompareBar selection={selection} />
        </article>
    );
}

function Stat({ label, value }: { label: string; value: string }) {
    return (
        <div>
            <dt className="text-caption font-normal text-text-tertiary">{label}</dt>
            <dd className="mt-1 text-[1.5rem] font-light text-text-primary">{value}</dd>
        </div>
    );
}

function ScoreTable({ locality: l }: { locality: LocalityDetail }) {
    return (
        <div className="max-w-3xl">
            <table className="w-full text-left text-body-sm">
                <thead className="text-caption font-normal text-text-tertiary">
                    <tr>
                        <th className="py-1.5 pr-4 font-normal">Component</th>
                        <th className="hidden w-40 py-1.5 pr-4 font-normal sm:table-cell">
                            <span className="sr-only">Value bar</span>
                        </th>
                        <th className="py-1.5 pr-4 text-right font-normal">Value</th>
                        <th className="py-1.5 pr-4 text-right font-normal">Weight</th>
                        <th className="py-1.5 text-right font-normal">Points</th>
                    </tr>
                </thead>
                <tbody className="divide-y divide-line-dark">
                    {l.final_score_components.map((c) => (
                        <tr key={c.feature}>
                            <td className="py-2 pr-4 text-text-primary">{SCORE_LABELS[c.feature] ?? c.feature}</td>
                            <td className="hidden py-2 pr-4 sm:table-cell">
                                <ScoreBar value={c.value} label={SCORE_LABELS[c.feature] ?? c.feature} />
                            </td>
                            <td className="whitespace-nowrap py-2 pr-4 text-right font-mono text-text-secondary">{score(c.value)}</td>
                            <td className="whitespace-nowrap py-2 pr-4 text-right font-mono text-text-secondary">× {c.weight}</td>
                            <td className="py-2 text-right font-mono text-text-primary">{score(c.points)}</td>
                        </tr>
                    ))}
                </tbody>
                <tfoot>
                    <tr className="border-t border-line-dark">
                        <td colSpan={4} className="py-2 pr-4 text-text-secondary">
                            NIVAAS score
                        </td>
                        <td className="py-2 text-right font-mono text-text-primary">{score(l.final_score)}</td>
                    </tr>
                </tfoot>
            </table>
            {l.family_score_is_inventory_copy && l.final_score_expansion && (
                <ExpansionNote expansion={l.final_score_expansion} />
            )}
        </div>
    );
}

/**
 * The weights come from the backend (final_score_expansion), which folds the family and
 * student scores into the rent, inventory and rental-activity scores they are built from.
 */
function ExpansionNote({ expansion }: { expansion: Record<string, number> }) {
    const rent = expansion.rent_score ?? 0;
    const inventory = expansion.inventory_score ?? 0;
    const density = expansion.density_score ?? 0;
    const fmt = (w: number) => w.toFixed(3).replace(/0+$/, "").replace(/\.$/, "");
    return (
        <p className="mt-3 text-caption font-normal text-text-tertiary">
            The family score is currently a copy of the listing-inventory score, and the student score is a mix of
            the rent and inventory scores. Expanded, the NIVAAS score is {fmt(rent)} rent + {fmt(inventory)} inventory
            + {fmt(density)} rental activity. Rental activity is also a count of listed properties, so{" "}
            {fmt(inventory + density)} of the score reflects how many listings the sample holds for a locality, not
            its qualities as a place to live.
        </p>
    );
}
