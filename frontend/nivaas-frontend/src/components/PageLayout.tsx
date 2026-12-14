import type { ReactNode } from "react";

import { SiteHeader } from "@/components/SiteHeader";

export function PageLayout({ children, aside }: { children: ReactNode; aside?: ReactNode }) {
    return (
        <div className="flex min-h-screen flex-col bg-ink text-text-primary">
            <SiteHeader />
            <main className="mx-auto w-full max-w-6xl flex-1 px-5 pb-24 pt-10">{children}</main>
            <footer className="border-t border-line-dark">
                {/* Bottom padding keeps the fixed "Ask NivBot" button clear of this text. */}
                <div className="mx-auto max-w-6xl px-5 pb-20 pt-6 text-caption font-normal text-text-tertiary">
                    Rent and listing figures come from the NIVAAS listing sample. Amenity counts and
                    distances use OpenStreetMap data © OpenStreetMap contributors (ODbL); they cover
                    what has been mapped, not every real-world amenity.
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
