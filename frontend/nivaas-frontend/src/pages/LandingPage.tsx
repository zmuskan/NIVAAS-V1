import { useEffect, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { Link } from "react-router-dom";

import { PHOTOS } from "@/components/PhotoBackdrop";
import { SiteHeader } from "@/components/SiteHeader";
import { AI_IMAGE } from "@/lib/photos";
import { RENT_DATE } from "@/lib/rentData";

/** How long the original "NIVAAS / Find where you belong" title card shows before the hero. */
export const INTRO_MS = 2000;

/**
 * The original NIVAAS landing: the dusk video, a brief title card, then the
 * five-question promise and "Begin Journey". Motion is deliberately atmospheric:
 * it should make the existing scene feel alive without competing with the product.
 */
export default function LandingPage() {
    const reduce = useReducedMotion();
    const [intro, setIntro] = useState(!reduce);

    useEffect(() => {
        if (!intro) return;
        const t = setTimeout(() => setIntro(false), INTRO_MS);
        return () => clearTimeout(t);
    }, [intro]);

    const line = {
        hidden: { opacity: 0, y: reduce ? 0 : 16 },
        visible: { opacity: 1, y: 0 },
    };

    return (
        <div className="relative flex min-h-screen flex-col overflow-hidden bg-ink">
            {/* The still image is the first frame while the video loads and the fallback
                when reduced motion is enabled or playback is unavailable. */}
            <img
                src={PHOTOS.avenue}
                alt=""
                aria-hidden
                data-testid="hero-photo"
                className="hero-scene absolute inset-0 h-full w-full object-cover"
            />
            <video
                autoPlay
                muted
                loop
                playsInline
                preload="metadata"
                poster={PHOTOS.avenue}
                aria-hidden
                className="hero-scene hero-video absolute inset-0 h-full w-full object-cover motion-reduce:hidden"
            >
                <source src="/videos/hero-bg.mp4" type="video/mp4" />
            </video>

            {/* Soft cinematic light, fine texture and a barely-visible map grid.
                These are atmosphere only; the underlying Bengaluru footage stays clear. */}
            <div aria-hidden className="hero-light absolute inset-0" />
            <div aria-hidden className="hero-grain absolute inset-0" />
            <div aria-hidden className="hero-mapwash absolute inset-0" />
            <div className="veil absolute inset-0" />

            {/* Only with reduced motion, when the still image stands in for the video. */}
            <span className="absolute bottom-3 left-5 z-10 hidden text-[0.65rem] text-white/80 motion-reduce:block">
                {AI_IMAGE}
            </span>

            <div className="relative z-20">
                <SiteHeader />
            </div>

            <main className="relative z-10 flex flex-1 items-center justify-center px-6 py-20">
                <div className="mx-auto flex w-full max-w-[900px] flex-col items-center text-center">
                    <AnimatePresence mode="wait">
                        {intro ? (
                            <motion.div
                                key="intro"
                                initial={{ opacity: 0 }}
                                animate={{ opacity: 1 }}
                                exit={{ opacity: 0, y: reduce ? 0 : -8 }}
                                transition={{ duration: 0.8 }}
                            >
                                <p className="text-4xl font-light tracking-[0.06em] text-white md:text-5xl">NIVAAS</p>
                                <p className="mt-3 font-sans text-base font-light text-white/80 md:text-lg">
                                    Find where you belong
                                </p>
                            </motion.div>
                        ) : (
                            <motion.div
                                key="hero"
                                initial={reduce ? false : "hidden"}
                                animate="visible"
                                variants={{
                                    hidden: {},
                                    visible: {
                                        transition: { staggerChildren: reduce ? 0 : 0.16, delayChildren: 0.08 },
                                    },
                                }}
                            >
                                <h1 className="flex flex-col text-4xl leading-[1.05] text-white md:text-6xl">
                                    <motion.span variants={line}>Find where you belong.</motion.span>
                                    <motion.span variants={line}>Five questions.</motion.span>
                                    <motion.span variants={line} className="text-dusk-gradient">
                                        One neighbourhood that feels like home.
                                    </motion.span>
                                </h1>
                                <motion.p
                                    variants={line}
                                    transition={{ duration: 0.7, ease: "easeOut" }}
                                    className="mt-6 font-sans text-base font-light text-white/75 md:text-lg"
                                >
                                    Grounded in historical Bengaluru rental listings ({RENT_DATE}) and mapped neighbourhood data.
                                </motion.p>
                                <motion.div
                                    variants={line}
                                    transition={{ duration: 0.7, ease: "easeOut" }}
                                    className="mt-10 flex flex-wrap items-center justify-center gap-4"
                                >
                                    <Link
                                        to="/find"
                                        className="hero-cta rounded-full border border-white/25 bg-black/40 px-10 py-4 text-white backdrop-blur-md transition-all hover:border-white/45 hover:bg-black/60"
                                    >
                                        Begin Journey
                                    </Link>
                                    <Link to="/explore" className="text-body-sm text-white/75 underline-offset-4 transition-colors hover:text-white hover:underline">
                                        or explore every neighbourhood
                                    </Link>
                                </motion.div>
                            </motion.div>
                        )}
                    </AnimatePresence>
                </div>
            </main>
        </div>
    );
}
