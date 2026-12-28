import { useEffect, useState, type CSSProperties, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { MAX_COMPARE } from "@/lib/useCompareSelection";
import { PageLayout, PageTitle } from "@/components/PageLayout";
import { Empty, ErrorMessage, Loading } from "@/components/Status";
import { NivBot } from "@/components/nivbot/NivBot";
import { ApiError, getLocalities, getLocality, isMeasured, type LocalityDetail } from "@/lib/api";
import { count, distance, inr, localityPath, score } from "@/lib/format";
import { RENT_DATE, RENT_HISTORICAL } from "@/lib/rentData";
import { useApi } from "@/lib/useApi";

type Cell = { text: string; note?: string | undefined };
type Row = { label: string; hint?: string; cells: Cell[] };

async function loadAll(names: string[], signal: AbortSignal) {
    const settled = await Promise.allSettled(names.map((n) => getLocality(n, signal)));
    const found: LocalityDetail[] = [];
    const missing: string[] = [];
    settled.forEach((r, i) => {
        if (r.status === "fulfilled") found.push(r.value);
        else if (r.reason instanceof ApiError && r.reason.status === 404) missing.push(names[i] ?? "");
        else throw r.reason;
    });
    return { found, missing };
}

const NOT_YET = "Not yet mapped";

/** A measured accessibility value, or null (never zero) when it was not measured. */
function value(l: LocalityDetail, feature: string): number | null {
    const f = l.accessibility.find((a) => a.feature === feature);
    return f && isMeasured(f.status) ? f.value : null;
}

/** Practical rows only. Each amenity row reads "Not yet mapped" for an unmeasured locality, never 0. */
const AMENITY_ROWS: { label: string; hint: string; feature: string; unit?: "m" }[] = [
    { label: "Nearest metro station", hint: "straight line, not travel distance", feature: "nearest_metro_station_m", unit: "m" },
    { label: "Bus stops", hint: "mapped within 500 m", feature: "bus_stops_500m" },
    { label: "Food options", hint: "restaurants and cafés mapped within 1 km", feature: "restaurants_1km" },
    { label: "Parks and green spaces", hint: "mapped within 1 km", feature: "parks_1km" },
    { label: "Grocery stores", hint: "mapped within 1 km", feature: "supermarkets_1km" },
    { label: "Pharmacies", hint: "mapped within 1 km", feature: "pharmacies_1km" },
    { label: "Hospitals", hint: "mapped within 2 km", feature: "hospitals_2km" },
    { label: "Clinics", hint: "mapped within 1 km", feature: "clinics_1km" },
    { label: "Schools", hint: "mapped within 2 km", feature: "schools_2km" },
    { label: "Colleges", hint: "mapped within 2 km", feature: "colleges_2km" },
    { label: "Gyms", hint: "mapped within 1 km", feature: "gyms_1km" },
];

function buildRows(list: LocalityDetail[]): Row[] {
    const rows: Row[] = [
        {
            label: "Typical asking rent",
            hint: `average, a month, ${RENT_DATE}`,
            cells: list.map((l) => ({
                text: inr(l.avg_rent),
                note: l.reliable_sample ? undefined : "small sample: indicative only",
            })),
        },
        { label: "Median asking rent", cells: list.map((l) => ({ text: inr(l.median_rent) })) },
        { label: "Listed range", cells: list.map((l) => ({ text: `${inr(l.min_rent)}–${inr(l.max_rent)}` })) },
    ];
    for (const r of AMENITY_ROWS) {
        rows.push({
            label: r.label,
            hint: r.hint,
            cells: list.map((l) => {
                const v = value(l, r.feature);
                if (v === null) return { text: NOT_YET };
                return { text: r.unit === "m" ? distance(v) : count(v) };
            }),
        });
    }
    return rows;
}

/** Plain-language differences: facts only, no verdict on which locality is better. */
function differences(list: LocalityDetail[]): string[] {
    const out: string[] = [];
    const rented = list.filter((l) => l.avg_rent !== null);
    if (rented.length >= 2) {
        const sorted = [...rented].sort((a, b) => (a.avg_rent ?? 0) - (b.avg_rent ?? 0));
        const lo = sorted[0]!;
        const hi = sorted[sorted.length - 1]!;
        const gap = (hi.avg_rent ?? 0) - (lo.avg_rent ?? 0);
        if (gap > 0) out.push(`In the ${RENT_DATE} data, typical asking rent is ${inr(gap)} a month lower in ${lo.name} than in ${hi.name}.`);
    }
    const metro = list.map((l) => ({ l, v: value(l, "nearest_metro_station_m") })).filter((x) => x.v !== null);
    if (metro.length >= 2) {
        const s = [...metro].sort((a, b) => (a.v ?? 0) - (b.v ?? 0));
        out.push(
            `The nearest mapped metro station is closest to ${s[0]!.l.name} (${distance(s[0]!.v)} in a straight line) and farthest from ${s[s.length - 1]!.l.name} (${distance(s[s.length - 1]!.v)}).`,
        );
    }
    const food = list.map((l) => ({ l, v: value(l, "restaurants_1km") })).filter((x) => x.v !== null);
    if (food.length >= 2) {
        const s = [...food].sort((a, b) => (b.v ?? 0) - (a.v ?? 0));
        if ((s[0]!.v ?? 0) > (s[s.length - 1]!.v ?? 0))
            out.push(`${s[0]!.l.name} has the most food options mapped within 1 km (${count(s[0]!.v)}).`);
    }
    const unmapped = list.filter((l) => !(l.amenity_measured ?? l.accessibility.some((a) => isMeasured(a.status))));
    if (unmapped.length)
        out.push(
            `${unmapped.map((l) => l.name).join(" and ")} ${unmapped.length === 1 ? "has" : "have"} not been mapped yet, so nearby facilities cannot be compared for ${unmapped.length === 1 ? "it" : "them"}.`,
        );
    return out;
}

export default function ComparePage() {
    const [params, setParams] = useSearchParams();
    const names = [...new Set(params.getAll("l"))].slice(0, MAX_COMPARE);
    const key = names.join("|");
    const result = useApi((signal) => loadAll(names, signal), key);

    const setNames = (next: string[]) => {
        const p = new URLSearchParams();
        next.forEach((n) => p.append("l", n));
        setParams(p);
    };

    const list = result.data?.found ?? [];
    const notes = differences(list);

    return (
        <PageLayout photo="metro" aside={<NivBot compare={list.map((l) => l.name)} contextKey={`compare:${key}`} />}>
            <PageTitle title="Compare localities">
                Rent and what's mapped nearby, side by side. Nothing is marked better or worse: which rent or
                distance suits you depends on what you need.
            </PageTitle>

            <AddLocality current={names} onAdd={(n) => setNames([...names, n])} />

            {names.length === 0 && (
                <Empty title="Choose localities to compare">
                    Add up to {MAX_COMPARE} above, or select them on the <Link to="/explore">Explore</Link> page.
                </Empty>
            )}
            {names.length > 0 && result.loading && <Loading label="Loading localities" />}
            {result.error && <ErrorMessage error={result.error} onRetry={result.retry} />}
            {result.data && result.data.missing.length > 0 && (
                <p role="alert" className="mt-6 text-body-sm text-brass-300">
                    Not found: {result.data.missing.join(", ")}.
                </p>
            )}
            {list.length > 0 && (
                <div className="mt-8 overflow-x-auto rounded border border-line-dark">
                    {/* Narrow columns on phones so two localities fit without scrolling; more scroll sideways with the metric column pinned. */}
                    <table
                        className="w-full table-fixed text-left text-body-sm min-w-[calc(7rem_+_var(--cols)_*_7rem)] sm:min-w-[calc(14rem_+_var(--cols)_*_10rem)]"
                        style={{ "--cols": list.length } as CSSProperties}
                    >
                        <thead className="bg-ink-raised">
                            <tr>
                                <th scope="col" className="sticky left-0 z-10 w-28 bg-ink-raised px-2 py-3 sm:w-56 sm:px-4">
                                    <span className="sr-only">Metric</span>
                                </th>
                                {list.map((l) => (
                                    <th key={l.name} scope="col" className="px-2 py-3 text-right font-normal sm:px-4">
                                        <Link to={localityPath(l.name)} className="text-text-primary hover:underline">
                                            {l.name}
                                        </Link>
                                        <button
                                            onClick={() => setNames(names.filter((n) => n !== nameKey(l, names)))}
                                            className="ml-2 text-text-tertiary hover:text-danger"
                                            aria-label={`Remove ${l.name}`}
                                        >
                                            ×
                                        </button>
                                    </th>
                                ))}
                            </tr>
                        </thead>
                        <tbody className="divide-y divide-line-dark">
                            {buildRows(list).map((row) => (
                                <tr key={row.label}>
                                    <th scope="row" className="sticky left-0 z-10 bg-ink px-2 py-2.5 text-left font-normal sm:px-4">
                                        <span className="text-text-secondary">{row.label}</span>
                                        {row.hint && (
                                            <span className="block text-caption font-normal text-text-tertiary">
                                                {row.hint}
                                            </span>
                                        )}
                                    </th>
                                    {row.cells.map((cell, i) => (
                                        <td
                                            key={i}
                                            className="whitespace-pre-wrap break-words px-2 py-2.5 text-right font-mono text-text-primary sm:px-4"
                                        >
                                            {cell.text}
                                            {cell.note && (
                                                <span className="block whitespace-normal font-sans text-caption font-normal text-brass-300">
                                                    {cell.note}
                                                </span>
                                            )}
                                        </td>
                                    ))}
                                </tr>
                            ))}
                        </tbody>
                    </table>
                    <p className="border-t border-line-dark px-4 py-2 text-caption font-normal text-text-tertiary">
                        {RENT_HISTORICAL} Amenity rows count places mapped in OpenStreetMap; fewer mapped places does not necessarily mean
                        fewer real ones. Distances are straight-line from each locality's reference point.
                    </p>
                </div>
            )}
            {notes.length > 0 && (
                <section className="mt-8">
                    <h2 className="text-[1.5rem] text-text-primary">The main differences</h2>
                    <ul className="mt-3 space-y-2">
                        {notes.map((n) => (
                            <li key={n} className="flex gap-2.5 text-body-sm text-text-secondary">
                                <span aria-hidden className="mt-2 size-1 shrink-0 rounded-full bg-brass-300" />
                                {n}
                            </li>
                        ))}
                    </ul>
                </section>
            )}
            {list.length > 0 && (
                <details className="mt-8 rounded-2xl border border-line-dark bg-ink-raised/60 p-5">
                    <summary className="cursor-pointer text-body-sm text-text-primary">Data and methods</summary>
                    <p className="mt-3 text-body-sm text-text-secondary">
                        The NIVAAS locality score is a fixed weighted sum of listing-derived scores, not a measure of
                        neighbourhood quality.
                    </p>
                    <ul className="mt-3 space-y-1 text-body-sm text-text-secondary">
                        {list.map((l) => (
                            <li key={l.name}>
                                {l.name}: {score(l.final_score)} / 100, from {count(l.listing_count)} listings
                                {l.reliable_sample ? "" : " (small sample)"}
                            </li>
                        ))}
                    </ul>
                </details>
            )}
        </PageLayout>
    );
}

/** The URL may hold a slug while the API returns the display name; match either when removing. */
function nameKey(l: LocalityDetail, names: string[]): string {
    const slug = l.name.toLowerCase().replace(/\s+/g, "-");
    return names.find((n) => n.toLowerCase() === l.name.toLowerCase() || n.toLowerCase() === slug) ?? l.name;
}

/**
 * The list of localities takes a few seconds to load, longer on a phone. A name added before
 * it arrives is held and checked then, instead of being rejected as unknown.
 */
function AddLocality({ current, onAdd }: { current: string[]; onAdd: (name: string) => void }) {
    const all = useApi(getLocalities, "localities");
    const [value, setValue] = useState("");
    const [waiting, setWaiting] = useState(false);
    const [problem, setProblem] = useState<string | null>(null);
    const full = current.length >= MAX_COMPARE;
    const items = all.data?.items;
    const empty = items?.length === 0;
    const typed = value.trim();

    const add = (list: { locality: string }[]) => {
        const match = list.find((l) => l.locality.toLowerCase() === typed.toLowerCase());
        if (!match) {
            setProblem(`No locality called “${typed}”. Pick one from the list.`);
        } else if (current.some((n) => n.toLowerCase() === match.locality.toLowerCase())) {
            setProblem(`${match.locality} is already in the comparison.`);
        } else {
            setProblem(null);
            setValue("");
            onAdd(match.locality);
        }
    };

    useEffect(() => {
        if (!waiting || !items) return;
        setWaiting(false);
        if (items.length) add(items);
        // Runs once, when the list a held name is waiting for arrives.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [waiting, items]);

    const submit = (event: FormEvent) => {
        event.preventDefault();
        if (!typed) {
            setProblem("Type a locality name first.");
        } else if (items) {
            add(items);
        } else {
            setProblem(null);
            setWaiting(true);
            if (all.error) all.retry();
        }
    };

    return (
        <form onSubmit={submit} className="mt-8 flex max-w-xl flex-wrap items-start gap-3">
            <label className="min-w-0 flex-1">
                <span className="sr-only">Locality to add</span>
                <input
                    list="compare-localities"
                    value={value}
                    disabled={full}
                    onChange={(e) => {
                        setValue(e.target.value);
                        setWaiting(false);
                        setProblem(null);
                    }}
                    placeholder={full ? `Up to ${MAX_COMPARE} localities` : "Add a locality"}
                    className="field"
                />
                <datalist id="compare-localities">
                    {items?.map((l) => <option key={l.locality} value={l.locality} />)}
                </datalist>
            </label>
            <button type="submit" disabled={full || empty || (waiting && all.loading)} className="btn-secondary">
                Add
            </button>
            <p role="status" className="w-full text-body-sm text-text-secondary empty:hidden">
                {all.loading && !items && typed
                    ? waiting
                        ? `Loading the locality list. “${typed}” will be added when it arrives.`
                        : "Loading the locality list…"
                    : ""}
            </p>
            {(all.error || empty) && !all.loading && (
                <p role="alert" className="w-full text-body-sm text-danger">
                    {empty ? "No localities are available to add right now." : "The locality list could not be loaded."}{" "}
                    <button type="button" onClick={all.retry} className="underline underline-offset-4">
                        Try again
                    </button>
                </p>
            )}
            {problem && (
                <p role="alert" className="w-full text-body-sm text-danger">
                    {problem}
                </p>
            )}
        </form>
    );
}
