import type { ReactNode } from "react";
import { Link, useParams } from "react-router-dom";

import { AccessibilityTable } from "@/components/AccessibilityTable";
import { AreaMap } from "@/components/AreaMap";
import { CompareBar } from "@/components/CompareSelection";
import { useCompareSelection } from "@/lib/useCompareSelection";
import { PageLayout } from "@/components/PageLayout";
import { ScoreBar } from "@/components/ScoreBar";
import { ErrorMessage, Loading } from "@/components/Status";
import { NivBot } from "@/components/nivbot/NivBot";
import { getLocality, type LocalityDetail } from "@/lib/api";
import { count, inr, score, SCORE_LABELS } from "@/lib/format";
import { useApi } from "@/lib/useApi";
import NotFoundPage from "@/pages/NotFoundPage";

export default function LocalityPage() {
    const { slug = "" } = useParams();
    const locality = useApi((signal) => getLocality(slug, signal), slug);

    if (locality.error?.status === 404) return <NotFoundPage what="locality" />;

    return (
        <PageLayout photo="courtyard" aside={locality.data && <NivBot locality={locality.data.name} contextKey={locality.data.name} />}>
            <Link to="/explore" className="text-body-sm text-text-secondary hover:text-text-primary">
                ← All localities
            </Link>
            {locality.loading && <Loading label="Loading locality" />}
            {locality.error && <ErrorMessage error={locality.error} onRetry={locality.retry} />}
            {locality.data && <LocalityView locality={locality.data} />}
        </PageLayout>
    );
}

function Section({ title, children, note }: { title: string; children: ReactNode; note?: ReactNode }) {
    return (
        <section className="border-t border-line-dark pt-8">
            <h2 className="text-display-sm text-[1.5rem] text-text-primary">{title}</h2>
            {note && <div className="mt-2 max-w-3xl text-body-sm text-text-secondary">{note}</div>}
            <div className="mt-6">{children}</div>
        </section>
    );
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string | undefined }) {
    return (
        <div>
            <dt className="text-caption font-normal text-text-tertiary">{label}</dt>
            <dd className="mt-1 font-mono text-display-sm text-[1.5rem] text-text-primary">{value}</dd>
            {hint && <dd className="mt-0.5 text-caption font-normal text-text-tertiary">{hint}</dd>}
        </div>
    );
}

function LocalityView({ locality: l }: { locality: LocalityDetail }) {
    const selection = useCompareSelection();
    const selected = selection.has(l.name);
    const asOf = l.accessibility.find((a) => a.as_of)?.as_of;

    return (
        <article className="mt-6 space-y-12">
            <header className="flex flex-wrap items-end justify-between gap-6">
                <div>
                    <h1 className="text-display-md text-text-primary sm:text-display-lg">{l.name}</h1>
                    <p className="mt-3 text-body text-text-secondary">
                        NIVAAS score <span className="font-mono text-text-primary">{score(l.final_score)}</span> / 100
                        {l.final_rank && (
                            <>
                                {" "}
                                · rank <span className="font-mono text-text-primary">#{l.final_rank}</span> of{" "}
                                {l.rank_total}
                            </>
                        )}
                    </p>
                </div>
                <button
                    onClick={() => selection.toggle(l.name)}
                    disabled={!selected && selection.full}
                    aria-pressed={selected}
                    className="btn-secondary"
                >
                    {selected ? "Added to comparison" : "Add to comparison"}
                </button>
            </header>

            <Section
                title="Rent and listings"
                note={
                    !l.reliable_sample &&
                    `Based on ${l.listing_count ?? 0} ${l.listing_count === 1 ? "listing" : "listings"}: treat these figures as indicative only.`
                }
            >
                <dl className="grid grid-cols-2 gap-6 md:grid-cols-4">
                    <Stat label="Average rent" value={inr(l.avg_rent)} hint="per month, all listing types" />
                    <Stat label="Median rent" value={inr(l.median_rent)} />
                    <Stat label="Rent range" value={`${inr(l.min_rent)}–${inr(l.max_rent)}`} />
                    <Stat
                        label="Listings"
                        value={count(l.listing_count)}
                        hint={l.property_count !== null ? `${count(l.property_count)} properties` : undefined}
                    />
                </dl>
            </Section>

            <Section
                title="How the NIVAAS score is built"
                note={`The score is a fixed weighted sum of ${l.final_score_components.length} locality scores derived from the listing sample. It is the platform term in the recommendation engine. Amenities and travel time are not part of it.`}
            >
                <ScoreTable locality={l} />
            </Section>

            <Section
                title="Amenities and transport"
                note={
                    <>
                        Counts of places mapped in OpenStreetMap around the locality's reference point, and straight-line
                        distances, not walking distances. Mapping completeness varies, so a low count can mean an area is
                        under-mapped. These figures are context and do not affect the score or recommendations
                        {asOf ? `. Data as of ${asOf}.` : "."}
                    </>
                }
            >
                <AccessibilityTable features={l.accessibility} />
                {l.location && (
                    <div className="mt-8">
                        <AreaMap lat={l.location.lat} lon={l.location.lon} name={l.name} />
                        <p className="mt-2 text-caption font-normal text-text-tertiary">
                            Reference point: OpenStreetMap match “{l.location.matched_name}” ({l.location.confidence}{" "}
                            confidence). Circles show the 1 km and 2 km radii. This is a point, not a boundary.
                        </p>
                    </div>
                )}
            </Section>
            <CompareBar selection={selection} />
        </article>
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
