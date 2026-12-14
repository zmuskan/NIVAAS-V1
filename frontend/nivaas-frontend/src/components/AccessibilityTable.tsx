import { isMeasured, type AccessFeature } from "@/lib/api";
import { accessValue, capitalise } from "@/lib/format";

const TOPIC_LABELS: Record<string, string> = {
    metro: "Metro",
    bus: "Bus",
    healthcare: "Healthcare",
    education: "Education",
    restaurants: "Restaurants and cafes",
    parks: "Parks",
    grocery: "Groceries",
    gyms: "Gyms",
};

/** Accessibility values grouped by topic; a missing value shows its reason, never a zero. */
export function AccessibilityTable({ features }: { features: AccessFeature[] }) {
    const topics = [...new Set(features.map((f) => f.topic))];
    const missing = features.filter((f) => !isMeasured(f.status));
    const sharedReason = missing.length === features.length ? missing[0]?.reason : null;

    if (sharedReason) {
        return (
            <p className="text-body-sm text-text-secondary">
                No amenity data for this locality: {sharedReason}. Rent, listings and scores above are unaffected.
            </p>
        );
    }

    return (
        <dl className="grid gap-x-10 gap-y-6 sm:grid-cols-2">
            {topics.map((topic) => (
                <div key={topic}>
                    <dt className="text-caption font-normal uppercase tracking-wider text-text-tertiary">
                        {TOPIC_LABELS[topic] ?? capitalise(topic)}
                    </dt>
                    <dd className="mt-2 divide-y divide-line-dark">
                        {features
                            .filter((f) => f.topic === topic)
                            .map((f) => (
                                <div key={f.feature} className="flex items-baseline justify-between gap-4 py-1.5">
                                    <span className="text-body-sm text-text-secondary">{capitalise(f.label)}</span>
                                    {isMeasured(f.status) ? (
                                        <span className="font-mono text-body-sm text-text-primary">{accessValue(f)}</span>
                                    ) : (
                                        <span className="text-right text-caption font-normal text-brass-300">
                                            Not available: {f.reason}
                                        </span>
                                    )}
                                </div>
                            ))}
                    </dd>
                </div>
            ))}
        </dl>
    );
}
