import "leaflet/dist/leaflet.css";

import L from "leaflet";
import markerIcon2x from "leaflet/dist/images/marker-icon-2x.png";
import markerIcon from "leaflet/dist/images/marker-icon.png";
import markerShadow from "leaflet/dist/images/marker-shadow.png";
import { Circle, MapContainer, Marker, Popup, TileLayer } from "react-leaflet";

// Vite does not resolve Leaflet's default marker image paths; point them at the bundled files.
const icon = L.icon({
    iconUrl: markerIcon,
    iconRetinaUrl: markerIcon2x,
    shadowUrl: markerShadow,
    iconSize: [25, 41],
    iconAnchor: [12, 41],
    popupAnchor: [1, -34],
    shadowSize: [41, 41],
});

const TILE_URL = import.meta.env.VITE_MAP_TILE_URL || "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const ATTRIBUTION =
    import.meta.env.VITE_MAP_ATTRIBUTION ||
    '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

/**
 * The locality's reference point with the 1 km and 2 km radii the
 * accessibility counts use. The point is an OpenStreetMap match for the
 * locality name, not a boundary.
 */
export function AreaMap({ lat, lon, name }: { lat: number; lon: number; name: string }) {
    const center: [number, number] = [lat, lon];
    return (
        <div className="h-80 overflow-hidden rounded border border-line-dark">
            <MapContainer center={center} zoom={13} scrollWheelZoom={false} className="h-full w-full">
                <TileLayer attribution={ATTRIBUTION} url={TILE_URL} />
                <Circle center={center} radius={2000} pathOptions={{ color: "#6FC5A0", weight: 1, fillOpacity: 0.04 }} />
                <Circle center={center} radius={1000} pathOptions={{ color: "#6FC5A0", weight: 1, fillOpacity: 0.08 }} />
                <Marker position={center} icon={icon}>
                    <Popup>{name}: reference point used for distances</Popup>
                </Marker>
            </MapContainer>
        </div>
    );
}
