import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import { AnswerBody } from "@/components/nivbot/AnswerBody";
import { NivBot } from "@/components/nivbot/NivBot";
import { accessValue, fallbackNote } from "@/lib/format";
import { chat, detail, mockFetch } from "@/test/fixtures";

beforeAll(() => {
    // jsdom has no layout; NivBot scrolls the newest message into view.
    Element.prototype.scrollIntoView = vi.fn();
});
afterEach(cleanup);

function openAndAsk(question: string) {
    fireEvent.click(screen.getByRole("button", { name: "Ask NivBot" }));
    fireEvent.change(screen.getByLabelText("Your question"), { target: { value: question } });
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
}

describe("NivBot", () => {
    it("echoes the returned conversation state on the next turn", async () => {
        const fetch = mockFetch({ "/nivbot/chat": () => chat() });
        render(<NivBot contextKey="t" locality="Alpha" />);
        openAndAsk("What is the rent?");
        expect(await screen.findByText(/average asking rent/)).toBeTruthy();

        fireEvent.change(screen.getByLabelText("Your question"), { target: { value: "And listings?" } });
        fireEvent.click(screen.getByRole("button", { name: "Ask" }));
        await screen.findAllByText(/average asking rent/);

        const bodies = fetch.mock.calls.map(([, init]) => JSON.parse(String(init?.body)));
        expect(bodies[0].state).toBeNull();
        expect(bodies[0].locality_name).toBe("Alpha");
        expect(bodies[1].state).toEqual(chat().state);
    });

    it("shows sources in plain language, without internal table names", async () => {
        mockFetch({ "/nivbot/chat": () => chat() });
        render(<NivBot contextKey="t" />);
        openAndAsk("rent in Alpha");
        fireEvent.click(await screen.findByRole("button", { name: "Sources (1)" }));
        expect(screen.getByText("NIVAAS listing sample")).toBeTruthy();
        expect(document.body.textContent).not.toContain("feature_store");
    });

    it("echoes exclusions, BHK and paging state unchanged, so follow-ups keep them", async () => {
        const state = { ...chat().state, excluded: ["Beta"], bhk: 2, ranked_source: "engine", shown: 5 };
        const fetch = mockFetch({ "/nivbot/chat": () => chat({ state }) });
        render(<NivBot contextKey="t" />);
        openAndAsk("cheap places but not Beta");
        await screen.findByText(/average asking rent/);
        fireEvent.change(screen.getByLabelText("Your question"), { target: { value: "show me something else" } });
        fireEvent.click(screen.getByRole("button", { name: "Ask" }));
        await screen.findAllByText(/average asking rent/);
        const bodies = fetch.mock.calls.map(([, init]) => JSON.parse(String(init?.body)));
        expect(bodies[1].state).toEqual(state);
    });

    it("shows the source label the backend sends", async () => {
        const base = chat().citations[0]!;
        mockFetch({ "/nivbot/chat": () => chat({ citations: [{ ...base, source_label: "OpenStreetMap, mapped places" }] }) });
        render(<NivBot contextKey="t" />);
        openAndAsk("rent in Alpha");
        fireEvent.click(await screen.findByRole("button", { name: "Sources (1)" }));
        expect(screen.getByText("OpenStreetMap, mapped places")).toBeTruthy();
    });

    it("shows no status note for a verified answer", async () => {
        mockFetch({ "/nivbot/chat": () => chat() });
        render(<NivBot contextKey="t" />);
        openAndAsk("rent in Alpha");
        await screen.findByText(/average asking rent/);
        expect(screen.queryByText(/Not verified/)).toBeNull();
        expect(document.body.textContent).not.toMatch(/\d+% (confiden|sure)/i);
    });

    it("labels a validated answer with cited sources as checked", async () => {
        mockFetch({ "/nivbot/chat": () => chat() });
        render(<NivBot contextKey="t" />);
        openAndAsk("rent in Alpha");
        expect(await screen.findByText(/Checked: every figure in this answer matches the cited NIVAAS data/)).toBeTruthy();
    });

    it("never labels an answer checked without cited sources or without validation", async () => {
        mockFetch({ "/nivbot/chat": () => chat({ citations: [] }) });
        render(<NivBot contextKey="t" />);
        openAndAsk("hello");
        await screen.findByText(/average asking rent/);
        expect(screen.queryByText(/Checked:/)).toBeNull();
        cleanup();
        mockFetch({ "/nivbot/chat": () => chat({ grounded: false }) });
        render(<NivBot contextKey="t2" />);
        openAndAsk("rent in Alpha");
        await screen.findByText(/Not verified/);
        expect(screen.queryByText(/Checked:/)).toBeNull();
    });

    it("does not label a no-data answer as checked", async () => {
        const gap = {
            id: "E3",
            kind: "unavailable",
            group: "rent",
            locality: "Alpha",
            field: "deposit",
            label: "security deposit",
            value: null,
            display: "not available",
            source: "data coverage audit",
            source_label: "NIVAAS data coverage",
            as_of: null,
            note: null,
        };
        mockFetch({
            "/nivbot/chat": () =>
                chat({ answer: "I don't have deposit data for Alpha [E3].", citations: [gap], unavailable: ["security deposit"] }),
        });
        render(<NivBot contextKey="t" />);
        openAndAsk("deposit in Alpha?");
        expect(await screen.findByText("Not covered by NIVAAS data: security deposit.")).toBeTruthy();
        expect(screen.queryByText(/Checked:/)).toBeNull();
    });

    it("warns when the backend marks an answer as not grounded", async () => {
        mockFetch({ "/nivbot/chat": () => chat({ grounded: false }) });
        render(<NivBot contextKey="t" />);
        openAndAsk("rent in Alpha");
        expect(await screen.findByText(/Not verified: parts of this answer/)).toBeTruthy();
    });

    it("says which topics NIVAAS has no data for", async () => {
        mockFetch({ "/nivbot/chat": () => chat({ unavailable: ["safety", "water supply"] }) });
        render(<NivBot contextKey="t" />);
        openAndAsk("is Alpha safe?");
        expect(await screen.findByText("Not covered by NIVAAS data: safety, water supply.")).toBeTruthy();
    });

    it("explains a fallback to the data-only answer", async () => {
        mockFetch({ "/nivbot/chat": () => chat({ fallback_reason: "llm_timeout" }) });
        render(<NivBot contextKey="t" />);
        openAndAsk("rent in Alpha");
        expect(await screen.findByText(/writing service was unavailable/)).toBeTruthy();
    });

    it("maps every fallback reason the backend sends, and ignores unknown ones", () => {
        expect(fallbackNote(null)).toBeNull();
        expect(fallbackNote("validation_failed")).toMatch(/did not match the NIVAAS figures/);
        expect(fallbackNote("prompt_injection_detected")).toMatch(/ignored instructions/);
        for (const kind of ["timeout", "http", "unavailable", "empty"]) {
            expect(fallbackNote(`llm_${kind}`)).toMatch(/unavailable/);
        }
        expect(fallbackNote("something_new")).toBeNull();
    });

    it("rejects a chat response that breaks the contract", async () => {
        const error = vi.spyOn(console, "error").mockImplementation(() => {});
        mockFetch({ "/nivbot/chat": () => ({ ...chat(), grounded: "yes" }) });
        render(<NivBot contextKey="t" />);
        openAndAsk("rent in Alpha");
        expect(await screen.findByText(/unexpected format/)).toBeTruthy();
        expect(screen.queryByText(/average asking rent/)).toBeNull();
        error.mockRestore();
    });

    it("scrolls a new answer to its start, not its end", async () => {
        const scroll = vi.mocked(Element.prototype.scrollIntoView);
        mockFetch({ "/nivbot/chat": () => chat() });
        render(<NivBot contextKey="t" />);
        openAndAsk("rent in Alpha");
        await screen.findByText(/average asking rent/);
        // The answer and the end of "pending" can land in separate renders; wait for the settled scroll.
        await waitFor(() => expect(scroll.mock.calls.at(-1)?.[0]).toEqual({ block: "start" }));
        expect((scroll.mock.contexts.at(-1) as Element).textContent).toContain("average asking rent");
    });

    it("offers follow-ups for the answer it gave", async () => {
        mockFetch({ "/nivbot/chat": () => chat({ intent: "comparison", localities: ["Alpha", "Beta"] }) });
        render(<NivBot contextKey="t" />);
        openAndAsk("Compare Alpha and Beta");
        expect(await screen.findByRole("button", { name: "Which has lower rent?" })).toBeTruthy();
    });

    it("does not offer a follow-up the user has already asked", async () => {
        mockFetch({ "/nivbot/chat": () => chat({ intent: "comparison", localities: ["Alpha", "Beta"] }) });
        render(<NivBot contextKey="t" />);
        openAndAsk("which has lower rent?");
        expect(await screen.findByRole("button", { name: "What about hospitals?" })).toBeTruthy();
        expect(screen.queryByRole("button", { name: "Which has lower rent?" })).toBeNull();
    });

    it("keeps the question and lets the user retry after an error", async () => {
        let calls = 0;
        const fetch = mockFetch({
            "/nivbot/chat": () => {
                calls += 1;
                return calls === 1
                    ? new Response(JSON.stringify({ detail: "Too many requests." }), { status: 429 })
                    : chat();
            },
        });
        render(<NivBot contextKey="t" />);
        openAndAsk("rent in Alpha");
        expect((await screen.findByRole("alert")).textContent).toContain("Too many requests.");
        expect(screen.getByText("rent in Alpha")).toBeTruthy();

        fireEvent.click(screen.getByRole("button", { name: "Try again" }));
        expect(await screen.findByText(/average asking rent/)).toBeTruthy();
        expect(screen.getAllByText("rent in Alpha")).toHaveLength(1);
        expect(fetch).toHaveBeenCalledTimes(2);
    });

    it("starts over when the page context changes", async () => {
        mockFetch({ "/nivbot/chat": () => chat() });
        const view = render(<NivBot contextKey="a" />);
        openAndAsk("rent in Alpha");
        await screen.findByText(/average asking rent/);
        view.rerender(<NivBot contextKey="b" />);
        expect(screen.queryByText(/average asking rent/)).toBeNull();
    });
});

describe("AnswerBody", () => {
    it("numbers citation markers in citation order and drops unknown ones", () => {
        const citations = [chat().citations[0]!, { ...chat().citations[0]!, id: "E7" }];
        const { container } = render(
            <AnswerBody text={"Rent [E7] and [E1].\n- one [E1]\n- two [E99]"} citations={citations} />,
        );
        expect([...container.querySelectorAll("sup")].map((s) => s.textContent)).toEqual(["2", "1", "1"]);
        expect(container.querySelectorAll("li")).toHaveLength(2);
        expect(container.textContent).not.toContain("[E");
    });
});

describe("formatting", () => {
    it("never turns a missing accessibility value into zero", () => {
        const missing = detail({ name: "A" }).accessibility[1]!;
        expect(accessValue(missing)).toBe("–");
        expect(accessValue({ ...missing, value: 0, status: "zero_in_source" })).toBe("0");
    });

});
