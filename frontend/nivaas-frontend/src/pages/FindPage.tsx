import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { SiteHeader } from "@/components/SiteHeader";
import { ErrorMessage } from "@/components/Status";
import { Journey, Pause } from "@/components/journey/Journey";
import { NivBot } from "@/components/nivbot/NivBot";
import { MatchResults, type ResultsQuery } from "@/components/results/MatchResults";
import {
    getRecommendations,
    MULTI_PRIORITIES,
    type MultiPriority,
    type NivBotState,
    type Priority,
    type RecommendationQuery,
} from "@/lib/api";
import { toParams, type Answers } from "@/lib/journey";
import { RENT_HISTORICAL, RENT_SOURCE } from "@/lib/rentData";
import { useApi } from "@/lib/useApi";

const LEGACY_PRIORITIES: Priority[] = ["affordable", "choices", "active", "quiet"];
const MIN_PAUSE_MS = 1600;

function isMulti(p: string): p is MultiPriority {
    return (MULTI_PRIORITIES as readonly string[]).includes(p);
}

/** The search in the URL (shareable; never the user's name). Older links (?priority=&work=) still work. */
function readQuery(params: URLSearchParams): (RecommendationQuery & { view: ResultsQuery }) | null {
    const min = Number(params.get("min") ?? 0);
    const max = Number(params.get("max"));
    if (!params.has("max") || !Number.isFinite(min) || !Number.isFinite(max) || max <= 0 || min > max) return null;
    const who = params.get("who") || null;
    let priorities = (params.get("p") ?? "").split(",").filter(isMulti).slice(0, 2);
    const legacy = params.get("priority");
    if (!priorities.length && legacy && isMulti(legacy)) priorities = [legacy];
    const text = params.get("to") || params.get("work") || null;
    const dest = params.get("dest") || null;
    const query: RecommendationQuery = {
        min_budget: min,
        max_budget: max,
        user_type: who,
        office_locality: null,
        priority: legacy && (LEGACY_PRIORITIES as string[]).includes(legacy) && !isMulti(legacy) ? (legacy as Priority) : null,
        limit: 10,
        priorities,
        destination_id: dest,
        destination_text: text,
    };
    return { ...query, view: { min, max, who, priorities, destinationText: text } };
}

function seedState(q: RecommendationQuery, ranked: string[]): NivBotState {
    return {
        localities: ranked.slice(0, 3),
        intent: "recommendation",
        attributes: [],
        budget_min: q.min_budget,
        budget_max: q.max_budget,
        budget_qualitative: false,
        lifestyle: q.user_type,
        // NivBot re-runs this exact request (two priorities, the destination) and explains its order.
        priority: q.priority ?? null,
        work_area: null,
        priorities: q.priorities ?? [],
        destination_id: q.destination_id ?? null,
        destination_text: q.destination_text ?? null,
        discussed: [],
        turns: 0,
        ranked: ranked.slice(0, 5),
    };
}

export default function FindPage() {
    const [params, setParams] = useSearchParams();
    const query = readQuery(params);
    const [name, setName] = useState("");
    const [editing, setEditing] = useState(false);
    const [pausedUntil, setPausedUntil] = useState(0);
    const [, tick] = useState(0);
    const { view, ...request } = query ?? { view: null };
    const key = query ? JSON.stringify(request) : "none";
    const recs = useApi((signal) => (query ? getRecommendations(request as RecommendationQuery, signal) : Promise.resolve(null)), key);

    // Keep the "We've seen enough" pause on screen for a moment, but never longer than needed.
    useEffect(() => {
        if (!pausedUntil) return;
        const t = setTimeout(() => tick((n) => n + 1), Math.max(0, pausedUntil - Date.now()));
        return () => clearTimeout(t);
    }, [pausedUntil]);

    const complete = (a: Answers) => {
        const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
        setName(a.name);
        setEditing(false);
        setPausedUntil(Date.now() + (reduce ? 300 : MIN_PAUSE_MS));
        setParams(toParams(a));
        window.scrollTo?.({ top: 0 });
    };

    const restart = () => {
        setEditing(true);
        setParams(new URLSearchParams());
        window.scrollTo?.({ top: 0 });
    };

    const showJourney = !query || editing;
    const pausing = query && !showJourney && (recs.loading || Date.now() < pausedUntil);
    const ranked = recs.data?.items.map((i) => i.locality) ?? [];

    return (
        <div className="relative min-h-screen bg-ink text-text-primary">
            <div className="fixed inset-x-0 top-0 z-40">
                <SiteHeader />
            </div>
            {showJourney && <Journey onComplete={complete} />}
            {pausing && <Pause name={name} />}
            {!showJourney && !pausing && recs.error && (
                <div className="mx-auto max-w-3xl px-5 pt-28">
                    <ErrorMessage error={recs.error} onRetry={recs.retry} />
                </div>
            )}
            {!showJourney && !pausing && recs.data && view && (
                <>
                    <MatchResults result={recs.data} query={view} name={name} onRestart={restart} />
                    <NivBot
                        compare={ranked.slice(0, 3)}
                        contextKey={`${key}|${ranked.join(",")}`}
                        seedState={ranked.length ? seedState(request as RecommendationQuery, ranked) : null}
                    />
                </>
            )}
            {!showJourney && !pausing && (
                <footer className="border-t border-line-dark px-5 pb-20 pt-6 text-center text-caption font-normal text-text-tertiary">
                    {RENT_HISTORICAL} {RENT_SOURCE} Nearby facilities use OpenStreetMap data
                    © OpenStreetMap contributors (ODbL). Images are AI-generated illustrations.
                </footer>
            )}
        </div>
    );
}

