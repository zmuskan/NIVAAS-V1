import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { CompareBar } from "@/components/CompareSelection";
import { useCompareSelection, type CompareSelection } from "@/lib/useCompareSelection";
import { PageLayout, PageTitle } from "@/components/PageLayout";
import { Empty, ErrorMessage, Loading } from "@/components/Status";
import { NivBot } from "@/components/nivbot/NivBot";
import { getLocalities, type LocalitySummary } from "@/lib/api";
import { count, distance, inr, localityPath, score } from "@/lib/format";
import { useApi } from "@/lib/useApi";

/** Rows shown before "Show more"; filters and sorting reset it. */
const PAGE_SIZE = 25;

type SortKey = "score" | "rent_asc" | "rent_desc" | "listings" | "metro" | "name";

const SORTS: { key: SortKey; label: string }[] = [
    { key: "score", label: "NIVAAS score" },
    { key: "rent_asc", label: "Rent, low to high" },
    { key: "rent_desc", label: "Rent, high to low" },
    { key: "listings", label: "Most listings" },
    { key: "metro", label: "Nearest mapped metro" },
    { key: "name", label: "Name" },
];

/** Sort with missing values always last, whatever the direction. */
function bySort(sort: SortKey) {
    const pick: Record<SortKey, (l: LocalitySummary) => number | string | null> = {
        score: (l) => l.final_score,
        rent_asc: (l) => l.avg_rent,
        rent_desc: (l) => l.avg_rent,
        listings: (l) => l.listing_count,
        metro: (l) => l.nearest_metro_station_m,
        name: (l) => l.locality,
    };
    const descending = sort === "score" || sort === "rent_desc" || sort === "listings";
    return (a: LocalitySummary, b: LocalitySummary) => {
        const x = pick[sort](a);
        const y = pick[sort](b);
        if (x === null && y === null) return a.locality.localeCompare(b.locality);
        if (x === null) return 1;
        if (y === null) return -1;
        const order = typeof x === "string" ? x.localeCompare(y as string) : (x as number) - (y as number);
        return (descending ? -order : order) || a.locality.localeCompare(b.locality);
    };
}

export default function ExplorePage() {
    const localities = useApi(getLocalities, "localities");
    const selection = useCompareSelection();
    const [search, setSearch] = useState("");
    const [sort, setSort] = useState<SortKey>("score");
    const [maxRent, setMaxRent] = useState("");
    const [reliableOnly, setReliableOnly] = useState(false);
    const [mappedOnly, setMappedOnly] = useState(false);
    const filterKey = JSON.stringify([search, sort, maxRent, reliableOnly, mappedOnly]);
    const [shown, setShown] = useState({ key: filterKey, count: PAGE_SIZE });
    const visible = shown.key === filterKey ? shown.count : PAGE_SIZE;

    const rows = useMemo(() => {
        const needle = search.trim().toLowerCase();
        const ceiling = Number(maxRent) > 0 ? Number(maxRent) : null;
        return (localities.data?.items ?? [])
            .filter((l) => !needle || l.locality.toLowerCase().includes(needle))
            .filter((l) => ceiling === null || (l.avg_rent !== null && l.avg_rent <= ceiling))
            .filter((l) => !reliableOnly || l.reliable_sample)
            .filter((l) => !mappedOnly || l.has_location)
            .sort(bySort(sort));
    }, [localities.data, search, maxRent, reliableOnly, mappedOnly, sort]);

    const total = localities.data?.items.length ?? 0;
    const threshold = localities.data?.min_reliable_listings;
    const mapped = localities.data?.items.filter((l) => l.has_location).length ?? 0;

    return (
        <PageLayout photo="avenue" aside={<NivBot contextKey="explore" />}>
            <PageTitle title="Explore localities">
                Every locality NIVAAS scores, with rent and listings from the listing sample and, where the locality
                could be placed on the map, distances and counts from OpenStreetMap.
            </PageTitle>

            <div className="mt-8 grid gap-3 sm:grid-cols-2 lg:grid-cols-[2fr_1fr_1fr]">
                <label className="block">
                    <span className="sr-only">Search localities</span>
                    <input
                        type="search"
                        value={search}
                        onChange={(e) => setSearch(e.target.value)}
                        placeholder="Search by name"
                        className="field"
                    />
                </label>
                <label className="block">
                    <span className="sr-only">Sort by</span>
                    <select value={sort} onChange={(e) => setSort(e.target.value as SortKey)} className="field">
                        {SORTS.map((s) => (
                            <option key={s.key} value={s.key}>
                                Sort: {s.label}
                            </option>
                        ))}
                    </select>
                </label>
                <label className="block">
                    <span className="sr-only">Maximum average rent</span>
                    <input
                        type="number"
                        inputMode="numeric"
                        min={0}
                        step={1000}
                        value={maxRent}
                        onChange={(e) => setMaxRent(e.target.value)}
                        placeholder="Max average rent (₹)"
                        className="field font-mono"
                    />
                </label>
            </div>
            <div className="mt-3 flex flex-wrap gap-x-6 gap-y-2 text-body-sm text-text-secondary">
                <label className="flex items-center gap-2">
                    <input
                        type="checkbox"
                        checked={reliableOnly}
                        onChange={(e) => setReliableOnly(e.target.checked)}
                        className="accent-signal-500"
                    />
                    {threshold !== undefined ? `At least ${threshold} listings` : "Reliable sample only"}
                </label>
                <label className="flex items-center gap-2">
                    <input
                        type="checkbox"
                        checked={mappedOnly}
                        onChange={(e) => setMappedOnly(e.target.checked)}
                        className="accent-signal-500"
                    />
                    Has amenity data
                </label>
            </div>

            {localities.loading && <Loading label="Loading localities" />}
            {localities.error && <ErrorMessage error={localities.error} onRetry={localities.retry} />}
            {localities.data && (
                <>
                    <p className="mt-6 text-body-sm text-text-secondary">
                        {rows.length} of {total} match. {mapped} of {total} have a measured metro distance and amenity
                        counts. “–” means not measured, never zero: the locality could not be placed reliably on the
                        map, or its search area extends beyond the area whose OpenStreetMap amenities were ingested.
                    </p>
                    {rows.length === 0 ? (
                        <Empty title="No locality matches these filters" />
                    ) : (
                        <>
                            <LocalityTable
                                rows={rows.slice(0, visible)}
                                selection={selection}
                                threshold={localities.data.min_reliable_listings}
                            />
                            <div className="mt-3 flex flex-wrap items-center gap-4 text-body-sm text-text-secondary">
                                <span>
                                    Showing {Math.min(visible, rows.length)} of {rows.length}
                                </span>
                                {visible < rows.length && (
                                    <button
                                        type="button"
                                        className="rounded border border-line-dark px-3 py-1.5 text-text-primary hover:bg-ink-raised"
                                        onClick={() => setShown({ key: filterKey, count: visible + PAGE_SIZE })}
                                    >
                                        Show {Math.min(PAGE_SIZE, rows.length - visible)} more
                                    </button>
                                )}
                            </div>
                        </>
                    )}
                </>
            )}
            <CompareBar selection={selection} />
        </PageLayout>
    );
}

function LocalityTable({
    rows,
    selection,
    threshold,
}: {
    rows: LocalitySummary[];
    selection: CompareSelection;
    threshold: number;
}) {
    return (
        <div className="mt-4 max-h-[70vh] overflow-auto rounded border border-line-dark">
            <table className="w-full min-w-[56rem] text-left text-body-sm">
                <thead className="sticky top-0 z-10 bg-ink-raised text-caption font-normal text-text-secondary">
                    <tr>
                        <th scope="col" className="sticky left-0 z-20 bg-ink-raised px-4 py-3 font-normal">
                            Locality
                        </th>
                        <th scope="col" className="px-3 py-3 text-right font-normal" title="Platform score, 0–100">
                            NIVAAS score
                        </th>
                        <th scope="col" className="px-3 py-3 text-right font-normal">
                            Avg rent
                        </th>
                        <th scope="col" className="px-3 py-3 text-right font-normal">
                            Listings
                        </th>
                        <th scope="col" className="px-3 py-3 text-right font-normal" title="Straight-line distance">
                            Nearest metro
                        </th>
                        <th scope="col" className="px-3 py-3 text-right font-normal" title="Mapped in OpenStreetMap">
                            Hospitals ≤2 km
                        </th>
                        <th scope="col" className="px-3 py-3 text-right font-normal" title="Mapped in OpenStreetMap">
                            Groceries ≤1 km
                        </th>
                        <th scope="col" className="px-3 py-3 text-right font-normal" title="Mapped in OpenStreetMap">
                            Parks ≤1 km
                        </th>
                        <th scope="col" className="px-4 py-3 text-center font-normal">
                            Compare
                        </th>
                    </tr>
                </thead>
                <tbody className="divide-y divide-line-dark">
                    {rows.map((l) => (
                        <tr key={l.locality} className="hover:bg-ink-raised">
                            <th scope="row" className="sticky left-0 bg-ink px-4 py-2.5 text-left font-normal">
                                <Link to={localityPath(l.locality)} className="text-text-primary hover:underline">
                                    {l.locality}
                                </Link>
                            </th>
                            <td className="px-3 py-2.5 text-right font-mono">
                                {score(l.final_score)}
                                <span className="ml-2 text-text-tertiary">#{l.final_rank}</span>
                            </td>
                            <td className="px-3 py-2.5 text-right font-mono">{inr(l.avg_rent)}</td>
                            <td className="px-3 py-2.5 text-right font-mono">
                                {count(l.listing_count)}
                                {!l.reliable_sample && (
                                    <span className="ml-1 text-brass-500" title={`Fewer than ${threshold} listings: small sample`}>
                                        *
                                    </span>
                                )}
                            </td>
                            <td className="px-3 py-2.5 text-right font-mono">{distance(l.nearest_metro_station_m)}</td>
                            <td className="px-3 py-2.5 text-right font-mono">{count(l.hospitals_2km)}</td>
                            <td className="px-3 py-2.5 text-right font-mono">{count(l.supermarkets_1km)}</td>
                            <td className="px-3 py-2.5 text-right font-mono">{count(l.parks_1km)}</td>
                            <td className="px-4 py-2.5 text-center">
                                <input
                                    type="checkbox"
                                    aria-label={`Compare ${l.locality}`}
                                    checked={selection.has(l.locality)}
                                    disabled={!selection.has(l.locality) && selection.full}
                                    onChange={() => selection.toggle(l.locality)}
                                    className="accent-signal-500"
                                />
                            </td>
                        </tr>
                    ))}
                </tbody>
            </table>
            <p className="border-t border-line-dark px-4 py-2 text-caption font-normal text-text-tertiary">
                * Fewer than {threshold} listings: rent and scores rest on a small sample. Distances are straight-line from the
                locality's reference point.
            </p>
        </div>
    );
}
