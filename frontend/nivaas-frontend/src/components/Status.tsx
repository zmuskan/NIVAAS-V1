import type { ReactNode } from "react";

import type { ApiError } from "@/lib/api";

export function Loading({ label }: { label: string }) {
    return (
        <div role="status" className="flex items-center gap-3 py-16 text-body-sm text-text-secondary">
            <span className="size-4 animate-spin rounded-full border-2 border-line-dark border-t-signal-300" />
            {label}
        </div>
    );
}

export function ErrorMessage({ error, onRetry }: { error: ApiError; onRetry?: () => void }) {
    return (
        <div role="alert" className="my-10 rounded border border-danger/40 bg-danger/10 p-5 text-body-sm">
            <p className="text-text-primary">{error.message}</p>
            {onRetry && (
                <button onClick={onRetry} className="mt-3 text-signal-300 underline-offset-4 hover:underline">
                    Try again
                </button>
            )}
        </div>
    );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
    return (
        <div className="my-10 rounded border border-line-dark p-8 text-center">
            <p className="text-body text-text-primary">{title}</p>
            {children && <div className="mt-2 text-body-sm text-text-secondary">{children}</div>}
        </div>
    );
}
