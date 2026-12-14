import { createBrowserRouter, Navigate } from "react-router-dom";

import ComparePage from "@/pages/ComparePage";
import ExplorePage from "@/pages/ExplorePage";
import FindPage from "@/pages/FindPage";
import LandingPage from "@/pages/LandingPage";
import LocalityPage from "@/pages/LocalityPage";
import NotFoundPage from "@/pages/NotFoundPage";

export const router = createBrowserRouter([
    { path: "/", element: <LandingPage /> },
    { path: "/find", element: <FindPage /> },
    { path: "/explore", element: <ExplorePage /> },
    { path: "/compare", element: <ComparePage /> },
    { path: "/locality/:slug", element: <LocalityPage /> },
    // Earlier addresses, kept so existing links still work.
    { path: "/questionnaire", element: <Navigate to="/find" replace /> },
    { path: "/recommendations", element: <Navigate to="/find" replace /> },
    { path: "*", element: <NotFoundPage /> },
]);
