/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Backend base URL, no trailing slash. Defaults to http://localhost:8000. */
  readonly VITE_API_BASE_URL?: string;
  /** Request timeout in milliseconds. Defaults to 45000. */
  readonly VITE_API_TIMEOUT_MS?: string;
  /** Map tile URL template. Defaults to the OpenStreetMap standard tiles. */
  readonly VITE_MAP_TILE_URL?: string;
  readonly VITE_MAP_ATTRIBUTION?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
