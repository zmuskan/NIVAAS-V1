import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { CompareBar } from "@/components/CompareSelection";
import { useCompareSelection } from "@/lib/useCompareSelection";
import { PageLayout, PageTitle } from "@/components/PageLayout";
import { ScoreBreakdown } from "@/components/ScoreBreakdown";
import { Empty, ErrorMessage, Loading } from "@/components/Status";
import { NivBot } from "@/components/nivbot/NivBot";
import {
    getRecommendationOptions,
    getRecommendations,
    type NivBotState,
    type Priority,
    type Recommendation,
    type RecommendationOptions,
    type RecommendationQuery,
    type RecommendationResult,
} from "@/lib/api";
import { count, inr, localityPath, score } from "@/lib/format";
import { useApi, type ApiState } from "@/lib/useApi";

const BUDGET_PRESETS = [
    { label: "Under ₹15k", min: 0, max: 15000 },
    { label: "₹15k–25k", min: 15000, max: 25000 },
    { label: "₹25k–40k", min: 25000, max: 40000 },
    { label: "₹40k–60k", min: 40000, max: 60000 },
    { label: "₹60k+", min: 60000, max: 200000 },
];

/**
 * Display names only. What each choice does to the score is the engine's own
 * description, from /recommend/options (lifestyle_details, priority_details).
 */
const PRIORITY_LABELS: Record<Priority, string> = {
    affordable: "Lower rent",
    choices: "More homes to choose from",
    active: "Busy rental market",
    quiet: "Quieter rental market",
};

/** "young professional" is the same engine term as "professional", so it is not offered twice. */
const LIFESTYLE_LABELS: Record<string, string> = {
    student: "Student",
    professional: "Working professional",
    couple: "Couple",
    family: "Family",
};

function isPriority(value: string | null): value is Priority {
    return value !== null && value in PRIORITY_LABELS;
}

function readQuery(params: URLSearchParams): RecommendationQuery | null {
    const min = Number(params.get("min"));
    const max = Number(params.get("max"));
    if (!params.has("max") || !Number.isFinite(min) || !Number.isFinite(max) || max <= 0 || min > max) return null;
    const priority = params.get("priority");
    return {
        min_budget: min,
        max_budget: max,
        user_type: params.get("who") || null,
        office_locality: params.get("work") || null,
        priority: isPriority(priority) ? priority : null,
        limit: 10,
    };
}

/** NivBot conversation state equivalent to a recommendation request with this search. */
function findSeedState(query: RecommendationQuery, ranked: string[], defaultPriority: Priority): NivBotState {
    return {
        localities: ranked.slice(0, 3),
        intent: "recommendation",
        attributes: [],
        budget_min: query.min_budget,
        budget_max: query.max_budget,
        budget_qualitative: false,
        lifestyle: query.user_type,
        // The API applies its default priority when none is sent; NivBot must use the same.
        priority: query.priority ?? defaultPriority,
        work_area: query.office_locality ? query.office_locality.replace(/_/g, " ") : null,
        discussed: [],
        turns: 0,
        ranked: ranked.slice(0, 5),
    };
}

export default function FindPage() {
    const [params, setParams] = useSearchParams();
    const query = readQuery(params);
    const options = useApi(getRecommendationOptions, "options");
    const queryKey = query ? JSON.stringify(query) : "none";
    const recommendations = useApi(
        (signal) => (query ? getRecommendations(query, signal) : Promise.resolve(null)),
        queryKey,
    );
    // NivBot gets the current top matches so "compare these" resolves, and
    // starts from this search so "why is the first one top?" explains the
    // match score of this ranking.
    const ranked = recommendations.data?.items.map((i) => i.locality) ?? [];
    const topNames = ranked.slice(0, 3);
    const seed =
        query && ranked.length && options.data ? findSeedState(query, ranked, options.data.default_priority) : null;

    return (
        <PageLayout
            photo="towers"
            aside={<NivBot compare={topNames} contextKey={`${queryKey}|${ranked.join(",")}`} seedState={seed} />}
        >
            <PageTitle title="Find a locality">
                Set a budget and what matters to you. The NIVAAS recommendation engine ranks localities using rent,
                listing inventory and the platform's locality scores, and shows exactly how each score was built.
            </PageTitle>

            <div className="mt-10 grid gap-10 lg:grid-cols-[22rem_1fr]">
                <section aria-label="Your preferences" className="min-w-0">
                    {options.loading && !options.data && <Loading label="Loading options" />}
                    {/* One message when the server is unreachable; its retry reloads both requests. */}
                    {options.error && (
                        <ErrorMessage
                            error={options.error}
                            onRetry={() => {
                                options.retry();
                                recommendations.retry();
                            }}
                        />
                    )}
                    {options.data && (
                        <PreferenceForm
                            key={params.toString()}
                            options={options.data}
                            initial={query}
                            onSubmit={(q) => {
                                const next = new URLSearchParams({ min: String(q.min_budget), max: String(q.max_budget) });
                                if (q.user_type) next.set("who", q.user_type);
                                if (q.priority) next.set("priority", q.priority);
                                if (q.office_locality) next.set("work", q.office_locality);
                                setParams(next);
                            }}
                        />
                    )}
                </section>
                <section aria-label="Matches" aria-live="polite" className="min-w-0">
                    {options.error ? null : query ? (
                        <Results result={recommendations} options={options.data} />
                    ) : (
                        <Empty title="Your matches will appear here">
                            Choose a budget to see ranked localities. Everything else is optional.
                        </Empty>
                    )}
                </section>
            </div>
        </PageLayout>
    );
}

function PreferenceForm({
    options,
    initial,
    onSubmit,
}: {
    options: RecommendationOptions;
    initial: RecommendationQuery | null;
    onSubmit: (q: RecommendationQuery) => void;
}) {
    const [min, setMin] = useState(initial ? String(initial.min_budget) : "");
    const [max, setMax] = useState(initial ? String(initial.max_budget) : "");
    const [who, setWho] = useState(initial?.user_type ?? "");
    // The engine applies options.default_priority when no priority is sent, so that is
    // the honest default; there is no neutral setting to offer.
    const [priority, setPriority] = useState<Priority>(initial?.priority ?? options.default_priority);
    const [work, setWork] = useState(initial?.office_locality ?? "");
    const [error, setError] = useState<string | null>(null);

    const lifestyles = options.lifestyles.filter((l) => l in LIFESTYLE_LABELS);

    const submit = (event: FormEvent) => {
        event.preventDefault();
        const lo = min.trim() === "" ? 0 : Number(min);
        const hi = Number(max);
        if (!Number.isFinite(lo) || !Number.isFinite(hi) || hi <= 0) {
            setError("Enter a maximum monthly rent.");
            return;
        }
        if (lo > hi) {
            setError("The minimum rent cannot be higher than the maximum.");
            return;
        }
        setError(null);
        onSubmit({
            min_budget: lo,
            max_budget: hi,
            user_type: who || null,
            priority,
            office_locality: work || null,
        });
    };

    return (
        <form onSubmit={submit} className="space-y-8" noValidate>
            <fieldset>
                <legend className="text-body-sm font-medium text-text-primary">Monthly rent budget</legend>
                <div className="mt-3 flex flex-wrap gap-2">
                    {BUDGET_PRESETS.map((p) => {
                        const active = String(p.min) === min && String(p.max) === max;
                        return (
                            <button
                                key={p.label}
                                type="button"
                                aria-pressed={active}
                                onClick={() => {
                                    setMin(String(p.min));
                                    setMax(String(p.max));
                                }}
                                className={`rounded-sm border px-3 py-1.5 text-body-sm transition-colors ${
                                    active
                                        ? "border-signal-300 bg-signal-500/20 text-text-primary"
                                        : "border-line-dark text-text-secondary hover:text-text-primary"
                                }`}
                            >
                                {p.label}
                            </button>
                        );
                    })}
                </div>
                <div className="mt-3 grid grid-cols-2 gap-3">
                    <NumberField label="Minimum (₹)" value={min} onChange={setMin} />
                    <NumberField label="Maximum (₹)" value={max} onChange={setMax} required />
                </div>
            </fieldset>

            <div>
                <label htmlFor="find-who" className="text-body-sm font-medium text-text-primary">
                    Who is moving
                </label>
                <select
                    id="find-who"
                    aria-describedby="find-who-hint"
                    value={who}
                    onChange={(e) => setWho(e.target.value)}
                    className="field mt-2"
                >
                    <option value="">Not specified</option>
                    {lifestyles.map((l) => (
                        <option key={l} value={l}>
                            {LIFESTYLE_LABELS[l] ?? l}
                        </option>
                    ))}
                </select>
                <p id="find-who-hint" className="mt-1.5 text-caption font-normal text-text-tertiary">
                    {who
                        ? `Lifestyle term: ${options.lifestyle_details[who] ?? "not described by the engine"}.`
                        : `Without a choice the lifestyle term is neutral (${options.neutral_fit}).`}
                </p>
            </div>

            <fieldset>
                <legend className="text-body-sm font-medium text-text-primary">What matters most</legend>
                <div className="mt-2 space-y-1">
                    {options.priorities.filter(isPriority).map((p) => (
                        <label
                            key={p}
                            className="flex cursor-pointer gap-3 rounded-sm px-2 py-2 hover:bg-ink-raised"
                        >
                            <input
                                type="radio"
                                name="priority"
                                value={p}
                                checked={priority === p}
                                onChange={() => setPriority(p)}
                                className="mt-1 accent-signal-500"
                            />
                            <span>
                                <span className="block text-body-sm text-text-primary">{PRIORITY_LABELS[p]}</span>
                                <span className="block text-caption font-normal text-text-tertiary">
                                    Priority term: {options.priority_details[p] ?? "not described by the engine"}.
                                    {p === options.default_priority && " The engine's default when nothing is chosen."}
                                </span>
                            </span>
                        </label>
                    ))}
                </div>
            </fieldset>

            <div>
                <label htmlFor="find-work" className="text-body-sm font-medium text-text-primary">
                    Work or study area
                </label>
                <select
                    id="find-work"
                    aria-describedby="find-work-hint"
                    value={work}
                    onChange={(e) => setWork(e.target.value)}
                    className="field mt-2"
                >
                    <option value="">Not one of these / not relevant</option>
                    {options.work_areas.map((w) => (
                        <option key={w.key} value={w.key}>
                            {w.label}
                        </option>
                    ))}
                </select>
                <p id="find-work-hint" className="mt-1.5 text-caption font-normal text-text-tertiary">
                    Localities in the same area group get a fixed bonus of {options.commute_bonus} points. This is a
                    grouping, not a travel-time calculation.
                </p>
            </div>

            {error && (
                <p role="alert" className="text-body-sm text-danger">
                    {error}
                </p>
            )}
            <button type="submit" className="btn-primary w-full">
                Show matches
            </button>
        </form>
    );
}

function NumberField({
    label,
    value,
    onChange,
    required,
}: {
    label: string;
    value: string;
    onChange: (v: string) => void;
    required?: boolean;
}) {
    return (
        <label className="block">
            <span className="text-caption font-normal text-text-secondary">{label}</span>
            <input
                type="number"
                inputMode="numeric"
                min={0}
                step={1000}
                required={required}
                value={value}
                onChange={(e) => onChange(e.target.value)}
                className="field mt-1 font-mono"
            />
        </label>
    );
}

function Results({
    result,
    options,
}: {
    result: ApiState<RecommendationResult | null>;
    options: RecommendationOptions | null;
}) {
    const selection = useCompareSelection();

    if (result.loading) return <Loading label="Ranking localities" />;
    if (result.error) return <ErrorMessage error={result.error} onRetry={result.retry} />;
    const data = result.data;
    if (!data || data.items.length === 0) {
        return (
            <Empty title="No locality matched this budget">
                {options
                    ? `Below ${inr(options.min_listings_budget_cap)} the engine skips localities with fewer than ${options.min_listings} listings, so a narrow or low budget can leave nothing. `
                    : ""}
                Try widening the range.
            </Empty>
        );
    }

    return (
        <div>
            <p className="text-body-sm text-text-secondary">
                Top {data.items.length} of {data.candidates ?? data.total} eligible localities
                {data.work_area_group ? `, with the ${data.work_area_group} work-area bonus` : ""}. The match score is
                out of 100; ties are broken by the uncapped score, then by name.
            </p>
            <ol className="mt-6 divide-y divide-line-dark border-y border-line-dark">
                {data.items.map((item, index) => (
                    <ResultRow
                        key={item.locality}
                        item={item}
                        rank={item.rank ?? index + 1}
                        expanded={index === 0}
                        selected={selection.has(item.locality)}
                        onToggleCompare={() => selection.toggle(item.locality)}
                    />
                ))}
            </ol>
            <details className="mt-8 text-body-sm text-text-secondary">
                <summary className="cursor-pointer text-text-primary">What the engine does not consider</summary>
                <ul className="mt-3 list-disc space-y-1 pl-5">
                    {data.not_considered.map((n) => (
                        <li key={n}>{n}</li>
                    ))}
                </ul>
                <p className="mt-3">
                    Mapped amenity data is shown on each locality page for context. It does not change this ranking.
                </p>
            </details>
            <CompareBar selection={selection} />
        </div>
    );
}

function ResultRow({
    item,
    rank,
    expanded,
    selected,
    onToggleCompare,
}: {
    item: Recommendation;
    rank: number;
    expanded: boolean;
    selected: boolean;
    onToggleCompare: () => void;
}) {
    const capped = item.uncapped_score !== null && item.uncapped_score > item.final_score;
    return (
        <li className="py-5">
            <div className="flex flex-wrap items-start gap-x-6 gap-y-3">
                <span className="w-8 pt-1 font-mono text-data text-brass-300">#{rank}</span>
                <div className="min-w-0 flex-1">
                    <Link to={localityPath(item.locality)} className="text-body-lg text-text-primary hover:underline">
                        {item.locality}
                    </Link>
                    <p className="mt-1 text-body-sm text-text-secondary">
                        Average rent {inr(item.avg_rent)} · range {inr(item.min_rent)}–{inr(item.max_rent)} ·{" "}
                        {count(item.listing_count)} {item.listing_count === 1 ? "listing" : "listings"}
                    </p>
                </div>
                <div className="text-right">
                    <p className="font-mono text-body-lg text-text-primary">{score(item.final_score)}</p>
                    <p className="text-caption font-normal text-text-tertiary">
                        match score{capped ? ` (capped from ${score(item.uncapped_score)})` : ""}
                    </p>
                    <label className="mt-2 inline-flex items-center gap-2 text-body-sm text-text-secondary">
                        <input
                            type="checkbox"
                            checked={selected}
                            onChange={onToggleCompare}
                            className="accent-signal-500"
                        />
                        Compare
                    </label>
                </div>
            </div>
            <details open={expanded} className="mt-3 min-w-0 text-body-sm sm:pl-14">
                <summary className="cursor-pointer text-signal-300">How this score was built</summary>
                <ScoreBreakdown components={item.score_components} total={item.uncapped_score ?? item.final_score} />
            </details>
        </li>
    );
}
