import { useRef, type ReactNode } from "react";
import { motion, useReducedMotion, useScroll, useTransform } from "framer-motion";

import { AI_IMAGE } from "@/lib/photos";

export const EASE = [0.22, 1, 0.36, 1] as const;

/**
 * A full-screen chapter of the journey, restored from the original
 * components/nivaas/Journey.tsx (b65e471): an image with a slow parallax and
 * scale, a darkening veil, an ember glow from below and the prompt floating over
 * it. With reduced motion the image and prompt are static.
 */
export function Chapter({ id, image, children, label }: { id: string; image: string; children: ReactNode; label: string }) {
    const ref = useRef<HTMLElement>(null);
    const reduce = useReducedMotion();
    const { scrollYProgress } = useScroll({ target: ref, offset: ["start end", "end start"] });
    const y = useTransform(scrollYProgress, [0, 1], ["-8%", "8%"]);
    const scale = useTransform(scrollYProgress, [0, 0.5, 1], [1.14, 1.04, 1.14]);
    const contentY = useTransform(scrollYProgress, [0, 1], ["6%", "-6%"]);
    const opacity = useTransform(scrollYProgress, [0, 0.18, 0.82, 1], [0, 1, 1, 0]);

    return (
        <section
            id={id}
            ref={ref}
            aria-label={label}
            className="relative flex min-h-screen w-full scroll-mt-0 items-center overflow-hidden"
        >
            <motion.div style={reduce ? {} : { y, scale }} className="absolute inset-[-10%]">
                <img src={image} alt="" aria-hidden decoding="async" className="h-full w-full object-cover" />
            </motion.div>
            <div className="veil absolute inset-0" />
            <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_50%_110%,rgba(201,162,75,0.22),transparent_65%)]" />
            <motion.div
                style={reduce ? {} : { y: contentY, opacity }}
                className="relative z-10 mx-auto w-full max-w-3xl px-6 py-28"
            >
                {children}
            </motion.div>
            <ImageCaption />
        </section>
    );
}

/** Says what the full-screen image is; the image itself stays decorative. */
export function ImageCaption() {
    return <span className="absolute bottom-3 left-5 z-10 text-[0.65rem] text-white/80">{AI_IMAGE}</span>;
}

export function Prompt({ step, eyebrow, title, caption }: { step: string; eyebrow: string; title: string; caption?: string }) {
    return (
        <div>
            <div className="flex items-center gap-4">
                <span className="track-wide text-[0.6rem] text-brass-300">{step}</span>
                <span aria-hidden className="h-px w-14 bg-brass-300/50" />
                <span className="track-wide text-[0.6rem] text-text-secondary">{eyebrow}</span>
            </div>
            <h2 className="mt-6 text-4xl leading-[1.05] text-text-primary sm:text-6xl">{title}</h2>
            {caption && <p className="mt-5 max-w-xl text-body-sm font-light text-text-secondary sm:text-body">{caption}</p>}
        </div>
    );
}
