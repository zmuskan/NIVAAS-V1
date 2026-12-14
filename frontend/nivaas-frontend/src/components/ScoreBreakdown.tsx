import type { ScoreComponent } from "@/lib/api";
import { score } from "@/lib/format";

/**
 * The engine's own breakdown: points = input × weight for each term.
 * Nothing here is computed in the browser except the column sum, which is
 * shown so the reader can check it against the score.
 */
export function ScoreBreakdown({ components, total }: { components: ScoreComponent[]; total: number }) {
    if (!components.length) return null;
    const sum = components.reduce((acc, c) => acc + c.points, 0);
    return (
        <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-body-sm">
                <thead className="text-caption font-normal text-text-tertiary">
                    <tr>
                        <th className="py-1.5 pr-2 sm:pr-4 font-normal">Term</th>
                        <th className="py-1.5 pr-2 sm:pr-4 text-right font-normal">Input</th>
                        <th className="py-1.5 pr-2 sm:pr-4 text-right font-normal">Weight</th>
                        <th className="py-1.5 text-right font-normal">Points</th>
                    </tr>
                </thead>
                <tbody className="divide-y divide-line-dark">
                    {components.map((c) => (
                        <tr key={c.key}>
                            <td className="py-2 pr-2 sm:pr-4">
                                <span className="text-text-primary">{c.label}</span>
                                <span className="block text-caption font-normal text-text-tertiary">{c.detail}</span>
                            </td>
                            <td className="whitespace-nowrap py-2 pr-2 sm:pr-4 text-right font-mono text-text-secondary">{score(c.input)}</td>
                            <td className="whitespace-nowrap py-2 pr-2 sm:pr-4 text-right font-mono text-text-secondary">
                                {c.key === "work_area" ? "bonus" : `× ${c.weight}`}
                            </td>
                            <td className="py-2 text-right font-mono text-text-primary">{score(c.points)}</td>
                        </tr>
                    ))}
                </tbody>
                <tfoot>
                    <tr className="border-t border-line-dark">
                        <td colSpan={3} className="py-2 pr-2 text-text-secondary sm:pr-4">
                            Total{Math.abs(sum - total) > 0.1 ? " (rounded terms)" : ""}
                        </td>
                        <td className="py-2 text-right font-mono text-text-primary">{score(sum)}</td>
                    </tr>
                </tfoot>
            </table>
            {total > 100 && (
                <p className="mt-2 text-caption font-normal text-text-tertiary">
                    The match score is capped at 100. Localities that reach the cap are ordered by this total.
                </p>
            )}
        </div>
    );
}
