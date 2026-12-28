import "leaflet/dist/leaflet.css";

import { useState, type ReactNode } from "react";
import L from "leaflet";
import { Circle, MapContainer, Marker, Popup, ScaleControl, TileLayer, Tooltip } from "react-leaflet";

import { distance } from "@/lib/format";
import { TILE_ATTRIBUTION, TILE_URL } from "@/lib/mapTiles";

export const REFERENCE_LABEL = "Locality reference point";

/** A target, not a house or drop pin: it marks where NIVAAS measures from, not a property. */
const referenceIcon = L.divIcon({
    className: "",
    html:
        '<span style="display:block;width:26px;height:26px;border-radius:9999px;border:3px solid #1F7A5C;background:rgba(255,255,255,.85);box-shadow:0 0 0 2px #fff,0 2px 8px rgba(0,0,0,.45)">' +
        '<span style="display:block;width:8px;height:8px;margin:6px;border-radius:9999px;background:#1F7A5C"></span></span>',
    iconSize: [26, 26],
    iconAnchor: [13, 13],
    popupAnchor: [0, -14],
    tooltipAnchor: [0, 14],
});

/** Zoom at which a circle of this radius fits the map, on a phone too. */
const zoomFor = (radius: number) => (radius > 1000 ? 13 : radius > 500 ? 14 : 15);

/**
 * An OpenStreetMap basemap centred on the locality's verified reference point, with a
 * straight-line ring for scale. `children` are extra map layers (mapped amenities).
 * Rental listings are never drawn: they have no verified coordinates.
 */
export function AreaMap({
    lat,
    lon,
    name,
    radius = 1000,
    children,
}: {
    lat: number;
    lon: number;
    name: string;
    radius?: number;
    children?: ReactNode;
}) {
    const [tilesFailed, setTilesFailed] = useState(false);
    const center: [number, number] = [lat, lon];
    const zoom = zoomFor(radius);

    return (
        <div>
            {/* isolate: Leaflet's own z-indexes must not rise above the page header or NivBot */}
            <div
                role="region"
                aria-label={`Map of ${name}`}
                data-testid="locality-map"
                className="relative isolate h-80 overflow-hidden rounded-2xl border border-line-dark sm:h-[28rem]"
            >
                <MapContainer key={`${lat},${lon},${radius}`} center={center} zoom={zoom} scrollWheelZoom={false} className="h-full w-full">
                    <TileLayer
                        attribution={TILE_ATTRIBUTION}
                        url={TILE_URL}
                        maxZoom={19}
                        eventHandlers={{ tileerror: () => setTilesFailed(true), tileload: () => setTilesFailed(false) }}
                    />
                    <ScaleControl position="bottomleft" imperial={false} />
                    <Circle
                        center={center}
                        radius={radius}
                        interactive={false}
                        pathOptions={{ color: "#1F7A5C", weight: 2, dashArray: "6 6", fillOpacity: 0.06 }}
                    />
                    {children}
                    <Marker position={center} icon={referenceIcon} title={`${REFERENCE_LABEL}: ${name}`} zIndexOffset={1000}>
                        <Tooltip permanent direction="bottom">
                            {REFERENCE_LABEL}
                        </Tooltip>
                        <Popup>
                            <strong>{name}</strong>
                            <br />
                            {REFERENCE_LABEL}: the point NIVAAS measures from. It is not a property or a boundary.
                        </Popup>
                    </Marker>
                </MapContainer>
                <p className="pointer-events-none absolute right-3 top-3 z-[1000] max-w-[70%] truncate rounded-full bg-ink/85 px-4 py-1.5 text-body-sm text-text-primary">
                    {name}
                </p>
            </div>
            {tilesFailed && (
                <p role="status" className="mt-2 text-body-sm text-brass-300">
                    Some of the map background could not be loaded from OpenStreetMap.
                </p>
            )}
            <p className="mt-2 text-caption font-normal text-text-tertiary">
                The dashed ring is {distance(radius)} from the reference point in a straight line, for scale. It is not the
                locality's boundary.{" "}
                <a
                    className="underline hover:text-text-primary"
                    href={`https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=${zoom}/${lat}/${lon}`}
                    target="_blank"
                    rel="noopener"
                >
                    Open in OpenStreetMap
                </a>{" "}
                ·{" "}
                <a className="underline hover:text-text-primary" href="https://www.openstreetmap.org/fixthemap" target="_blank" rel="noopener">
                    Report a map issue
                </a>
            </p>
        </div>
    );
}
