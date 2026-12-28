import type { ReactNode } from "react";

import { PhotoBackdrop, type PhotoName } from "@/components/PhotoBackdrop";
import { SiteHeader } from "@/components/SiteHeader";
import { AI_IMAGE } from "@/lib/photos";
import { RENT_HISTORICAL, RENT_SOURCE } from "@/lib/rentData";

export function PageLayout({
    children,
    aside,
    photo,
}: {
    children: ReactNode;
    aside?: ReactNode;
    /** AI-generated image behind the top of the page; omit for a plain ink page. */
    photo?: PhotoName;
}) {
    return (
        <div className="relative isolate flex min-h-screen flex-col bg-ink text-text-primary">
            {photo && <PhotoBackdrop photo={photo} />}
            <SiteHeader />
            <main className="mx-auto w-full max-w-6xl flex-1 px-5 pb-24 pt-10">{children}</main>
            <footer className="border-t border-line-dark">
                {/* Bottom padding keeps the fixed "Ask NivBot" button clear of this text. */}
                <div className="mx-auto max-w-6xl px-5 pb-20 pt-6 text-caption font-normal text-text-tertiary">
                    {RENT_HISTORICAL} {RENT_SOURCE} Amenity counts and
                    distances use OpenStreetMap data © OpenStreetMap contributors (ODbL); they cover
                    what has been mapped, not every real-world amenity.
                    {photo && ` Background image: ${AI_IMAGE}.`}
                </div>
            </footer>
            {aside}
        </div>
    );
}

export function PageTitle({ title, children }: { title: string; children?: ReactNode }) {
    return (
        <div className="max-w-3xl">
            <h1 className="text-display-sm text-text-primary sm:text-display-md">{title}</h1>
            {children && <div className="mt-3 text-body text-text-secondary">{children}</div>}
        </div>
    );
}
