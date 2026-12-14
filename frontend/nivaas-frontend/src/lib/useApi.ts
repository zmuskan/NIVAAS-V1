import { useCallback, useEffect, useState } from "react";

import { ApiError } from "@/lib/api";

type State<T> = { data: T | null; error: ApiError | null; loading: boolean };
export type ApiState<T> = State<T> & { retry: () => void };

/**
 * Runs `load` when `key` changes and cancels the previous request.
 * `key` must identify the request (e.g. the locality name), so a stale
 * response can never overwrite a newer one.
 */
export function useApi<T>(load: (signal: AbortSignal) => Promise<T>, key: string): ApiState<T> {
    const [state, setState] = useState<State<T>>({ data: null, error: null, loading: true });
    const [attempt, setAttempt] = useState(0);

    useEffect(() => {
        const controller = new AbortController();
        setState((s) => ({ data: s.data, error: null, loading: true }));
        load(controller.signal)
            .then((data) => {
                if (!controller.signal.aborted) setState({ data, error: null, loading: false });
            })
            .catch((error: unknown) => {
                if (controller.signal.aborted) return;
                const apiError = error instanceof ApiError ? error : new ApiError("Unexpected error.", null);
                setState({ data: null, error: apiError, loading: false });
            });
        return () => controller.abort();
        // `load` is intentionally keyed by `key`; callers pass inline closures.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [key, attempt]);

    const retry = useCallback(() => setAttempt((n) => n + 1), []);
    return { ...state, retry };
}
