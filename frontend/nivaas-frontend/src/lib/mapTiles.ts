/**
 * The basemap. OpenStreetMap's standard tiles are used under
 * https://operations.osmfoundation.org/policies/tiles/: the exact HTTPS URL, visible
 * attribution, the browser's normal Referer and caching, and only the tiles in view (no
 * prefetching). Both values can be changed by environment variable to switch provider.
 */
export const TILE_URL = import.meta.env.VITE_MAP_TILE_URL || "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
export const TILE_ATTRIBUTION =
    import.meta.env.VITE_MAP_ATTRIBUTION ||
    '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
