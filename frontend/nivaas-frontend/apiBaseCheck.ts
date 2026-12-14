/**
 * Build-time check of VITE_API_BASE_URL.
 *
 * The value is compiled into the bundle. When it is unset, src/lib/api.ts falls
 * back to http://localhost:8000, which is right for `npm run dev` and wrong for
 * any deployed site: every request then goes to the visitor's own machine (the
 * failure of the first v2 deploy). vite.config.ts fails a production build on
 * Vercel or CI with this message, so a misconfigured build never replaces the
 * live deployment; a local production build only warns.
 */

const LOOPBACK_HOSTS = new Set(["localhost", "127.0.0.1", "0.0.0.0", "[::1]"]);

export function apiBaseProblem(value: string | undefined): string | null {
    const raw = (value ?? "").trim();
    if (!raw) {
        return (
            "VITE_API_BASE_URL is not set, so this build would call http://localhost:8000. " +
            "Set it to the backend URL (for example https://nivaas-backend.onrender.com, no trailing slash)."
        );
    }
    let url: URL;
    try {
        url = new URL(raw);
    } catch {
        return `VITE_API_BASE_URL is not a valid URL: "${raw}".`;
    }
    if (url.protocol !== "https:" && url.protocol !== "http:") {
        return `VITE_API_BASE_URL must be an http(s) URL, not "${raw}".`;
    }
    if (LOOPBACK_HOSTS.has(url.hostname) || url.hostname.endsWith(".localhost")) {
        return `VITE_API_BASE_URL points at this machine (${raw}); a deployed site needs the public backend URL.`;
    }
    return null;
}
