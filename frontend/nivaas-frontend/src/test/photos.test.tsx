import { cleanup, render, screen } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";

import { PHOTOS } from "@/components/PhotoBackdrop";
import ComparePage from "@/pages/ComparePage";
import FindPage from "@/pages/FindPage";
import LandingPage from "@/pages/LandingPage";
import NotFoundPage from "@/pages/NotFoundPage";
import { mockFetch } from "@/test/fixtures";

afterEach(cleanup);

function renderAt(path: string, element: ReactElement) {
    mockFetch({});
    return render(
        <MemoryRouter initialEntries={[path]}>
            <Routes>
                <Route path={path.split("?")[0]} element={element} />
            </Routes>
        </MemoryRouter>,
    );
}

function backdropSrc(): string | null {
    const backdrop = screen.getByTestId("photo-backdrop");
    expect(backdrop.getAttribute("aria-hidden")).toBe("true");
    const img = backdrop.querySelector("img");
    // Decorative: no photograph shows a particular locality.
    expect(img?.getAttribute("alt")).toBe("");
    return img?.getAttribute("src") ?? null;
}

describe("photographs", () => {
    it("/compare has its photograph behind the page header", () => {
        renderAt("/compare", <ComparePage />);
        expect(backdropSrc()).toBe(PHOTOS.metro);
    });

    it("the journey opens on a full-screen photograph, decorative only", () => {
        const { container } = renderAt("/find", <FindPage />);
        const img = container.querySelector("section[aria-label='Introduction'] img");
        expect(img?.getAttribute("src")).toBe(PHOTOS.metro);
        expect(img?.getAttribute("alt")).toBe("");
    });

    it("the landing restores the original title card, then the five-question promise", async () => {
        renderAt("/", <LandingPage />);
        expect(screen.getByText("Find where you belong")).toBeTruthy();
        expect(await screen.findByRole("link", { name: "Begin Journey" }, { timeout: 4000 })).toBeTruthy();
        expect(screen.getByText("Five questions.")).toBeTruthy();
    });

    it("the not-found page keeps the photographic header", () => {
        renderAt("/nowhere", <NotFoundPage />);
        expect(backdropSrc()).toBe(PHOTOS.avenue);
    });

    it("the landing hero shows a photograph under the video, also as its poster", () => {
        const { container } = renderAt("/", <LandingPage />);
        const photo = screen.getByTestId("hero-photo");
        expect(photo.getAttribute("src")).toBe(PHOTOS.avenue);
        expect(photo.getAttribute("alt")).toBe("");
        const video = container.querySelector("video");
        expect(video?.getAttribute("poster")).toBe(PHOTOS.avenue);
        expect(video?.querySelector("source")?.getAttribute("src")).toBe("/videos/hero-bg.mp4");
    });

    it("all four photographs are distinct assets", () => {
        expect(new Set(Object.values(PHOTOS)).size).toBe(4);
    });
});
