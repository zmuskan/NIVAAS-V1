import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { CompareBar } from "@/components/CompareSelection";
import { LocalityCard } from "@/components/LocalityCard";
import { SiteHeader } from "@/components/SiteHeader";
import { Empty, ErrorMessage, Loading } from "@/components/Status";
import { NivBot } from "@/components/nivbot/NivBot";
import { getLocalities, type LocalitySummary } from "@/lib/api";
import { useApi } from "@/lib/useApi";
import { useCompareSelection } from "@/lib/useCompareSelection";
import { RENT_DATE, RENT_HISTORICAL } from "@/lib/rentData";

/** Cards shown before "Show more"; filters and sorting reset it. */
const PAGE_SIZE = 24;

/** Consumer labels, keyed as the backend's amenity_profile keys them (the one source of thresholds). */
const LABEL_FILTERS: { key: string; label: string }[] = [
    { key: "food", label: "Food options" },
    { key: "parks", label: "Parks and green spaces" },
    { key: "essentials", label: "Everyday essentials" },
    { key: "metro", label: "Metro nearby" },
    { key: "bus", label: "Bus stops" },
    { key: "healthcare", label: "Healthcare" },
    { key: "education", label: "Schools and colleges" },
    { key: "gyms", label: "Gyms" },
];

const RENT_BANDS: { key: string; label: string; max: number | null }[] = [
    { key: "any", label: "Any rent", max: null },
    { key: "25", label: "Up to ₹25k", max: 25000 },
    { key: "40", label: "Up to ₹40k", max: 40000 },
    { key: "60", label: "Up to ₹60k", max: 60000 },
];

type SortKey = "name" | "rent_asc" | "rent_desc";
const SORTS: { key: SortKey; label: string }[] = [
    { key: "name", label: "A to Z" },
    { key: "rent_asc", label: "Rent, low to high" },
    { key: "rent_desc", label: "Rent, high to low" },
];

function bySort(sort: SortKey) {
    return (a: LocalitySummary, b: LocalitySummary) => {
        if (sort === "name") return a.locality.localeCompare(b.locality);
        // Missing rent always last, whatever the direction.
        if (a.avg_rent === null && b.avg_rent === null) return a.locality.localeCompare(b.locality);
        if (a.avg_rent === null) return 1;
        if (b.avg_rent === null) return -1;
        const d = a.avg_rent - b.avg_rent;
        return (sort === "rent_desc" ? -d : d) || a.locality.localeCompare(b.locality);
    };
}

export default function ExplorePage() {
    const localities = useApi(getLocalities, "localities");
    const selection = useCompareSelection();
    const [search, setSearch] = useState("");
    const [sort, setSort] = useState<SortKey>("name");
    const [band, setBand] = useState("any");
    const [labels, setLabels] = useState<string[]>([]);
    const filterKey = JSON.stringify([search, sort, band, labels]);
    const [shown, setShown] = useState({ key: filterKey, count: PAGE_SIZE });
    const visible = shown.key === filterKey ? shown.count : PAGE_SIZE;

    const items = useMemo(() => localities.data?.items ?? [], [localities.data]);
    const threshold = localities.data?.min_reliable_listings;
    const measuredCount = items.filter((l) => l.amenity_measured).length;
    // With no locality measured, every amenity filter would empty the page: say so instead of offering them.
    const noneMeasured = items.length > 0 && items.every((l) => l.amenity_measured === false);
    const labelsSupported = !noneMeasured && items.some((l) => l.lifestyle_labels !== undefined);

    const rows = useMemo(() => {
        const needle = search.trim().toLowerCase();
        const ceiling = RENT_BANDS.find((b) => b.key === band)?.max ?? null;
        return items
            .filter((l) => !needle || l.locality.toLowerCase().includes(needle))
            .filter((l) => ceiling === null || (l.avg_rent !== null && l.avg_rent <= ceiling))
            .filter((l) => labels.every((k) => l.lifestyle_labels?.includes(k)))
            .sort(bySort(sort));
    }, [items, search, band, labels, sort]);

    const toggleLabel = (key: string) =>
        setLabels((cur) => (cur.includes(key) ? cur.filter((k) => k !== key) : [...cur, key]));

    return (
        <div className="relative min-h-screen bg-ink text-text-primary">
            <SiteHeader />
            <header className="mx-auto max-w-6xl px-5 pb-6 pt-28">
                <p className="track-wide text-[0.6rem] text-brass-300">Explore</p>
                <h1 className="mt-3 text-5xl text-text-primary sm:text-6xl">Bengaluru, neighbourhood by neighbourhood</h1>
                <p className="mt-4 max-w-2xl text-body text-text-secondary">
                    Browse every locality NIVAAS covers: typical asking rent in our {RENT_DATE} listing sample and what's mapped
                    nearby in OpenStreetMap. Not sure where to start?{" "}
                    <Link to="/find" className="text-text-primary underline underline-offset-4">
                        Take the five-question journey
                    </Link>
                    .
                </p>
            </header>

            <div className="mx-auto max-w-6xl px-5 pb-28">
                <div className="glass sticky top-20 z-20 rounded-2xl p-4">
                    <div className="grid gap-3 sm:grid-cols-[2fr_1fr]">
                        <label className="block">
                            <span className="sr-only">Search neighbourhoods</span>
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
                    </div>
                    <div className="mt-3 flex flex-wrap gap-2" role="radiogroup" aria-label="Typical rent">
                        {RENT_BANDS.map((b) => (
                            <button
                                key={b.key}
                                type="button"
                                role="radio"
                                aria-checked={band === b.key}
                                onClick={() => setBand(b.key)}
                                className="chip"
                            >
                                {b.label}
                            </button>
                        ))}
                    </div>
                    {labelsSupported && (
                        <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Nearby">
                            {LABEL_FILTERS.map((f) => (
                                <button
                                    key={f.key}
                                    type="button"
                                    aria-pressed={labels.includes(f.key)}
                                    onClick={() => toggleLabel(f.key)}
                                    className="chip"
                                >
                                    {f.label}
                                </button>
                            ))}
                        </div>
                    )}
                </div>

                {localities.loading && !localities.data && <Loading label="Loading neighbourhoods" />}
                {localities.error && <ErrorMessage error={localities.error} onRetry={localities.retry} />}
                {localities.data && (
                    <>
                        <p className="mt-6 text-body-sm text-text-secondary" aria-live="polite">
                            {rows.length} of {items.length} neighbourhoods.
                            {noneMeasured &&
                                " Nearby amenities have not been mapped for any of them yet, so amenity filters are not available."}
                            {labels.length > 0 &&
                                ` Amenity filters show only the ${measuredCount} neighbourhoods whose surroundings have been mapped; the others are hidden because they have not been measured, not because they lack facilities.`}
                        </p>
                        {rows.length === 0 ? (
                            <Empty title="No neighbourhood matches these filters" />
                        ) : (
                            <div className="mt-6 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
                                {rows.slice(0, visible).map((l) => {
                                    const selected = selection.has(l.locality);
                                    return (
                                        <LocalityCard
                                            key={l.locality}
                                            name={l.locality}
                                            rent={l.avg_rent}
                                            rentNote={
                                                l.reliable_sample
                                                    ? undefined
                                                    : `Small sample${threshold ? ` (under ${threshold} listings)` : ""}: indicative only`
                                            }
                                            highlights={l.highlights ?? []}
                                            measured={l.amenity_measured ?? l.has_location}
                                            footer={
                                                <button
                                                    type="button"
                                                    aria-pressed={selected}
                                                    aria-label={`Compare ${l.locality}`}
                                                    disabled={!selected && selection.full}
                                                    onClick={() => selection.toggle(l.locality)}
                                                    className="text-caption font-normal text-text-tertiary hover:text-text-primary disabled:opacity-40"
                                                >
                                                    {selected ? "✓ In comparison" : "+ Compare"}
                                                </button>
                                            }
                                        />
                                    );
                                })}
                            </div>
                        )}
                        <div className="mt-6 flex flex-wrap items-center gap-4 text-body-sm text-text-secondary">
                            <span>
                                Showing {Math.min(visible, rows.length)} of {rows.length}
                            </span>
                            {visible < rows.length && (
                                <button
                                    type="button"
                                    className="btn-secondary"
                                    onClick={() => setShown({ key: filterKey, count: visible + PAGE_SIZE })}
                                >
                                    Show {Math.min(PAGE_SIZE, rows.length - visible)} more
                                </button>
                            )}
                        </div>
                        <p className="mt-6 text-caption font-normal text-text-tertiary">
                            {RENT_HISTORICAL} Images are AI-generated illustrations, not photographs of these localities. Counts are of places mapped in OpenStreetMap and may not include every facility.
                        </p>
                    </>
                )}
            </div>
            <CompareBar selection={selection} />
            <NivBot contextKey="explore" />
        </div>
    );
}
