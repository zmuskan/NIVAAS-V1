import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";

import { ApiError, geocodePlace, searchPlaces, type Place } from "@/lib/api";
import type { DestinationChoice } from "@/lib/journey";

type Option = Place & { external?: boolean };

const DISCLOSURE =
    "Searching beyond NIVAAS sends what you typed to OpenStreetMap's Nominatim service to find the place. NIVAAS does not store it.";

/**
 * "Where will you work or study?": free text with suggestions.
 *
 * Suggestions come from NIVAAS's own catalogue as the user types (localities,
 * workplaces, colleges, hospitals, stations). OpenStreetMap Nominatim is asked
 * only when the user submits a search that the catalogue could not answer (or
 * asks for it), never per keystroke. Several places can share a name, so each
 * suggestion shows its type and nearby area. The user may also continue with
 * plain text; the server then reports that it could not locate it.
 */
export function LocationSearch({
    value,
    onChange,
    onConfirm,
}: {
    value: DestinationChoice | null;
    onChange: (choice: DestinationChoice | null) => void;
    onConfirm: (choice: DestinationChoice | null) => void;
}) {
    const [text, setText] = useState(value?.text ?? "");
    const [local, setLocal] = useState<Option[]>([]);
    const [external, setExternal] = useState<Option[]>([]);
    const [active, setActive] = useState(-1);
    const [open, setOpen] = useState(false);
    const [status, setStatus] = useState<string | null>(null);
    const [searching, setSearching] = useState(false);
    const [externalTried, setExternalTried] = useState<string | null>(null);
    const listId = useId();
    const inputId = useId();
    const abort = useRef<AbortController | null>(null);

    const selected = value?.id ? value : null;
    const options: Option[] = [...local, ...external.filter((e) => !local.some((l) => l.id === e.id))];

    // Local suggestions while typing (debounced; NIVAAS's own server only).
    useEffect(() => {
        const q = text.trim();
        if (q.length < 2 || (selected && selected.text === text)) {
            setLocal([]);
            return;
        }
        const controller = new AbortController();
        const timer = setTimeout(() => {
            searchPlaces(q, controller.signal)
                .then((r) => {
                    setLocal(r.results);
                    setActive(-1);
                })
                .catch(() => setLocal([]));
        }, 180);
        return () => {
            clearTimeout(timer);
            controller.abort();
        };
    }, [text, selected]);

    const choose = (o: Option) => {
        const choice = { id: o.id, text: o.name, placeType: o.place_type, area: o.area };
        setText(o.name);
        setOpen(false);
        setStatus(null);
        onChange(choice);
        onConfirm(choice);
    };

    const searchOutside = async () => {
        const q = text.trim();
        if (q.length < 2) return;
        abort.current?.abort();
        const controller = new AbortController();
        abort.current = controller;
        setSearching(true);
        setExternalTried(q);
        setStatus(null);
        try {
            const r = await geocodePlace(q, controller.signal);
            setExternal(r.results.map((p) => ({ ...p, external: true })));
            setOpen(true);
            if (r.status === "empty") setStatus(`OpenStreetMap found no place called “${q}” in Bengaluru.`);
            else if (r.status !== "ok") setStatus(`${r.message ?? "Place search is unavailable right now."} You can continue without it.`);
        } catch (error) {
            setStatus(
                error instanceof ApiError && error.status === 429
                    ? "Too many searches in a short time. Please wait a moment, or continue without it."
                    : "Place search is unavailable right now. You can continue without it.",
            );
        } finally {
            setSearching(false);
        }
    };

    const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
        if (e.key === "ArrowDown") {
            e.preventDefault();
            setOpen(true);
            setActive((i) => Math.min(i + 1, options.length - 1));
        } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setActive((i) => Math.max(i - 1, -1));
        } else if (e.key === "Escape") {
            setOpen(false);
        } else if (e.key === "Enter") {
            e.preventDefault();
            const o = options[active];
            if (open && o) choose(o);
            else if (text.trim().length >= 2 && externalTried !== text.trim() && local.length === 0) void searchOutside();
            else setOpen(true);
        }
    };

    const activeId = active >= 0 && options[active] ? `${listId}-${active}` : undefined;

    return (
        <div className="glass mt-10 p-5 sm:p-6">
            <label htmlFor={inputId} className="sr-only">
                Where will you work or study?
            </label>
            <input
                id={inputId}
                role="combobox"
                aria-expanded={open && options.length > 0}
                aria-controls={listId}
                aria-autocomplete="list"
                aria-activedescendant={activeId}
                value={text}
                autoComplete="off"
                onChange={(e) => {
                    setText(e.target.value);
                    setOpen(true);
                    setExternal([]);
                    setExternalTried(null);
                    setStatus(null);
                    onChange(e.target.value.trim() ? { id: null, text: e.target.value } : null);
                }}
                onFocus={() => setOpen(true)}
                onKeyDown={onKey}
                placeholder="Where will you work or study?"
                className="w-full rounded-2xl border border-white/15 bg-transparent px-5 py-4 text-body text-text-primary outline-none transition-colors placeholder:text-text-tertiary focus:border-signal-300"
            />

            {selected && (
                <p className="mt-3 text-body-sm text-signal-300" aria-live="polite">
                    Selected: <span className="text-text-primary">{selected.text}</span>
                    {selected.placeType && <span className="text-text-secondary"> · {selected.placeType}</span>}
                    {selected.area && <span className="text-text-secondary"> · near {selected.area}</span>}
                </p>
            )}

            {open && options.length > 0 && (
                <ul id={listId} role="listbox" aria-label="Suggested places" className="mt-3 max-h-72 space-y-1 overflow-y-auto">
                    {options.map((o, i) => (
                        <li
                            key={o.id}
                            id={`${listId}-${i}`}
                            role="option"
                            aria-selected={i === active || value?.id === o.id}
                            onMouseDown={(e) => e.preventDefault()}
                            onClick={() => choose(o)}
                            className={`cursor-pointer rounded-2xl px-5 py-3 text-left text-body-sm transition-colors ${
                                i === active || value?.id === o.id
                                    ? "bg-signal-500/30 text-text-primary"
                                    : "text-text-secondary hover:bg-signal-500/15"
                            }`}
                        >
                            <span className="block text-text-primary">{o.name}</span>
                            <span className="block text-caption font-normal text-text-tertiary">
                                {o.place_type}
                                {o.area ? ` · near ${o.area}` : ""}
                                {o.external ? " · from OpenStreetMap" : ""}
                            </span>
                        </li>
                    ))}
                </ul>
            )}

            {text.trim().length >= 2 && !selected && (
                <div className="mt-4 space-y-2 text-caption font-normal text-text-tertiary">
                    {externalTried !== text.trim() && (
                        <button
                            type="button"
                            onClick={() => void searchOutside()}
                            disabled={searching}
                            className="text-body-sm text-signal-300 underline-offset-4 hover:underline disabled:opacity-50"
                        >
                            {searching ? "Searching OpenStreetMap…" : `Not listed? Search OpenStreetMap for “${text.trim()}”`}
                        </button>
                    )}
                    <p>{DISCLOSURE}</p>
                </div>
            )}

            {status && (
                <p role="status" className="mt-3 text-body-sm text-brass-300">
                    {status}
                </p>
            )}

            <div className="mt-6 flex flex-wrap items-center gap-4">
                <button type="button" className="btn-dusk" onClick={() => onConfirm(value)}>
                    {selected ? "Continue" : text.trim() ? "Continue with what I typed" : "Skip this question"}
                </button>
                {!selected && text.trim() && (
                    <span className="text-caption font-normal text-text-tertiary">
                        Without a matched place, NIVAAS will not use where you work or study.
                    </span>
                )}
            </div>
            {external.length > 0 && (
                <p className="mt-3 text-caption font-normal text-text-tertiary">
                    Place search © OpenStreetMap contributors (ODbL), via Nominatim.
                </p>
            )}
        </div>
    );
}
