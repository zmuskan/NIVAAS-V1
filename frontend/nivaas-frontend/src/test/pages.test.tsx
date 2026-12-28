import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ComparePage from "@/pages/ComparePage";
import ExplorePage from "@/pages/ExplorePage";
import FindPage from "@/pages/FindPage";
import LocalityPage from "@/pages/LocalityPage";
import { chat, detail, list, mockFetch, options, recommendation, summary } from "@/test/fixtures";
import type { Recommendation, RecommendationResult } from "@/lib/api";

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

const food = { category: "food", label: "Food options nearby", fact: "40 restaurants and cafés mapped within 1 km" };
const metro = { category: "metro", label: null, fact: "Metro station approximately 1.2 km away (straight line)" };

describe("Explore", () => {
    const rows = [
        summary({ locality: "Alpha", avg_rent: 30000, amenity_measured: true, lifestyle_labels: ["food"], highlights: [food, metro] }),
        summary({
            locality: "Beta",
            avg_rent: 15000,
            has_location: false,
            nearest_metro_station_m: null,
            hospitals_2km: null,
            amenity_measured: false,
            lifestyle_labels: [],
            highlights: [],
        }),
        summary({
            locality: "Gamma",
            avg_rent: 45000,
            listing_count: 2,
            reliable_sample: false,
            amenity_measured: true,
            lifestyle_labels: [],
            highlights: [metro],
        }),
    ];

    const names = () => screen.queryAllByRole("heading", { level: 3 }).map((h) => h.textContent);

    it("shows photographic cards with rent and measured highlights, never listing counts, scores or zeros", async () => {
        mockFetch({ "/localities": () => list(rows) });
        renderAt("/explore");
        expect(await screen.findByText("Alpha")).toBeTruthy();
        expect(names()).toEqual(["Alpha", "Beta", "Gamma"]);
        const beta = screen.getByText("Beta").closest("article")!;
        expect(within(beta).getByText("Amenity information not yet mapped for this locality.")).toBeTruthy();
        expect(within(beta).queryByText(/\b0\b/)).toBeNull();
        const alpha = screen.getByText("Alpha").closest("article")!;
        expect(within(alpha).getByText("Food options nearby:", { exact: false })).toBeTruthy();
        expect(alpha.querySelector("img")?.getAttribute("alt")).toBe("");
        expect(alpha.querySelector("img")?.getAttribute("title")).toMatch(/^AI-generated illustration/);
        expect(within(alpha).getByText("AI-generated illustration")).toBeTruthy();
        expect(within(alpha).getByText(/June 2021/)).toBeTruthy();
        // No listing counts or NIVAAS scores on the default view.
        expect(within(alpha).queryByText(/\b10\b/)).toBeNull(); // listing_count is 10 in the fixture
        expect(screen.queryByText(/NIVAAS score/)).toBeNull();
        fireEvent.change(screen.getByRole("combobox", { name: "Sort by" }), { target: { value: "rent_asc" } });
        expect(names()).toEqual(["Beta", "Alpha", "Gamma"]);
    });

    it("shows the first 24 cards, loads more on request and resets when filters change", async () => {
        const many = Array.from({ length: 60 }, (_, i) => summary({ locality: `Place ${String(i).padStart(2, "0")}` }));
        mockFetch({ "/localities": () => list(many) });
        renderAt("/explore");
        await screen.findByText("Place 00");
        expect(names()).toHaveLength(24);
        fireEvent.click(screen.getByRole("button", { name: "Show 24 more" }));
        expect(names()).toHaveLength(48);
        fireEvent.click(screen.getByRole("button", { name: "Show 12 more" }));
        expect(names()).toHaveLength(60);
        expect(screen.queryByRole("button", { name: /more$/ })).toBeNull();
        fireEvent.change(screen.getByRole("combobox", { name: "Sort by" }), { target: { value: "rent_desc" } });
        expect(names()).toHaveLength(24);
    });

    it("filters by name, rent and measured amenity labels, saying unmeasured places are hidden, not empty", async () => {
        mockFetch({ "/localities": () => list(rows) });
        renderAt("/explore");
        await screen.findByText("Alpha");
        fireEvent.click(screen.getByRole("radio", { name: "Up to ₹40k" }));
        expect(names()).toEqual(["Alpha", "Beta"]);
        fireEvent.click(screen.getByRole("radio", { name: "Any rent" }));
        fireEvent.click(screen.getByRole("button", { name: "Food options" }));
        expect(names()).toEqual(["Alpha"]);
        expect(screen.getByText(/hidden because they have not been measured, not because they lack facilities/)).toBeTruthy();
        fireEvent.change(screen.getByPlaceholderText("Search by name"), { target: { value: "zzz" } });
        expect(screen.getByText("No neighbourhood matches these filters")).toBeTruthy();
    });

    it("offers no amenity filters, and says why, when no locality has been measured", async () => {
        const none = rows.map((r) => ({ ...r, amenity_measured: false, lifestyle_labels: [], highlights: [] }));
        mockFetch({ "/localities": () => list(none) });
        renderAt("/explore");
        await screen.findByText("Alpha");
        expect(screen.queryByRole("group", { name: "Nearby" })).toBeNull();
        expect(screen.getByText(/have not been mapped for any of them yet, so amenity filters are not available/)).toBeTruthy();
        fireEvent.click(screen.getByRole("radio", { name: "Up to ₹40k" }));
        expect(names()).toEqual(["Alpha", "Beta"]);
    });

    it("takes the small-sample threshold from the backend, not a frontend constant", async () => {
        mockFetch({ "/localities": () => list(rows, 8) });
        renderAt("/explore");
        await screen.findByText("Gamma");
        expect(screen.getByText("Small sample (under 8 listings): indicative only")).toBeTruthy();
    });

    it("shows a contract error instead of rendering a malformed response", async () => {
        const error = vi.spyOn(console, "error").mockImplementation(() => {});
        mockFetch({ "/localities": () => ({ items: [{ locality: "Alpha", avg_rent: "cheap" }], total: 1 }) });
        renderAt("/explore");
        expect(await screen.findByText(/unexpected format/)).toBeTruthy();
        expect(screen.queryByRole("article")).toBeNull();
        error.mockRestore();
    });

    it("builds a comparison link from selected cards", async () => {
        mockFetch({ "/localities": () => list(rows) });
        renderAt("/explore");
        await screen.findByText("Alpha");
        fireEvent.click(screen.getByRole("button", { name: "Compare Alpha" }));
        expect(screen.queryByRole("link", { name: /Compare 2/ })).toBeNull();
        fireEvent.click(screen.getByRole("button", { name: "Compare Gamma" }));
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

const v3item: Recommendation = {
    ...recommendation.items[0]!,
    match_label: "Strong match",
    explanation: "Alpha fits your budget, and it has more mapped food options nearby than most localities.",
    lifestyle_highlights: [food],
    amenity_measured: true,
    distance_km: null,
};
const v3: RecommendationResult = {
    ...recommendation,
    items: [v3item, { ...v3item, locality: "Beta", rank: 2, match_label: "Good match", amenity_measured: false, lifestyle_highlights: [] }],
    destination: {
        id: null,
        text: "Somewhere Unknown",
        name: null,
        place_type: null,
        state: "unresolved",
        source: null,
        lat: null,
        lon: null,
        work_area_group: null,
        note: "NIVAAS could not locate “Somewhere Unknown”, so where you work or study is not used in this ranking.",
    },
    priorities: ["food", "parks"],
};

function posted(fetch: ReturnType<typeof mockFetch>) {
    const post = fetch.mock.calls.find(([url, init]) => String(url).endsWith("/recommend") && init?.method === "POST");
    return JSON.parse(String(post?.[1]?.body));
}

describe("Find", () => {
    it("walks the original journey: budget, a typed place, up to two priorities, who is moving, then matches", async () => {
        Element.prototype.scrollIntoView = vi.fn();
        const fetch = mockFetch({
            "/places/search": () => ({ query: "x", results: [], geocoder_available: true }),
            "/recommend/options": () => options,
            "/recommend": () => v3,
        });
        renderAt("/find");
        fireEvent.change(screen.getByPlaceholderText("Your name (optional)"), { target: { value: "Asha" } });
        fireEvent.click(screen.getByRole("button", { name: "Continue" }));
        fireEvent.click(await screen.findByRole("button", { name: "₹15k – 25k" }));

        const where = await screen.findByPlaceholderText("Where will you work or study?");
        fireEvent.change(where, { target: { value: "Somewhere Unknown" } });
        // The OpenStreetMap lookup is offered, with its disclosure, but never made unasked.
        expect(screen.getByText(/sends what you typed to OpenStreetMap's Nominatim service/)).toBeTruthy();
        fireEvent.click(screen.getByRole("button", { name: "Continue with what I typed" }));

        const group = await screen.findByRole("group", { name: "Priorities, choose up to two" });
        fireEvent.click(within(group).getByRole("button", { name: "Food options nearby" }));
        fireEvent.click(within(group).getByRole("button", { name: "Parks and green spaces nearby" }));
        const third = within(group).getByRole("button", { name: "Affordable rent" }) as HTMLButtonElement;
        expect(third.disabled).toBe(true);
        expect(screen.getByText(/2\/2 chosen/)).toBeTruthy();
        fireEvent.click(within(document.getElementById("ch-priorities")!).getByRole("button", { name: "Continue" }));
        fireEvent.click(await screen.findByRole("button", { name: "Student" }));

        expect(await screen.findByText("We've seen enough.", { exact: false })).toBeTruthy();
        expect(await screen.findByRole("heading", { name: "Alpha" }, { timeout: 3000 })).toBeTruthy();
        expect(fetch.mock.calls.some(([url]) => String(url).includes("/places/geocode"))).toBe(false);
        expect(posted(fetch)).toMatchObject({
            min_budget: 15000,
            max_budget: 25000,
            user_type: "student",
            priorities: ["food", "parks"],
            destination_text: "Somewhere Unknown",
            destination_id: null,
        });
        const where2 = screen.getByTestId("where").textContent ?? "";
        expect(where2).toContain("p=food%2Cparks");
        expect(where2).not.toContain("Asha"); // the name never enters the URL
        expect(screen.getByText("Asha, here's your Bengaluru")).toBeTruthy();
        expect(screen.getByText(/could not locate “Somewhere Unknown”/)).toBeTruthy();
        expect(screen.getByText("Strong match · your top match")).toBeTruthy();
        expect(screen.getAllByText(/more mapped food options nearby than most localities/).length).toBeGreaterThan(0);
    }, 10000);

    it("keeps raw scores and listing counts out of the default results, behind “How we ranked this”", async () => {
        mockFetch({ "/recommend/options": () => options, "/recommend": () => v3 });
        renderAt("/find?min=15000&max=25000&who=student&p=food,parks");
        await screen.findByRole("heading", { name: "Alpha" });
        const how = screen.getByText("How we ranked this").closest("details")!;
        expect(how.open).toBe(false);
        expect(within(how).getAllByText("Budget fit").length).toBeGreaterThan(0);
        const outside = (re: RegExp) => screen.queryAllByText(re).filter((el) => !how.contains(el));
        expect(outside(/12 listings/)).toHaveLength(0);
        expect(outside(/104\.5|match score/)).toHaveLength(0);
        // Beta has no mapped amenities: it says so rather than showing zero.
        const beta = screen.getByRole("heading", { name: "Beta" }).closest("article")!;
        expect(within(beta).getByText("Amenity information not yet mapped for this locality.")).toBeTruthy();
    });

    it("says when an amenity priority could not affect the results, only if none is measured", async () => {
        const none = { ...v3, items: v3.items.map((i) => ({ ...i, amenity_measured: false, lifestyle_highlights: [] })) };
        mockFetch({ "/recommend/options": () => options, "/recommend": () => none });
        renderAt("/find?min=15000&max=25000&who=student&p=affordable,food");
        await screen.findByRole("heading", { name: "Alpha" });
        expect(screen.getByText(/this priority did not set them apart/).textContent).toMatch(/^Food options nearby: not yet mapped/);
        cleanup();
        mockFetch({ "/recommend/options": () => options, "/recommend": () => v3 });
        renderAt("/find?min=15000&max=25000&who=student&p=affordable,food");
        await screen.findByRole("heading", { name: "Alpha" });
        expect(screen.queryByText(/did not set them apart/)).toBeNull();
    });

    it("shows one error, not two, when the server is unreachable, and retries", async () => {
        let down = true;
        mockFetch({
            "/recommend/options": () => (down ? new Response("{}", { status: 500 }) : options),
            "/recommend": () => (down ? new Response("{}", { status: 500 }) : v3),
        });
        renderAt("/find?min=10000&max=25000");
        const retry = await screen.findByRole("button", { name: "Try again" });
        expect(screen.getAllByRole("button", { name: "Try again" })).toHaveLength(1);
        down = false;
        fireEvent.click(retry);
        expect(await screen.findByRole("heading", { name: "Alpha" })).toBeTruthy();
    });

    it("still reads older links (?priority=&work=)", async () => {
        const fetch = mockFetch({ "/recommend/options": () => options, "/recommend": () => recommendation });
        renderAt("/find?min=15000&max=25000&priority=affordable&work=electronic_city");
        await screen.findByRole("heading", { name: "Alpha" });
        expect(posted(fetch)).toMatchObject({ priorities: ["affordable"], destination_text: "electronic_city" });
    });

    it("explains an empty result instead of showing nothing", async () => {
        mockFetch({
            "/recommend/options": () => options,
            "/recommend": () => ({ ...recommendation, items: [], total: 0, candidates: 0 }),
        });
        renderAt("/find?min=0&max=5000");
        expect(await screen.findByText("No neighbourhood matched this budget.")).toBeTruthy();
        expect(screen.getByText(/enough listings for a dependable rent/)).toBeTruthy();
    });

    it("starts NivBot from this search, so the first question refers to its ranking", async () => {
        Element.prototype.scrollIntoView = vi.fn();
        const fetch = mockFetch({
            "/recommend/options": () => options,
            "/recommend": () => v3,
            "/nivbot/chat": () => chat({ intent: "ranking_explanation" }),
        });
        renderAt("/find?min=10000&max=25000&who=student&p=affordable");
        expect(await screen.findByRole("heading", { name: "Beta" })).toBeTruthy();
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
            priorities: ["affordable"],
            destination_id: null,
            ranked: ["Alpha", "Beta"],
        });
    });
});

describe("Journey", () => {
    it("lets keyboard users pick a suggested place, distinguishing places that share a name", async () => {
        Element.prototype.scrollIntoView = vi.fn();
        const results = [
            { id: "osm:college/1", name: "Christ University", place_type: "College", area: "Koramangala", lat: 12.93, lon: 77.6, source: "OpenStreetMap" },
            { id: "osm:college/2", name: "Christ University", place_type: "College", area: "Yeshwanthpur", lat: 13.03, lon: 77.53, source: "OpenStreetMap" },
        ];
        const fetch = mockFetch({
            "/places/search": () => ({ query: "christ", results, geocoder_available: true }),
            "/recommend/options": () => options,
            "/recommend": () => v3,
        });
        renderAt("/find");
        fireEvent.click(screen.getByRole("button", { name: "Begin" }));
        fireEvent.click(await screen.findByRole("button", { name: "Under ₹15k" }));
        const input = await screen.findByRole("combobox");
        fireEvent.change(input, { target: { value: "christ" } });
        const listbox = await screen.findByRole("listbox", { name: "Suggested places" });
        expect(within(listbox).getByText(/near Koramangala/)).toBeTruthy();
        expect(within(listbox).getByText(/near Yeshwanthpur/)).toBeTruthy();
        fireEvent.keyDown(input, { key: "ArrowDown" });
        fireEvent.keyDown(input, { key: "ArrowDown" });
        fireEvent.keyDown(input, { key: "Enter" });
        fireEvent.click(within(await screen.findByRole("group", { name: "Priorities, choose up to two" })).getByRole("button", { name: "Near your work area" }));
        fireEvent.click(within(document.getElementById("ch-priorities")!).getByRole("button", { name: "Continue" }));
        fireEvent.click(await screen.findByRole("button", { name: "Family" }));
        await screen.findByRole("heading", { name: "Alpha" }, { timeout: 3000 });
        expect(posted(fetch)).toMatchObject({ destination_id: "osm:college/2", destination_text: "Christ University", priorities: ["commute"] });
    }, 10000);

    it("asks OpenStreetMap only when the user requests it, and continues when it fails", async () => {
        Element.prototype.scrollIntoView = vi.fn();
        const fetch = mockFetch({
            "/places/search": () => ({ query: "x", results: [], geocoder_available: true }),
            "/places/geocode": () => new Response("{}", { status: 503 }),
        });
        renderAt("/find");
        fireEvent.click(screen.getByRole("button", { name: "Begin" }));
        fireEvent.click(await screen.findByRole("button", { name: "Under ₹15k" }));
        fireEvent.change(await screen.findByRole("combobox"), { target: { value: "Acme Towers" } });
        await new Promise((r) => setTimeout(r, 300));
        expect(fetch.mock.calls.some(([url]) => String(url).includes("/places/geocode"))).toBe(false);
        fireEvent.click(screen.getByRole("button", { name: /Search OpenStreetMap for “Acme Towers”/ }));
        expect(await screen.findByText(/Place search is unavailable right now. You can continue without it./)).toBeTruthy();
        expect(fetch.mock.calls.filter(([url]) => String(url).includes("/places/geocode"))).toHaveLength(1);
        fireEvent.click(screen.getByRole("button", { name: "Continue with what I typed" }));
        expect(await screen.findByRole("group", { name: "Priorities, choose up to two" })).toBeTruthy();
    });
});

describe("Locality", () => {
    const unavailable = {
        locality: "Alpha",
        available: false,
        unavailable_reason: "NIVAAS has no verified map location for this locality.",
        anchor: null,
        anchor_origin: null,
        radius_m: 1000,
        categories: [],
        amenity_measured: false,
        source: "OpenStreetMap",
        attribution: "© OpenStreetMap contributors",
        note: "",
    };

    it("leads with the locality, says why the map is empty, and keeps the score behind Data and methods", async () => {
        mockFetch({
            "/localities/Alpha/amenities": () => ({ ...unavailable }),
            "/localities/alpha/amenities": () => ({ ...unavailable }),
            "/localities/": () =>
                detail({
                    name: "Alpha",
                    amenity_measured: true,
                    highlights: [food],
                    amenity_facts: [
                        { category: "food", title: "Food", fact: "40 restaurants and cafés mapped within 1 km", measured: true, label: "Food options nearby" },
                        { category: "gyms", title: "Gyms", fact: null, measured: false, label: null },
                    ],
                }),
            "/data/freshness": () => ({ sources: [] }),
        });
        renderAt("/locality/alpha");
        expect(await screen.findByRole("heading", { level: 1, name: "Alpha" })).toBeTruthy();
        expect(await screen.findByText(/NIVAAS has no verified map location/)).toBeTruthy();
        expect(screen.getByText(/This does not mean the area has no amenities/)).toBeTruthy();
        expect(screen.getByText("Not yet mapped")).toBeTruthy();
        const methods = screen.getByText("Data and methods").closest("details")!;
        expect(methods.open).toBe(false);
        expect(within(methods).getByText(/fixed weighted sum of scores derived from the listing sample/)).toBeTruthy();
        expect(within(methods).getByText(/family score is currently a copy/)).toBeTruthy();
        expect(within(methods).getByText("1.2 km")).toBeTruthy();
    });

    const point = { lat: 12.911623, lon: 77.638862, confidence: "high", source: "OpenStreetMap/Nominatim", matched_name: "HSR Layout" };
    const hsr = () => detail({ name: "Hsr Layout", location: point, amenity_measured: false });
    const markers = (map: HTMLElement) => map.querySelectorAll(".leaflet-marker-icon");

    it("maps the verified reference point even when no amenities are loaded, and draws nothing else", async () => {
        mockFetch({
            "/localities/Hsr%20Layout/amenities": () => ({ ...unavailable, locality: "Hsr Layout", anchor: point, unavailable_reason: "Mapped amenity data has not been loaded into NIVAAS yet." }),
            "/localities/": hsr,
            "/data/freshness": () => ({ sources: [] }),
        });
        renderAt("/locality/hsr-layout");
        const map = await screen.findByRole("region", { name: "Map of Hsr Layout" });
        expect(await within(map).findByText("Locality reference point")).toBeTruthy();
        expect(markers(map)).toHaveLength(1);
        expect(map.querySelectorAll(".leaflet-overlay-pane path")).toHaveLength(1); // the distance ring only: no amenity or listing markers
        expect(within(map).getByRole("button", { name: "Zoom in" })).toBeTruthy();
        expect(within(map).getByRole("link", { name: "OpenStreetMap" }).getAttribute("href")).toBe("https://www.openstreetmap.org/copyright");
        expect(screen.getByRole("link", { name: "Open in OpenStreetMap" }).getAttribute("href")).toContain("mlat=12.911623&mlon=77.638862");
        expect(await screen.findByText("Mapped amenity data has not been loaded into NIVAAS yet.")).toBeTruthy();
        expect(screen.queryByRole("group", { name: "Amenity categories" })).toBeNull();
    });

    it("adds real amenities to the same map when they are available", async () => {
        const items = [{ name: "Cafe One", kind: "cafe", lat: 12.912, lon: 77.639, distance_m: 60, osm: "node/1" }];
        mockFetch({
            "/localities/Hsr%20Layout/amenities": () => ({ ...unavailable, locality: "Hsr Layout", anchor: point, available: true, unavailable_reason: null, amenity_measured: true,
                categories: [{ key: "food", label: "Food", noun: "food places", count_within_radius: 1, items }] }),
            "/localities/": hsr,
            "/data/freshness": () => ({ sources: [] }),
        });
        renderAt("/locality/hsr-layout");
        fireEvent.click(await screen.findByRole("button", { name: "Food (1)" }));
        const map = screen.getByTestId("locality-map");
        expect(map.querySelectorAll(".leaflet-overlay-pane path")).toHaveLength(1);
        fireEvent.click(screen.getByRole("button", { name: "Food (1)" }));
        expect(map.querySelectorAll(".leaflet-overlay-pane path")).toHaveLength(2);
        expect(screen.getByText("Cafe One")).toBeTruthy();
    });

    it("draws no map, and asks for no nearby places, without a verified point", async () => {
        const fetch = mockFetch({ "/localities/": () => detail({ name: "Alpha", location: null }), "/data/freshness": () => ({ sources: [] }) });
        renderAt("/locality/alpha");
        expect(await screen.findByText("A map is not available for Alpha.")).toBeTruthy();
        expect(screen.queryByTestId("locality-map")).toBeNull();
        expect(fetch.mock.calls.some(([url]) => String(url).includes("/amenities"))).toBe(false);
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
    it("compares practical figures, says “Not yet mapped” instead of zero, and lists names not found", async () => {
        const noAccess = detail({ name: "Beta" }).accessibility.map((a) => ({
            ...a,
            value: null,
            status: "missing_anchor" as const,
            reason: "no verified OpenStreetMap location for this locality name",
        }));
        mockFetch({
            "/localities/Alpha": () => detail({ name: "Alpha", avg_rent: 25000 }),
            "/localities/Beta": () => detail({ name: "Beta", avg_rent: 18000, accessibility: noAccess, amenity_measured: false }),
            "/localities/Nowhere": () => new Response("{}", { status: 404 }),
            "/localities": () => list([]),
        });
        renderAt("/compare?l=Alpha&l=Beta&l=Nowhere");
        expect(await screen.findByRole("link", { name: "Beta" })).toBeTruthy();
        expect(screen.getByText("Not found: Nowhere.")).toBeTruthy();
        const metroRow = screen.getByText("Nearest metro station").closest("tr")!;
        expect(within(metroRow).getByText("1.2 km")).toBeTruthy();
        expect(within(metroRow).getByText("Not yet mapped")).toBeTruthy();
        expect(within(metroRow).queryByText("0")).toBeNull();
        expect(screen.getByText("In the June 2021 data, typical asking rent is ₹7,000 a month lower in Beta than in Alpha.")).toBeTruthy();
        expect(screen.getByText(/Beta has not been mapped yet/)).toBeTruthy();
        // Scores are not the primary comparison.
        const table = screen.getByRole("table");
        expect(within(table).queryByText(/score/i)).toBeNull();
        expect(within(table).queryByText(/Listings/)).toBeNull();
    });

    describe("Add", () => {
        const input = () => screen.getByLabelText("Locality to add");
        const button = () => screen.getByRole<HTMLButtonElement>("button", { name: "Add" });
        const type = (text: string) => fireEvent.change(input(), { target: { value: text } });
        const where = () => screen.getByTestId("where").textContent;
        const status = () => screen.getAllByRole("status").find((s) => s.tagName === "P")?.textContent;

        /** /localities answers when the test says so. */
        function heldList() {
            const real = globalThis.fetch;
            let release!: (r: Response) => void;
            globalThis.fetch = ((url: RequestInfo | URL, init?: RequestInit) =>
                new URL(String(url), "http://x").pathname.endsWith("/localities")
                    ? new Promise<Response>((resolve) => (release = resolve))
                    : real(url, init)) as typeof fetch;
            return (body: unknown, status = 200) => act(async () => release(new Response(JSON.stringify(body), { status })));
        }
        const alpha = { "/localities/Alpha": () => detail({ name: "Alpha" }) };

        it("holds a name added while the list loads, then adds it", async () => {
            mockFetch(alpha);
            const respond = heldList();
            renderAt("/compare");
            type("alpha");
            expect(status()).toBe("Loading the locality list…");
            fireEvent.click(button());
            expect(status()).toContain("“alpha” will be added");
            expect(screen.queryByRole("alert")).toBeNull();
            expect(button().disabled).toBe(true);
            expect(where()).toBe("/compare");
            await respond(list([summary({ locality: "Alpha" })]));
            expect(where()).toBe("/compare?l=Alpha");
            expect((input() as HTMLInputElement).value).toBe("");
        });

        it("checks a held name when the list arrives, and forgets it if the text changes", async () => {
            mockFetch(alpha);
            const respond = heldList();
            renderAt("/compare");
            type("Alpha");
            fireEvent.click(button());
            type("Alph");
            await respond(list([summary({ locality: "Alpha" })]));
            expect(where()).toBe("/compare");
            expect(screen.queryByRole("alert")).toBeNull();
            fireEvent.click(button());
            expect(screen.getByRole("alert").textContent).toBe("No locality called “Alph”. Pick one from the list.");
        });

        it("says when the list failed, and adds the held name after a retry", async () => {
            mockFetch(alpha);
            const respond = heldList();
            renderAt("/compare");
            type("Alpha");
            fireEvent.click(button());
            await respond({}, 500);
            expect(screen.getByRole("alert").textContent).toContain("could not be loaded");
            fireEvent.click(screen.getByRole("button", { name: "Try again" }));
            expect(screen.queryByRole("alert")).toBeNull();
            await respond(list([summary({ locality: "Alpha" })]));
            expect(where()).toBe("/compare?l=Alpha");
        });

        it("offers no Add for an empty list, and explains blank and repeated names", async () => {
            mockFetch({ ...alpha, "/localities": () => list([]) });
            const first = renderAt("/compare");
            expect((await screen.findByRole("alert")).textContent).toContain("No localities are available to add");
            expect(button().disabled).toBe(true);
            first.unmount();
            mockFetch({ ...alpha, "/localities": () => list([summary({ locality: "Alpha" })]) });
            renderAt("/compare?l=Alpha");
            await screen.findByRole("link", { name: "Alpha" });
            fireEvent.click(button());
            expect(screen.getByRole("alert").textContent).toBe("Type a locality name first.");
            type("Alpha");
            fireEvent.click(button());
            expect(screen.getByRole("alert").textContent).toBe("Alpha is already in the comparison.");
        });
    });
});

describe("Age of the rents", () => {
    it("the locality page dates the rents to June 2021, whatever import date the API reports", async () => {
        const august = "2026-08-02T10:00:00+05:30";
        mockFetch({
            "/localities/": () => detail({ name: "Alpha" }),
            "/data/freshness": () => ({
                sources: [{ source: "rental_listings", label: "Rental listings", record_count: 500, period_start: august, period_end: august, last_refreshed_at: august, status: "available" }],
            }),
        });
        renderAt("/locality/alpha");
        expect(await screen.findByText(/Kaggle dataset of Makaan.com listings, published in June 2021 and imported into NIVAAS in August 2026/)).toBeTruthy();
        expect(screen.getAllByText(/historical asking rents from June 2021 data, not current market prices/).length).toBeGreaterThan(0);
        expect(screen.queryByText(/collected in/)).toBeNull();
        expect(screen.getByText("AI-generated illustration, not a photograph of this locality")).toBeTruthy();
    });
});
