import { useState, type CSSProperties, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { MAX_COMPARE } from "@/lib/useCompareSelection";
import { PageLayout, PageTitle } from "@/components/PageLayout";
import { Empty, ErrorMessage, Loading } from "@/components/Status";
import { NivBot } from "@/components/nivbot/NivBot";
import { ApiError, getLocalities, getLocality, isMeasured, type LocalityDetail } from "@/lib/api";
import { accessValue, capitalise, count, inr, localityPath, NA, score, SCORE_LABELS } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Cell = { text: string; note?: string };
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

/** The single reason a locality has no accessibility data at all, if there is one. */
function blanketReason(l: LocalityDetail): string | null {
    if (l.accessibility.length === 0 || l.accessibility.some((a) => isMeasured(a.status))) return null;
    const reasons = new Set(l.accessibility.map((a) => a.reason ?? "not computed"));
    return reasons.size === 1 ? ([...reasons][0] ?? null) : null;
}

function buildRows(list: LocalityDetail[]): Row[] {
    const rows: Row[] = [
        {
            label: "NIVAAS score",
            hint: "0–100, with city rank",
            cells: list.map((l) => ({ text: `${score(l.final_score)}  #${l.final_rank ?? NA}` })),
        },
        { label: "Average rent", cells: list.map((l) => ({ text: inr(l.avg_rent) })) },
        { label: "Median rent", cells: list.map((l) => ({ text: inr(l.median_rent) })) },
        { label: "Rent range", cells: list.map((l) => ({ text: `${inr(l.min_rent)}–${inr(l.max_rent)}` })) },
        {
            label: "Listings",
            cells: list.map((l) => ({
                text: count(l.listing_count),
                note: l.reliable_sample ? undefined : `fewer than ${l.min_reliable_listings} listings: small sample`,
            })),
        },
    ];
    const familyIsCopy = list.every((l) => l.family_score_is_inventory_copy);
    for (const key of Object.keys(SCORE_LABELS)) {
        rows.push({
            label: SCORE_LABELS[key] ?? key,
            hint: key === "family_score" && familyIsCopy ? "currently equal to listing inventory" : "score component",
            cells: list.map((l) => ({ text: score(l.final_score_components.find((c) => c.feature === key)?.value) })),
        });
    }
    const blanket = list.map(blanketReason);
    const features = list[0]?.accessibility.map((a) => a.feature) ?? [];
    for (const feature of features) {
        const values = list.map((l) => l.accessibility.find((a) => a.feature === feature));
        if (values.every((v) => !v || !isMeasured(v.status))) continue; // no locality has it: omit the row
        rows.push({
            label: capitalise(values.find(Boolean)?.label ?? feature),
            hint: "OpenStreetMap",
            cells: values.map((v, i) => {
                if (v && isMeasured(v.status)) return { text: accessValue(v) };
                // A locality with no accessibility data at all is explained once, below the table.
                return blanket[i] ? { text: NA } : { text: "Not available", note: v?.reason ?? "not computed" };
            }),
        });
    }
    return rows;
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
    const allMissing = list.length > 0 && list.every((l) => l.accessibility.every((a) => !isMeasured(a.status)));
    const noAccess = allMissing
        ? []
        : list.flatMap((l) => {
              const reason = blanketReason(l);
              return reason ? [`${l.name} has no accessibility data: ${reason}.`] : [];
          });

    return (
        <PageLayout photo="metro" aside={<NivBot compare={list.map((l) => l.name)} contextKey={`compare:${key}`} />}>
            <PageTitle title="Compare localities">
                Figures side by side. Nothing is marked better or worse: which rent or distance suits you depends on what
                you need.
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
                    {noAccess.map((note) => (
                        <p key={note} className="border-t border-line-dark px-4 py-2 text-caption font-normal text-brass-300">
                            {note}
                        </p>
                    ))}
                    <p className="border-t border-line-dark px-4 py-2 text-caption font-normal text-text-tertiary">
                        {allMissing
                            ? "None of these localities has amenity data, so only rent, listings and scores are compared."
                            : "OpenStreetMap rows count mapped places and straight-line distances. Fewer mapped amenities does not necessarily mean fewer real ones. Rows with no data for any locality are left out."}
                    </p>
                </div>
            )}
        </PageLayout>
    );
}

/** The URL may hold a slug while the API returns the display name; match either when removing. */
function nameKey(l: LocalityDetail, names: string[]): string {
    const slug = l.name.toLowerCase().replace(/\s+/g, "-");
    return names.find((n) => n.toLowerCase() === l.name.toLowerCase() || n.toLowerCase() === slug) ?? l.name;
}

function AddLocality({ current, onAdd }: { current: string[]; onAdd: (name: string) => void }) {
    const all = useApi(getLocalities, "localities");
    const [value, setValue] = useState("");
    const [error, setError] = useState<string | null>(null);
    const full = current.length >= MAX_COMPARE;

    const submit = (event: FormEvent) => {
        event.preventDefault();
        const match = all.data?.items.find((l) => l.locality.toLowerCase() === value.trim().toLowerCase());
        if (!match) {
            setError("Pick a locality from the list.");
            return;
        }
        if (current.some((n) => n.toLowerCase() === match.locality.toLowerCase())) {
            setError(`${match.locality} is already in the comparison.`);
            return;
        }
        setError(null);
        setValue("");
        onAdd(match.locality);
    };

    return (
        <form onSubmit={submit} className="mt-8 flex max-w-xl flex-wrap items-start gap-3">
            <label className="min-w-0 flex-1">
                <span className="sr-only">Locality to add</span>
                <input
                    list="compare-localities"
                    value={value}
                    disabled={full}
                    onChange={(e) => setValue(e.target.value)}
                    placeholder={full ? `Up to ${MAX_COMPARE} localities` : "Add a locality"}
                    className="field"
                />
                <datalist id="compare-localities">
                    {all.data?.items.map((l) => <option key={l.locality} value={l.locality} />)}
                </datalist>
            </label>
            <button type="submit" disabled={full} className="btn-secondary">
                Add
            </button>
            {error && (
                <p role="alert" className="w-full text-body-sm text-danger">
                    {error}
                </p>
            )}
        </form>
    );
}
