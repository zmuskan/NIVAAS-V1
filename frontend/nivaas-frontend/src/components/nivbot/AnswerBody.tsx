import { Fragment, useState } from "react";

import type { NivBotEvidence } from "@/lib/api";
import { sourceLabel } from "@/lib/format";

const MARKER = /(\[(?:E|K)\d+\])/g;

function Inline({ text, order }: { text: string; order: Map<string, number> }) {
    return (
        <>
            {text.split(MARKER).map((part, i) => {
                const id = part.match(/^\[((?:E|K)\d+)\]$/)?.[1];
                if (!id) return <Fragment key={i}>{part}</Fragment>;
                const n = order.get(id);
                return n ? (
                    <sup key={i} className="ml-0.5 font-mono text-[0.65rem] text-signal-300">
                        {n}
                    </sup>
                ) : null;
            })}
        </>
    );
}

/** Answer text: paragraphs, "- " bullets and citation markers as numbered superscripts. */
export function AnswerBody({ text, citations }: { text: string; citations: NivBotEvidence[] }) {
    const order = new Map(citations.map((c, i) => [c.id, i + 1]));
    const blocks: { list: boolean; lines: string[] }[] = [];
    for (const raw of text.split("\n")) {
        const line = raw.trim();
        if (!line) continue;
        const bullet = /^[-•]\s+/.test(line);
        const content = line.replace(/^[-•]\s+/, "");
        const last = blocks[blocks.length - 1];
        if (bullet && last?.list) last.lines.push(content);
        else blocks.push({ list: bullet, lines: [content] });
    }
    return (
        <div className="space-y-2">
            {blocks.map((b, i) =>
                b.list ? (
                    <ul key={i} className="list-disc space-y-1 pl-4">
                        {b.lines.map((l, j) => (
                            <li key={j}>
                                <Inline text={l} order={order} />
                            </li>
                        ))}
                    </ul>
                ) : (
                    <p key={i}>
                        <Inline text={b.lines[0] ?? ""} order={order} />
                    </p>
                ),
            )}
        </div>
    );
}

export function Sources({ citations }: { citations: NivBotEvidence[] }) {
    const [open, setOpen] = useState(false);
    if (!citations.length) return null;
    return (
        <div className="mt-3 border-t border-line-dark pt-2">
            <button
                onClick={() => setOpen((o) => !o)}
                aria-expanded={open}
                className="text-caption font-normal text-text-tertiary hover:text-text-primary"
            >
                {open ? "Hide sources" : `Sources (${citations.length})`}
            </button>
            {open && (
                <ol className="mt-2 space-y-1.5 text-caption font-normal text-text-secondary">
                    {citations.map((c, i) => (
                        <li key={c.id} className="flex gap-2">
                            <span className="w-4 shrink-0 text-right font-mono text-signal-300">{i + 1}</span>
                            <span>
                                {c.kind === "knowledge" ? (
                                    c.label.replace(/\s*\([^)]*#[^)]*\)$/, "")
                                ) : (
                                    <>
                                        {c.locality && <span className="text-text-primary">{c.locality}: </span>}
                                        {c.label}, {c.display}
                                    </>
                                )}
                                <span className="block text-text-tertiary">
                                    {sourceLabel(c)}
                                    {c.as_of ? `, as of ${c.as_of}` : ""}
                                </span>
                            </span>
                        </li>
                    ))}
                </ol>
            )}
        </div>
    );
}
