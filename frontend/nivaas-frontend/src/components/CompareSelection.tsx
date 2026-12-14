import { Link } from "react-router-dom";

import { comparePath } from "@/lib/format";
import type { CompareSelection } from "@/lib/useCompareSelection";

export function CompareBar({ selection }: { selection: CompareSelection }) {
    if (selection.names.length === 0) return null;
    return (
        <div className="fixed inset-x-3 bottom-3 z-30 mr-28 flex flex-wrap items-center gap-3 rounded border border-line-dark bg-ink-overlay px-4 py-3 shadow-floating sm:inset-x-auto sm:left-5">
            <span className="text-body-sm text-text-secondary">
                {selection.names.length === 1 ? "Select one more to compare:" : "Compare:"}
            </span>
            {selection.names.map((n) => (
                <button
                    key={n}
                    onClick={() => selection.toggle(n)}
                    className="rounded-sm border border-line-dark px-2 py-0.5 text-body-sm text-text-primary hover:border-danger"
                    aria-label={`Remove ${n} from comparison`}
                >
                    {n} <span aria-hidden>×</span>
                </button>
            ))}
            {selection.names.length >= 2 && (
                <Link to={comparePath(selection.names)} className="btn-primary px-4 py-1.5">
                    Compare {selection.names.length}
                </Link>
            )}
            <button onClick={selection.clear} className="text-body-sm text-text-tertiary hover:text-text-primary">
                Clear
            </button>
        </div>
    );
}
