import { useEffect, useRef, useState, type FormEvent } from "react";

import { AnswerBody, Sources } from "@/components/nivbot/AnswerBody";
import { followUps, starterQuestions } from "@/components/nivbot/suggestions";
import { ApiError, askNivBot, type NivBotEvidence, type NivBotPresentation, type NivBotState } from "@/lib/api";
import { fallbackNote } from "@/lib/format";
import { RENT_HISTORICAL } from "@/lib/rentData";

type Message =
    | { role: "user"; text: string }
    | {
          role: "bot";
          text: string;
          citations: NivBotEvidence[];
          presentation: NivBotPresentation | null;
          suggestions: string[];
          grounded: boolean;
          unavailable: string[];
          fallbackReason: string | null;
      }
    | { role: "error"; text: string; retry: string };

const MAX_QUESTION = 500;

/**
 * NivBot: questions answered from NIVAAS data. The server is stateless, so
 * the conversation state it returns is echoed back on the next turn.
 *
 * `locality` scopes the conversation to a locality page; `compare` lets
 * "these" or "the top two" refer to the localities on screen. `seedState`
 * starts the conversation from what the page already shows (the Find page's
 * search inputs and ranked results), so "why is the first one top?" refers
 * to that ranking. A change of `contextKey` starts a new conversation.
 */
export function NivBot({
    locality,
    compare = [],
    contextKey,
    seedState = null,
}: {
    locality?: string;
    compare?: string[];
    contextKey: string;
    seedState?: NivBotState | null;
}) {
    const [open, setOpen] = useState(false);
    const [messages, setMessages] = useState<Message[]>([]);
    const [state, setState] = useState<NivBotState | null>(null);
    const [input, setInput] = useState("");
    const [pending, setPending] = useState(false);
    const endRef = useRef<HTMLDivElement>(null);
    const lastRef = useRef<HTMLDivElement>(null);
    const inputRef = useRef<HTMLInputElement>(null);
    const abortRef = useRef<AbortController | null>(null);
    // The seed for the next reset; read through a ref so only `contextKey` restarts the conversation.
    const seedRef = useRef(seedState);
    useEffect(() => {
        seedRef.current = seedState;
    });

    const reset = () => {
        abortRef.current?.abort();
        setMessages([]);
        setState(seedRef.current);
        setPending(false);
    };

    // A new page context starts a new conversation.
    useEffect(reset, [contextKey]);
    useEffect(() => () => abortRef.current?.abort(), []);

    // While waiting, follow the end; when an answer arrives, show its start so a long answer reads from the top.
    useEffect(() => {
        const last = messages[messages.length - 1];
        if (!pending && last && last.role !== "user") lastRef.current?.scrollIntoView({ block: "start" });
        else endRef.current?.scrollIntoView({ block: "end" });
    }, [messages, pending]);

    useEffect(() => {
        if (open) inputRef.current?.focus();
        const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
        window.addEventListener("keydown", onKey);
        return () => window.removeEventListener("keydown", onKey);
    }, [open]);

    const ask = async (raw: string) => {
        const question = raw.trim().slice(0, MAX_QUESTION);
        if (!question || pending) return;
        setInput("");
        setMessages((m) => [...m, { role: "user", text: question }]);
        setPending(true);
        const controller = new AbortController();
        abortRef.current = controller;
        try {
            const response = await askNivBot(question, { locality, compare, state }, controller.signal);
            setState(response.state);
            setMessages((m) => [
                ...m,
                {
                    role: "bot",
                    text: response.answer,
                    citations: response.citations,
                    presentation: response.presentation ?? null,
                    suggestions: followUps(response),
                    grounded: response.grounded,
                    unavailable: response.unavailable,
                    fallbackReason: response.fallback_reason,
                },
            ]);
        } catch (error) {
            if (controller.signal.aborted) return;
            const text = error instanceof ApiError ? error.message : "Something went wrong. Please try again.";
            setMessages((m) => [...m, { role: "error", text, retry: question }]);
        } finally {
            if (!controller.signal.aborted) setPending(false);
        }
    };

    const submit = (event: FormEvent) => {
        event.preventDefault();
        void ask(input);
    };

    const last = messages[messages.length - 1];
    // Follow-ups are fixed per answer type, so leave out any the user has already asked.
    const asked = new Set(messages.flatMap((m) => (m.role === "user" ? [m.text.toLowerCase()] : [])));
    const suggestions = (
        messages.length === 0 ? starterQuestions(locality, compare) : last?.role === "bot" ? last.suggestions : []
    ).filter((q) => !asked.has(q.toLowerCase()));

    return (
        <>
            {open && (
                <section
                    role="dialog"
                    aria-label="NivBot"
                    className="fixed inset-0 z-50 flex flex-col bg-ink-raised sm:inset-auto sm:bottom-20 sm:right-5 sm:h-[min(40rem,calc(100vh-7rem))] sm:w-[27rem] sm:rounded sm:border sm:border-line-dark sm:shadow-floating"
                >
                    <header className="flex items-center justify-between border-b border-line-dark px-4 py-3">
                        <div>
                            <h2 className="font-sans text-body font-medium text-text-primary">NivBot</h2>
                            <p className="text-caption font-normal text-text-tertiary">
                                {locality ? `About ${locality} and other localities` : "Answers from NIVAAS data, with sources"}
                            </p>
                        </div>
                        <div className="flex items-center gap-3 text-body-sm">
                            {messages.length > 0 && (
                                <button onClick={reset} className="text-text-tertiary hover:text-text-primary">
                                    New chat
                                </button>
                            )}
                            <button
                                onClick={() => setOpen(false)}
                                aria-label="Close NivBot"
                                className="px-1 text-lg leading-none text-text-secondary hover:text-text-primary"
                            >
                                ×
                            </button>
                        </div>
                    </header>

                    <div className="flex-1 space-y-4 overflow-y-auto px-4 py-4" aria-live="polite">
                        {messages.length === 0 && (
                            <p className="text-body-sm text-text-secondary">
                                Ask about rent, listings, scores, rankings, comparisons, or mapped transport and amenities.
                                NivBot answers only from NIVAAS data and says when something is not covered.{" "}
                                {RENT_HISTORICAL}
                            </p>
                        )}
                        {messages.map((m, i) => (
                            <div key={i} ref={i === messages.length - 1 ? lastRef : undefined}>
                                {m.role === "user" ? (
                                    <p
                                        className="ml-auto w-fit max-w-[85%] rounded bg-signal-500/25 px-3 py-2 text-body-sm text-text-primary"
                                    >
                                        {m.text}
                                    </p>
                                ) : m.role === "bot" ? (
                                    <div className="text-body-sm leading-relaxed text-text-secondary">
                                        <AnswerBody text={m.text} citations={m.citations} presentation={m.presentation} />
                                        <Sources citations={m.citations} />
                                        <AnswerStatus
                                            grounded={m.grounded}
                                            citations={m.citations}
                                            unavailable={m.unavailable}
                                            fallbackReason={m.fallbackReason}
                                        />
                                    </div>
                                ) : (
                                    <div role="alert" className="rounded border border-danger/40 px-3 py-2 text-body-sm">
                                        <p className="text-text-primary">{m.text}</p>
                                        <button
                                            onClick={() => {
                                                // Drop the failed question and its error; ask() adds the question again.
                                                setMessages((list) => list.slice(0, Math.max(0, i - 1)));
                                                void ask(m.retry);
                                            }}
                                            className="mt-1 text-signal-300 hover:underline"
                                        >
                                            Try again
                                        </button>
                                    </div>
                                )}
                            </div>
                        ))}
                        {pending && (
                            <p role="status" className="text-body-sm text-text-tertiary">
                                Looking this up…
                            </p>
                        )}
                        <div ref={endRef} />
                    </div>

                    {suggestions.length > 0 && !pending && (
                        <div className="flex flex-wrap gap-2 border-t border-line-dark px-4 py-3">
                            {suggestions.map((q) => (
                                <button
                                    key={q}
                                    onClick={() => void ask(q)}
                                    className="rounded-sm border border-line-dark px-2.5 py-1 text-left text-caption font-normal text-text-secondary hover:border-signal-300 hover:text-text-primary"
                                >
                                    {q}
                                </button>
                            ))}
                        </div>
                    )}

                    <form onSubmit={submit} className="flex gap-2 border-t border-line-dark p-3">
                        <label className="flex-1">
                            <span className="sr-only">Your question</span>
                            <input
                                ref={inputRef}
                                value={input}
                                maxLength={MAX_QUESTION}
                                onChange={(e) => setInput(e.target.value)}
                                placeholder="Ask about a Bengaluru locality"
                                className="field"
                            />
                        </label>
                        <button type="submit" disabled={pending || !input.trim()} className="btn-primary">
                            Ask
                        </button>
                    </form>
                </section>
            )}
            <button
                onClick={() => setOpen((o) => !o)}
                aria-expanded={open}
                className={`fixed bottom-4 right-5 z-50 rounded border border-line-dark bg-ink-overlay px-4 py-2.5 text-body-sm text-text-primary shadow-floating hover:border-signal-300 ${open ? "hidden sm:block" : ""}`}
            >
                {open ? "Close NivBot" : "Ask NivBot"}
            </button>
        </>
    );
}

/**
 * Answer status from the backend: never a confidence figure, only what the server checked.
 * "Checked" needs both the server's validation (every figure and citation matched the evidence:
 * `grounded`) and at least one cited source, or, when a topic is not covered, at least one cited
 * data value. An answer with nothing to check (a greeting, an out-of-scope reply, "no data on
 * deposits") passes validation trivially and gets no label.
 */
function AnswerStatus({
    grounded,
    citations,
    unavailable,
    fallbackReason,
}: {
    grounded: boolean;
    citations: NivBotEvidence[];
    unavailable: string[];
    fallbackReason: string | null;
}) {
    const note = fallbackNote(fallbackReason);
    // A "no data on X" answer cites only the gap and the coverage note: nothing to check.
    const sources = citations.filter((c) => c.kind !== "unavailable");
    const data = sources.filter((c) => c.kind !== "knowledge");
    const checked = grounded && (unavailable.length === 0 ? sources.length > 0 : data.length > 0);
    if (!checked && grounded && !note && unavailable.length === 0) return null;
    return (
        <div className="mt-2 space-y-1 text-caption font-normal">
            {checked && (
                <p role="note" className="text-text-tertiary">
                    <span aria-hidden="true">✓ </span>
                    Checked: every figure in this answer matches the cited NIVAAS data
                    {unavailable.length > 0 ? " (partly covered, see below)" : ""}.
                </p>
            )}
            {!grounded && (
                <p role="note" className="rounded border border-brass-500/50 px-2 py-1 text-brass-500">
                    Not verified: parts of this answer could not be matched to NIVAAS data. Check the figures before
                    relying on them.
                </p>
            )}
            {unavailable.length > 0 && (
                <p className="text-text-tertiary">Not covered by NIVAAS data: {unavailable.join(", ")}.</p>
            )}
            {note && <p className="text-text-tertiary">{note}</p>}
        </div>
    );
}
