import { Link } from "react-router-dom";

import { PHOTOS } from "@/components/PhotoBackdrop";
import { SiteHeader } from "@/components/SiteHeader";

export default function LandingPage() {
    return (
        <div className="relative flex min-h-screen flex-col overflow-hidden bg-ink">
            {/* The photograph is the first frame while the video loads, and the whole hero
                when the video is hidden (reduced motion) or cannot play. */}
            <img
                src={PHOTOS.avenue}
                alt=""
                aria-hidden
                data-testid="hero-photo"
                className="absolute inset-0 h-full w-full object-cover"
            />
            <video
                autoPlay
                muted
                loop
                playsInline
                preload="metadata"
                poster={PHOTOS.avenue}
                aria-hidden
                className="absolute inset-0 h-full w-full object-cover motion-reduce:hidden"
            >
                <source src="/videos/hero-bg.mp4" type="video/mp4" />
            </video>
            <div className="absolute inset-0 bg-ink/70" />

            <div className="relative z-10">
                <SiteHeader />
            </div>

            <main className="relative z-10 mx-auto flex w-full max-w-6xl flex-1 flex-col justify-center px-5 py-20">
                <h1 className="max-w-3xl text-display-md text-text-primary sm:text-display-xl">
                    Find where you belong in Bengaluru.
                </h1>
                <p className="mt-6 max-w-2xl text-body-lg text-text-secondary">
                    Compare localities on rent, listings and mapped transport and amenities. Every recommendation shows
                    how its score was built, and NivBot answers questions from the same data, with sources.
                </p>
                <div className="mt-10 flex flex-wrap gap-3">
                    <Link to="/find" className="btn-primary px-6 py-3">
                        Find a locality
                    </Link>
                    <Link to="/explore" className="btn-secondary px-6 py-3">
                        Explore all localities
                    </Link>
                </div>
            </main>
        </div>
    );
}
