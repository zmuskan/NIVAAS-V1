import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ComparePage from "@/pages/ComparePage";
import ExplorePage from "@/pages/ExplorePage";
import FindPage from "@/pages/FindPage";
import LocalityPage from "@/pages/LocalityPage";
import { chat, detail, list, mockFetch, options, recommendation, summary } from "@/test/fixtures";

function Where() {
    const location = useLocation();
    return <output data-testid="where">{location.pathname + location.search}</output>;
}

function renderAt(path: string) {
    return render(
        <MemoryRouter initialEntries={[path]}>
            <Routes>
                <Route path="/find" element={<FindPage />} />
                <Route path="/explore" element={<ExplorePage />} />
                <Route path="/compare" element={<ComparePage />} />
                <Route path="/locality/:slug" element={<LocalityPage />} />
            </Routes>
            <Where />
        </MemoryRouter>,
    );
}

beforeEach(() => sessionStorage.clear());
afterEach(cleanup);

describe("Explore", () => {
    const rows = [
        summary({ locality: "Alpha", final_score: 70, final_rank: 1, nearest_metro_station_m: 2000 }),
        summary({
            locality: "Beta",
            final_score: 50,
            final_rank: 2,
            has_location: false,
            nearest_metro_station_m: null,
            hospitals_2km: null,
        }),
        summary({
            locality: "Gamma",
            final_score: 40,
            final_rank: 3,
            nearest_metro_station_m: 500,
            listing_count: 2,
            reliable_sample: false,
        }),
    ];

    const names = () =>
        within(screen.getByRole("table"))
            .getAllByRole("rowheader")
            .map((c) => c.textContent);

    it("shows missing amenity values as a dash, never zero, and sorts them last", async () => {
        mockFetch({ "/localities": () => list(rows) });
        renderAt("/explore");
        expect(await screen.findByText("Alpha")).toBeTruthy();
        expect(names()).toEqual(["Alpha", "Beta", "Gamma"]);

        fireEvent.change(screen.getByRole("combobox", { name: "Sort by" }), { target: { value: "metro" } });
        expect(names()).toEqual(["Gamma", "Alpha", "Beta"]);

        const beta = screen.getByText("Beta").closest("tr")!;
        expect(within(beta).getAllByText("–").length).toBeGreaterThanOrEqual(2);
        expect(within(beta).queryByText("0")).toBeNull();
    });

    it("shows the first 25 rows, loads more on request and resets when filters change", async () => {
        const many = Array.from({ length: 60 }, (_, i) =>
            summary({ locality: `Place ${String(i).padStart(2, "0")}`, final_score: 90 - i, final_rank: i + 1 }),
        );
        mockFetch({ "/localities": () => list(many) });
        renderAt("/explore");
        await screen.findByText("Place 00");
        expect(names()).toHaveLength(25);
        fireEvent.click(screen.getByRole("button", { name: "Show 25 more" }));
        expect(names()).toHaveLength(50);
        fireEvent.click(screen.getByRole("button", { name: "Show 10 more" }));
        expect(names()).toHaveLength(60);
        expect(screen.queryByRole("button", { name: /more$/ })).toBeNull();
        fireEvent.change(screen.getByRole("combobox", { name: "Sort by" }), { target: { value: "name" } });
        expect(names()).toHaveLength(25);
    });

    it("filters by name, sample size and amenity coverage", async () => {
        mockFetch({ "/localities": () => list(rows) });
        renderAt("/explore");
        await screen.findByText("Alpha");
        fireEvent.click(screen.getByLabelText("At least 5 listings"));
        expect(names()).toEqual(["Alpha", "Beta"]);
        fireEvent.click(screen.getByLabelText("Has amenity data"));
        expect(names()).toEqual(["Alpha"]);
        fireEvent.change(screen.getByPlaceholderText("Search by name"), { target: { value: "zzz" } });
        expect(screen.getByText("No locality matches these filters")).toBeTruthy();
    });

    it("takes the small-sample threshold from the backend, not a frontend constant", async () => {
        mockFetch({ "/localities": () => list(rows, 8) });
        renderAt("/explore");
        await screen.findByText("Alpha");
        expect(screen.getByLabelText("At least 8 listings")).toBeTruthy();
        expect(screen.getByText(/Fewer than 8 listings: rent and scores/)).toBeTruthy();
    });

    it("shows a contract error instead of rendering a malformed response", async () => {
        const error = vi.spyOn(console, "error").mockImplementation(() => {});
        mockFetch({ "/localities": () => ({ items: [{ locality: "Alpha", avg_rent: "cheap" }], total: 1 }) });
        renderAt("/explore");
        expect(await screen.findByText(/unexpected format/)).toBeTruthy();
        expect(screen.queryByRole("table")).toBeNull();
        error.mockRestore();
    });

    it("builds a comparison link from selected rows", async () => {
        mockFetch({ "/localities": () => list(rows) });
        renderAt("/explore");
        await screen.findByText("Alpha");
        fireEvent.click(screen.getByLabelText("Compare Alpha"));
        expect(screen.queryByRole("link", { name: /Compare 2/ })).toBeNull();
        fireEvent.click(screen.getByLabelText("Compare Gamma"));
        fireEvent.click(screen.getByRole("link", { name: "Compare 2" }));
        expect(screen.getByTestId("where").textContent).toBe("/compare?l=Alpha&l=Gamma");
    });

    it("offers a retry when the server fails", async () => {
        let calls = 0;
        mockFetch({
            "/localities": () => {
                calls += 1;
                return calls === 1 ? new Response("{}", { status: 500 }) : list(rows);
            },
        });
        renderAt("/explore");
        fireEvent.click(await screen.findByRole("button", { name: "Try again" }));
        expect(await screen.findByText("Alpha")).toBeTruthy();
    });
});

describe("Find", () => {
    it("shows one error, not two, when the server is unreachable, and retries both requests", async () => {
        let down = true;
        mockFetch({
            "/recommend/options": () => (down ? new Response("{}", { status: 500 }) : options),
            "/recommend": () => (down ? new Response("{}", { status: 500 }) : recommendation),
        });
        renderAt("/find?min=10000&max=25000");
        const retry = await screen.findByRole("button", { name: "Try again" });
        expect(screen.getAllByRole("button", { name: "Try again" })).toHaveLength(1);
        down = false;
        fireEvent.click(retry);
        expect(await screen.findByRole("button", { name: "Show matches" })).toBeTruthy();
        expect(await screen.findAllByText(/^match score/)).not.toHaveLength(0);
    });

    it("validates the budget before asking the engine", async () => {
        const fetch = mockFetch({ "/recommend/options": () => options, "/recommend": () => recommendation });
        renderAt("/find");
        fireEvent.change(await screen.findByLabelText("Minimum (₹)"), { target: { value: "30000" } });
        fireEvent.change(screen.getByLabelText("Maximum (₹)"), { target: { value: "10000" } });
        fireEvent.click(screen.getByRole("button", { name: "Show matches" }));
        expect(screen.getByRole("alert").textContent).toMatch(/cannot be higher/);
        expect(fetch.mock.calls.some(([url]) => String(url).endsWith("/recommend"))).toBe(false);
    });

    it("sends the chosen inputs and shows the engine's own breakdown", async () => {
        const fetch = mockFetch({ "/recommend/options": () => options, "/recommend": () => recommendation });
        renderAt("/find");
        fireEvent.click(await screen.findByRole("button", { name: "₹15k–25k" }));
        fireEvent.change(screen.getByLabelText("Who is moving"), { target: { value: "student" } });
        fireEvent.click(screen.getByLabelText(/Lower rent/));
        fireEvent.change(screen.getByLabelText("Work or study area"), { target: { value: "electronic_city" } });
        fireEvent.click(screen.getByRole("button", { name: "Show matches" }));

        expect(await screen.findByRole("link", { name: "Alpha" })).toBeTruthy();
        const post = fetch.mock.calls.find(([url, init]) => String(url).endsWith("/recommend") && init?.method === "POST");
        expect(JSON.parse(String(post?.[1]?.body))).toEqual({
            min_budget: 15000,
            max_budget: 25000,
            user_type: "student",
            priority: "affordable",
            office_locality: "electronic_city",
            limit: 10,
        });
        expect(screen.getByTestId("where").textContent).toContain("priority=affordable");
        expect(screen.getByText("Top 1 of 7 eligible localities", { exact: false })).toBeTruthy();
        expect(screen.getByText("(capped from 104.5)", { exact: false })).toBeTruthy();
        expect(screen.getByText("Budget fit")).toBeTruthy();
        // "young professional" duplicates "professional" in the engine and is not offered twice.
        expect(screen.getAllByRole("option", { name: "Working professional" })).toHaveLength(1);
    });

    it("defaults to the priority the engine applies when none is chosen, and offers no fake neutral option", async () => {
        const fetch = mockFetch({ "/recommend/options": () => options, "/recommend": () => recommendation });
        renderAt("/find");
        fireEvent.click(await screen.findByRole("button", { name: "Under ₹15k" }));
        expect(screen.queryByText("No preference")).toBeNull();
        expect((screen.getByLabelText(/More homes to choose from/) as HTMLInputElement).checked).toBe(true);
        fireEvent.click(screen.getByRole("button", { name: "Show matches" }));
        await screen.findByRole("link", { name: "Alpha" });
        const post = fetch.mock.calls.find(([url, init]) => String(url).endsWith("/recommend") && init?.method === "POST");
        expect(JSON.parse(String(post?.[1]?.body)).priority).toBe("choices");
    });

    it("describes each choice with the engine's own term, not a frontend copy", async () => {
        mockFetch({
            "/recommend/options": () => ({
                ...options,
                priority_details: { ...options.priority_details, affordable: "engine rent term" },
                lifestyle_details: { ...options.lifestyle_details, family: "engine family term" },
                commute_bonus: 12,
            }),
        });
        renderAt("/find");
        expect(await screen.findByText(/Priority term: engine rent term\./)).toBeTruthy();
        expect(screen.getByText(/neutral \(50\)/)).toBeTruthy();
        expect(screen.getByText(/fixed bonus of 12 points/)).toBeTruthy();
        fireEvent.change(screen.getByLabelText("Who is moving"), { target: { value: "family" } });
        expect(screen.getByText("Lifestyle term: engine family term.")).toBeTruthy();
    });

    it("uses the engine's default priority when the backend changes it", async () => {
        const fetch = mockFetch({
            "/recommend/options": () => ({ ...options, default_priority: "affordable" }),
            "/recommend": () => recommendation,
        });
        renderAt("/find");
        fireEvent.click(await screen.findByRole("button", { name: "Under ₹15k" }));
        expect((screen.getByLabelText(/Lower rent/) as HTMLInputElement).checked).toBe(true);
        fireEvent.click(screen.getByRole("button", { name: "Show matches" }));
        await screen.findByRole("link", { name: "Alpha" });
        const post = fetch.mock.calls.find(([url, init]) => String(url).endsWith("/recommend") && init?.method === "POST");
        expect(JSON.parse(String(post?.[1]?.body)).priority).toBe("affordable");
    });

    it("explains an empty result instead of showing nothing", async () => {
        mockFetch({
            "/recommend/options": () => options,
            "/recommend": () => ({ ...recommendation, items: [], total: 0, candidates: 0 }),
        });
        renderAt("/find?min=0&max=5000");
        expect(await screen.findByText("No locality matched this budget")).toBeTruthy();
        expect(screen.getByText(/Below ₹60,000 the engine skips localities with fewer than 5 listings/)).toBeTruthy();
    });

    it("starts NivBot from this search, so the first question refers to its ranking", async () => {
        Element.prototype.scrollIntoView = vi.fn();
        const two = {
            ...recommendation,
            items: [recommendation.items[0]!, { ...recommendation.items[0]!, locality: "Beta", rank: 2 }],
        };
        const fetch = mockFetch({
            "/recommend/options": () => options,
            "/recommend": () => two,
            "/nivbot/chat": () => chat({ intent: "ranking_explanation" }),
        });
        renderAt("/find?min=10000&max=25000&who=student&work=electronic_city");
        expect(await screen.findByRole("link", { name: "Beta" })).toBeTruthy();
        fireEvent.click(screen.getByRole("button", { name: "Ask NivBot" }));
        fireEvent.change(screen.getByLabelText("Your question"), { target: { value: "Why is the first one top?" } });
        fireEvent.click(screen.getByRole("button", { name: "Ask" }));
        await screen.findByText(/average asking rent/);

        const call = fetch.mock.calls.find(([url]) => String(url).endsWith("/nivbot/chat"));
        const body = JSON.parse(String(call?.[1]?.body));
        expect(body.compare_names).toEqual(["Alpha", "Beta"]);
        expect(body.state).toMatchObject({
            intent: "recommendation",
            budget_min: 10000,
            budget_max: 25000,
            lifestyle: "student",
            priority: "choices", // what the API ranks by when no priority is sent
            work_area: "electronic city",
            ranked: ["Alpha", "Beta"],
        });
    });
});

describe("Locality", () => {
    it("shows reasons for missing amenity values and the score breakdown", async () => {
        mockFetch({ "/localities/": () => detail({ name: "Alpha" }) });
        renderAt("/locality/alpha");
        expect(await screen.findByRole("heading", { name: "Alpha" })).toBeTruthy();
        expect(screen.getByText("1.2 km")).toBeTruthy();
        expect(screen.getByText(/Not available: the latest OpenStreetMap refresh/)).toBeTruthy();
        expect(screen.getByText(/family score is currently a copy/)).toBeTruthy();
        expect(screen.getByText(/weighted sum of 5 locality scores/)).toBeTruthy();
    });

    it("builds the expanded-weight note from the backend's expansion", async () => {
        mockFetch({
            "/localities/": () =>
                detail({ name: "Alpha", final_score_expansion: { rent_score: 0.5, inventory_score: 0.3, density_score: 0.2 } }),
        });
        renderAt("/locality/alpha");
        const note = await screen.findByText(/Expanded, the NIVAAS score is/);
        expect(note.textContent).toContain("0.5 rent + 0.3 inventory + 0.2 rental activity");
        expect(note.textContent).toContain("so 0.5 of the score");
    });

    it("renders a not-found page for an unknown locality", async () => {
        mockFetch({
            "/localities/": () => new Response(JSON.stringify({ detail: "Locality not found" }), { status: 404 }),
        });
        renderAt("/locality/nowhere");
        expect(await screen.findByRole("heading", { name: "Locality not found" })).toBeTruthy();
    });
});

describe("Compare", () => {
    it("omits rows no locality has and lists names that were not found", async () => {
        const noAccess = detail({ name: "Beta" }).accessibility.map((a) => ({
            ...a,
            value: null,
            status: "missing_anchor" as const,
            reason: "no verified OpenStreetMap location for this locality name",
        }));
        mockFetch({
            "/localities/Alpha": () => detail({ name: "Alpha" }),
            "/localities/Beta": () => detail({ name: "Beta", accessibility: noAccess }),
            "/localities/Nowhere": () => new Response("{}", { status: 404 }),
            "/localities": () => list([]),
        });
        renderAt("/compare?l=Alpha&l=Beta&l=Nowhere");
        expect(await screen.findByRole("link", { name: "Beta" })).toBeTruthy();
        expect(screen.getByText("Not found: Nowhere.")).toBeTruthy();
        // Alpha has a metro value, so the row stays. Beta has no accessibility data at all, for one
        // reason, which is stated once under the table rather than in every cell.
        expect(screen.getByText("Nearest mapped metro station")).toBeTruthy();
        expect(screen.getAllByText(/no verified OpenStreetMap location/)).toHaveLength(1);
        expect(screen.getByText(/^Beta has no accessibility data:/)).toBeTruthy();
        expect(screen.getByText("currently equal to listing inventory")).toBeTruthy();
        // Gyms are missing for both, so that row is left out.
        expect(screen.queryByText("Mapped gyms within 1 km")).toBeNull();
    });
});
