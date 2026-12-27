import { createBrowserRouter, Navigate } from "react-router-dom";

import LandingPage from "@/pages/LandingPage";
import NotFoundPage from "@/pages/NotFoundPage";

/** The landing loads at once; the other pages (and Leaflet with them) load on first visit. */
const page = (load: () => Promise<{ default: React.ComponentType }>) => async () => ({ Component: (await load()).default });

export const router = createBrowserRouter([
    { path: "/", element: <LandingPage /> },
    { path: "/find", lazy: page(() => import("@/pages/FindPage")) },
    { path: "/explore", lazy: page(() => import("@/pages/ExplorePage")) },
    { path: "/compare", lazy: page(() => import("@/pages/ComparePage")) },
    { path: "/locality/:slug", lazy: page(() => import("@/pages/LocalityPage")) },
    // Earlier addresses, kept so existing links still work.
    { path: "/questionnaire", element: <Navigate to="/find" replace /> },
    { path: "/recommendations", element: <Navigate to="/find" replace /> },
    { path: "*", element: <NotFoundPage /> },
]);
