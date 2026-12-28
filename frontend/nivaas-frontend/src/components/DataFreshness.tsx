import { getFreshness, type FreshnessSource } from "@/lib/api";
import { RENT_HISTORICAL, RENT_SOURCE } from "@/lib/rentData";
import { useApi } from "@/lib/useApi";

/** "August 2026" from an ISO timestamp; null when there is none. */
function monthYear(iso: string | null | undefined): string | null {
    if (!iso) return null;
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return null;
    return d.toLocaleDateString("en-GB", { month: "long", year: "numeric", timeZone: "Asia/Kolkata" });
}

function find(sources: FreshnessSource[] | undefined, key: string) {
    return sources?.find((s) => s.source === key);
}

/**
 * Where each kind of figure comes from and how old it is. The rents carry the date of
 * their dataset, never the date they were imported; other dates are the source's own,
 * and a missing one is said to be missing.
 */
export function DataFreshness({
    amenitiesAsOf,
    measured,
    scoresAsOf,
}: {
    amenitiesAsOf: string | null;
    measured: boolean;
    scoresAsOf: string | null;
}) {
    const freshness = useApi((signal) => getFreshness(signal), "freshness");
    const sources = freshness.data?.sources;
    const scoreWhen = monthYear(scoresAsOf ?? find(sources, "platform_scores")?.last_refreshed_at ?? null);
    const amenityWhen = monthYear(amenitiesAsOf);

    const rows: { title: string; text: string }[] = [
        {
            title: "Rent",
            text: `${RENT_HISTORICAL} ${RENT_SOURCE}`,
        },
        {
            title: "Nearby facilities",
            text: !measured
                ? "Not yet mapped: nearby facilities have not been measured around this locality."
                : amenityWhen
                  ? `Nearby facilities are based on mapped OpenStreetMap data, measured in ${amenityWhen}.`
                  : "Nearby facilities are based on mapped OpenStreetMap data. Last updated date not recorded.",
        },
        {
            title: "Locality score",
            text: scoreWhen ? `Calculated in ${scoreWhen} from the June 2021 listings.` : "Last updated date not recorded.",
        },
    ];

    return (
        <dl className="grid gap-6 md:grid-cols-3">
            {rows.map((r) => (
                <div key={r.title}>
                    <dt className="track-wide text-[0.55rem] text-text-tertiary">{r.title}</dt>
                    <dd className="mt-2 text-body-sm text-text-secondary">{r.text}</dd>
                </div>
            ))}
        </dl>
    );
}
