import { useState, type FormEvent } from "react";
import { motion, useReducedMotion } from "framer-motion";

import { PHOTOS } from "@/components/PhotoBackdrop";
import { Chapter, EASE, ImageCaption, Prompt } from "@/components/journey/Chapter";
import { LocationSearch } from "@/components/journey/LocationSearch";
import type { MultiPriority } from "@/lib/api";
import {
    BUDGETS,
    EMPTY_ANSWERS,
    MAX_PRIORITIES,
    PRIORITY_OPTIONS,
    WHO_OPTIONS,
    type Answers,
    type DestinationChoice,
} from "@/lib/journey";

/**
 * The guided NIVAAS journey, restored from the original Journey.tsx (b65e471):
 * full-screen illustrated chapters that unlock one after another and scroll
 * into view. Questions: an optional name, budget, where you work or study (free
 * text with search), up to two priorities, and who is moving in. Nothing here
 * scores anything: the answers go to the backend engine.
 */
export function Journey({ initial, onComplete }: { initial?: Answers; onComplete: (answers: Answers) => void }) {
    const [answers, setAnswers] = useState<Answers>(initial ?? EMPTY_ANSWERS);
    const [nameDraft, setNameDraft] = useState(initial?.name ?? "");
    const [step, setStep] = useState(initial ? 4 : 0);
    const reduce = useReducedMotion();

    const unlock = (n: number, id: string) => {
        setStep((s) => Math.max(s, n));
        requestAnimationFrame(() => {
            setTimeout(() => document.getElementById(id)?.scrollIntoView?.({ behavior: reduce ? "auto" : "smooth", block: "start" }), 120);
        });
    };

    const togglePriority = (key: MultiPriority) =>
        setAnswers((a) => {
            if (a.priorities.includes(key)) return { ...a, priorities: a.priorities.filter((p) => p !== key) };
            if (a.priorities.length >= MAX_PRIORITIES) return a;
            return { ...a, priorities: [...a.priorities, key] };
        });

    const startWithName = (event: FormEvent) => {
        event.preventDefault();
        setAnswers((a) => ({ ...a, name: nameDraft.trim().slice(0, 40) }));
        unlock(1, "ch-budget");
    };

    const confirmDestination = (choice: DestinationChoice | null) => {
        setAnswers((a) => ({ ...a, destination: choice && choice.text.trim() ? choice : null }));
        unlock(3, "ch-priorities");
    };

    return (
        <div className="relative">
            {/* Introduction and the optional name */}
            <section aria-label="Introduction" className="relative flex min-h-screen w-full items-center justify-center overflow-hidden px-6">
                <img src={PHOTOS.metro} alt="" aria-hidden className="absolute inset-0 h-full w-full object-cover" />
                <div className="absolute inset-0 bg-black/60" />
                <ImageCaption />
                <motion.form
                    initial={reduce ? false : { opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.8, ease: EASE }}
                    onSubmit={startWithName}
                    className="glass relative z-10 w-full max-w-md p-8 text-left sm:p-10"
                >
                    <p className="track-wide text-[0.6rem] text-brass-300">Five short questions</p>
                    <h1 className="mt-4 text-3xl font-light text-text-primary">What should we call you?</h1>
                    <label htmlFor="nivaas-name" className="sr-only">
                        Your name (optional)
                    </label>
                    <input
                        id="nivaas-name"
                        value={nameDraft}
                        onChange={(e) => setNameDraft(e.target.value)}
                        placeholder="Your name (optional)"
                        autoComplete="given-name"
                        maxLength={40}
                        className="mt-6 w-full rounded-2xl border border-white/15 bg-transparent px-5 py-4 text-body text-text-primary outline-none transition-colors placeholder:text-text-tertiary focus:border-signal-300"
                    />
                    <button type="submit" className="btn-dusk mt-5 w-full">
                        {nameDraft.trim() ? "Continue" : "Begin"}
                    </button>
                    <p className="mt-4 text-caption font-normal text-text-tertiary">
                        Your name only personalises this page. It is not sent anywhere.
                    </p>
                </motion.form>
            </section>

            {step >= 1 && (
                <Chapter id="ch-budget" image={PHOTOS.towers} label="Budget">
                    <Prompt
                        step="01"
                        eyebrow={answers.name ? `Hello, ${answers.name}` : "Budget"}
                        title="What feels comfortable each month?"
                        caption="Pick a monthly rent range. NIVAAS compares it with historical asking rents from June 2021, so expect today's rents to differ."
                    />
                    <div role="group" aria-label="Monthly rent budget" className="mt-10 flex flex-wrap gap-3">
                        {BUDGETS.map((b) => (
                            <button
                                key={b.key}
                                type="button"
                                className="chip"
                                aria-pressed={answers.budget?.key === b.key}
                                onClick={() => {
                                    setAnswers((a) => ({ ...a, budget: b }));
                                    unlock(2, "ch-work");
                                }}
                            >
                                {b.label}
                            </button>
                        ))}
                    </div>
                </Chapter>
            )}

            {step >= 2 && (
                <Chapter id="ch-work" image={PHOTOS.metro} label="Work or study">
                    <Prompt
                        step="02"
                        eyebrow="Work or study"
                        title="Where does your day begin?"
                        caption="Type an office, campus, tech park, landmark, metro station or neighbourhood."
                    />
                    <LocationSearch
                        value={answers.destination}
                        onChange={(d) => setAnswers((a) => ({ ...a, destination: d }))}
                        onConfirm={confirmDestination}
                    />
                </Chapter>
            )}

            {step >= 3 && (
                <Chapter id="ch-priorities" image={PHOTOS.courtyard} label="Priorities">
                    <Prompt
                        step="03"
                        eyebrow="Priorities"
                        title="What matters most in a home?"
                        caption="Choose up to two. We will rank neighbourhoods around them."
                    />
                    <div role="group" aria-label="Priorities, choose up to two" className="mt-10 flex flex-wrap gap-3">
                        {PRIORITY_OPTIONS.map((p) => {
                            const on = answers.priorities.includes(p.key);
                            const full = !on && answers.priorities.length >= MAX_PRIORITIES;
                            return (
                                <button
                                    key={p.key}
                                    type="button"
                                    className="chip"
                                    aria-pressed={on}
                                    disabled={full}
                                    onClick={() => togglePriority(p.key)}
                                >
                                    {p.label}
                                </button>
                            );
                        })}
                    </div>
                    <p className="mt-4 text-caption font-normal text-text-tertiary" aria-live="polite">
                        {answers.priorities.length}/{MAX_PRIORITIES} chosen
                        {answers.priorities.includes("commute") && !answers.destination?.id
                            ? ". “Near your work area” only counts when NIVAAS can locate where you work or study."
                            : ""}
                    </p>
                    <button
                        type="button"
                        disabled={answers.priorities.length === 0}
                        onClick={() => unlock(4, "ch-who")}
                        className="btn-dusk mt-8"
                    >
                        {answers.priorities.length ? "Continue" : "Pick at least one"}
                    </button>
                </Chapter>
            )}

            {step >= 4 && (
                <Chapter id="ch-who" image={PHOTOS.avenue} label="Who is moving">
                    <Prompt step="04" eyebrow="Who is moving" title="Who's moving in?" caption="The last question is the shortest one." />
                    <div role="group" aria-label="Who is moving in" className="mt-10 flex flex-wrap gap-3">
                        {WHO_OPTIONS.map((w) => (
                            <button
                                key={w.key}
                                type="button"
                                className="chip"
                                aria-pressed={answers.who === w.key}
                                disabled={!answers.budget || answers.priorities.length === 0}
                                onClick={() => {
                                    const next = { ...answers, who: w.key };
                                    setAnswers(next);
                                    onComplete(next);
                                }}
                            >
                                {w.label}
                            </button>
                        ))}
                    </div>
                    {(!answers.budget || answers.priorities.length === 0) && (
                        <p className="mt-4 text-body-sm text-brass-300">Choose a budget and at least one priority first.</p>
                    )}
                </Chapter>
            )}
        </div>
    );
}

/** "We've seen enough." — the short pause of the original journey, while the engine ranks. */
export function Pause({ name }: { name: string }) {
    const reduce = useReducedMotion();
    return (
        <section aria-label="Finding matches" role="status" className="relative flex h-screen w-full items-center justify-center overflow-hidden">
            <motion.img
                initial={reduce ? false : { scale: 1.18, opacity: 0 }}
                animate={{ scale: 1, opacity: 1 }}
                transition={{ duration: 3.4, ease: EASE }}
                src={PHOTOS.courtyard}
                alt=""
                aria-hidden
                className="absolute inset-0 h-full w-full object-cover"
            />
            <div className="veil absolute inset-0" />
            <div className="relative z-10 px-6 text-center">
                <motion.p
                    initial={reduce ? false : { opacity: 0, y: 20 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 1.2, delay: 0.3 }}
                    className="font-display text-4xl font-light leading-tight text-text-primary sm:text-6xl"
                >
                    We've seen enough.
                </motion.p>
                <motion.p
                    initial={reduce ? false : { opacity: 0 }}
                    animate={{ opacity: 1 }}
                    transition={{ duration: 1.2, delay: 1 }}
                    className="track-wide mt-7 text-[0.65rem] text-brass-300"
                >
                    {name ? `Finding your Bengaluru, ${name}` : "Finding your Bengaluru"}
                </motion.p>
            </div>
        </section>
    );
}
