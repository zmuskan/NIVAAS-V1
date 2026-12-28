import { useState } from "react";
import { CircleMarker, Popup } from "react-leaflet";

import { AreaMap } from "@/components/AreaMap";
import { ErrorMessage, Loading } from "@/components/Status";
import { getNearbyAmenities, type LocalityDetail, type NearbyAmenities } from "@/lib/api";
import { distance } from "@/lib/format";
import { useApi } from "@/lib/useApi";

/** One colour per category, so markers are never a single generic pin. */
const CATEGORY_COLOURS: Record<string, string> = {
    metro: "#7c9cff",
    bus: "#5ec2d6",
    food: "#e4a15c",
    grocery_pharmacy: "#c9a24b",
    healthcare: "#e06a6a",
    education: "#b48ee6",
    parks: "#6fc5a0",
    gyms: "#e6e07a",
};
const RADII = [500, 1000, 2000] as const;

type Point = NonNullable<LocalityDetail["location"]>;

/**
 * The locality on an OpenStreetMap basemap, plus the real mapped amenities around it when
 * they are loaded (GET /localities/{name}/amenities). The map needs only the verified
 * reference point, so it stays when amenities are missing or fail to load, and the reason is
 * given below it. Without a verified point there is no map: coordinates are never guessed.
 */
export function AmenityMap({ name, location }: { name: string; location: Point | null }) {
    if (!location) {
        return (
            <div className="rounded-2xl border border-line-dark bg-ink-raised/60 p-6 text-body-sm text-text-secondary">
                <p className="text-text-primary">A map is not available for {name}.</p>
                <p className="mt-2">
                    NIVAAS has no verified map location for this locality yet, so it is not placed on a map rather than
                    shown in a guessed position. Nearby places cannot be shown either.
                </p>
                <p className="mt-2 text-text-tertiary">This does not mean the area has no amenities.</p>
            </div>
        );
    }
    return <LocatedMap name={name} location={location} />;
}

function LocatedMap({ name, location }: { name: string; location: Point }) {
    const [radius, setRadius] = useState<number>(1000);
    const data = useApi((signal) => getNearbyAmenities(name, radius, signal), `${name}|${radius}`);
    const [hidden, setHidden] = useState<Set<string>>(new Set());
    const d = data.data?.available ? data.data : null;
    const toggle = (key: string) =>
        setHidden((h) => {
            const next = new Set(h);
            if (next.has(key)) next.delete(key);
            else next.add(key);
            return next;
        });
    const shown = d ? d.categories.filter((c) => !hidden.has(c.key)) : [];

    return (
        <div>
            {d && (
                <div className="mb-4 flex flex-wrap items-center gap-2" role="group" aria-label="Amenity categories">
                    {d.categories.map((c) => (
                        <button
                            key={c.key}
                            type="button"
                            aria-pressed={!hidden.has(c.key)}
                            onClick={() => toggle(c.key)}
                            className={`inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-caption font-normal transition-colors ${
                                hidden.has(c.key) ? "border-line-dark text-text-tertiary" : "border-white/20 text-text-primary"
                            }`}
                        >
                            <span aria-hidden className="size-2.5 rounded-full" style={{ background: CATEGORY_COLOURS[c.key] }} />
                            {c.label} ({c.count_within_radius})
                        </button>
                    ))}
                    <label className="ml-auto flex items-center gap-2 text-caption font-normal text-text-secondary">
                        Within
                        <select value={radius} onChange={(e) => setRadius(Number(e.target.value))} className="field w-auto py-1">
                            {RADII.map((r) => (
                                <option key={r} value={r}>
                                    {distance(r)}
                                </option>
                            ))}
                        </select>
                    </label>
                </div>
            )}
            <AreaMap lat={location.lat} lon={location.lon} name={name} radius={radius}>
                {shown.flatMap((c) =>
                    c.items.map((i) => (
                        <CircleMarker
                            key={`${c.key}-${i.lat}-${i.lon}-${i.name ?? ""}`}
                            center={[i.lat, i.lon]}
                            radius={5}
                            pathOptions={{ color: CATEGORY_COLOURS[c.key], fillColor: CATEGORY_COLOURS[c.key], fillOpacity: 0.85, weight: 1 }}
                        >
                            <Popup>
                                {i.name ?? `Unnamed ${i.kind}`} · {i.kind} · {distance(i.distance_m)} away (straight line)
                            </Popup>
                        </CircleMarker>
                    )),
                )}
            </AreaMap>
            {data.loading && !data.data && <Loading label="Loading nearby places" />}
            {data.error && <ErrorMessage error={data.error} onRetry={data.retry} />}
            {data.data && !d && (
                <div className="mt-4 rounded-2xl border border-line-dark bg-ink-raised/60 p-5 text-body-sm text-text-secondary">
                    <p className="text-text-primary">Nearby places are not shown on this map.</p>
                    <p className="mt-2">{data.data.unavailable_reason}</p>
                    <p className="mt-2 text-text-tertiary">This does not mean the area has no amenities.</p>
                </div>
            )}
            {d && (
                <>
                    <p className="mt-2 text-caption font-normal text-text-tertiary">
                        {d.note} Map shows up to 12 nearest per category; counts in the buttons are all mapped within{" "}
                        {distance(d.radius_m)}. {d.attribution}.
                    </p>
                    <NearbyList data={d} hidden={hidden} />
                </>
            )}
        </div>
    );
}

function NearbyList({ data, hidden }: { data: NearbyAmenities; hidden: Set<string> }) {
    return (
        <div className="mt-8 grid gap-6 sm:grid-cols-2">
            {data.categories
                .filter((c) => !hidden.has(c.key))
                .map((c) => (
                    <section key={c.key} aria-label={`Nearby ${c.label}`}>
                        <h3 className="flex items-center gap-2 font-sans text-body-sm font-medium text-text-primary">
                            <span aria-hidden className="size-2.5 rounded-full" style={{ background: CATEGORY_COLOURS[c.key] }} />
                            {c.label}
                        </h3>
                        {c.items.length === 0 ? (
                            <p className="mt-2 text-body-sm text-text-tertiary">
                                No {c.noun} mapped within {distance(data.radius_m)}.
                            </p>
                        ) : (
                            <ol className="mt-2 space-y-1 text-body-sm">
                                {c.items.slice(0, 5).map((i) => (
                                    <li key={`${i.lat}-${i.lon}-${i.name ?? ""}`} className="flex justify-between gap-3">
                                        <span className="truncate text-text-secondary">{i.name ?? `Unnamed ${i.kind}`}</span>
                                        <span className="shrink-0 font-mono text-text-tertiary">{distance(Math.round(i.distance_m / 10) * 10)}</span>
                                    </li>
                                ))}
                            </ol>
                        )}
                    </section>
                ))}
        </div>
    );
}
