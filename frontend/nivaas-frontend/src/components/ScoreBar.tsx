/** A 0–100 value as a thin bar. Purely visual: the number is always shown next to it. */
export function ScoreBar({ value, max = 100, label }: { value: number | null; max?: number; label: string }) {
    const width = value === null ? 0 : Math.max(0, Math.min(100, (value / max) * 100));
    return (
        <div
            className="h-1.5 w-full rounded-full bg-ink-overlay"
            role="img"
            aria-label={value === null ? `${label}: no data` : `${label}: ${value} of ${max}`}
        >
            <div className="h-1.5 rounded-full bg-signal-300/80" style={{ width: `${width}%` }} />
        </div>
    );
}
