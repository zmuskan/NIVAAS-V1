import { useCallback, useEffect, useState } from "react";

export const MAX_COMPARE = 4;
const STORAGE_KEY = "nivaas.compare";

function read(): string[] {
    try {
        const value = JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? "[]");
        return Array.isArray(value) ? value.filter((v) => typeof v === "string").slice(0, MAX_COMPARE) : [];
    } catch {
        return [];
    }
}

export type CompareSelection = ReturnType<typeof useCompareSelection>;

/** Localities picked for comparison; kept for the browser tab so it survives navigation. */
export function useCompareSelection() {
    const [names, setNames] = useState<string[]>(read);

    useEffect(() => {
        sessionStorage.setItem(STORAGE_KEY, JSON.stringify(names));
    }, [names]);

    const toggle = useCallback((name: string) => {
        setNames((current) =>
            current.includes(name)
                ? current.filter((n) => n !== name)
                : current.length < MAX_COMPARE
                  ? [...current, name]
                  : current,
        );
    }, []);

    return {
        names,
        has: (name: string) => names.includes(name),
        full: names.length >= MAX_COMPARE,
        toggle,
        clear: () => setNames([]),
    };
}
