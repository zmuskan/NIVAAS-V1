import avenue from "@/assets/photos/avenue-dusk.webp";
import courtyard from "@/assets/photos/courtyard-park-dusk.webp";
import metro from "@/assets/photos/metro-dusk.webp";
import towers from "@/assets/photos/residential-towers-dusk.webp";

/**
 * The four NIVAAS dusk scenes (first used in the pre-v2 frontend, b65e471): AI-generated
 * illustrations, not photographs (THIRD_PARTY_NOTICES.md). Pages that show one say so.
 * They set the atmosphere only: none of them shows a particular locality, so they are
 * decorative (empty alt, aria-hidden) and never sit next to a locality's data as if
 * they pictured it.
 */
export const PHOTOS = { avenue, courtyard, metro, towers } as const;
export type PhotoName = keyof typeof PHOTOS;

/**
 * An illustrated band behind the top of a page. It fades into the ink surface, so
 * the header and title read over the image while tables, cards and maps below
 * keep their solid background.
 */
export function PhotoBackdrop({ photo }: { photo: PhotoName }) {
    return (
        <div
            aria-hidden
            data-testid="photo-backdrop"
            className="pointer-events-none absolute inset-x-0 top-0 -z-10 h-[22rem] overflow-hidden sm:h-[28rem]"
        >
            <img
                src={PHOTOS[photo]}
                alt=""
                decoding="async"
                className="h-full w-full object-cover object-[center_60%]"
            />
            {/* Darken toward the left, where the title sits, and fade fully into ink at the bottom. */}
            <div className="absolute inset-0 bg-gradient-to-r from-ink/75 via-ink/35 to-transparent" />
            <div className="absolute inset-0 bg-gradient-to-b from-ink/25 via-ink/55 to-ink" />
            {/* The survey grid fades out with the image, so the band has no hard lower edge. */}
            <div className="bg-grid-signature absolute inset-0 opacity-60 [mask-image:linear-gradient(to_bottom,black_40%,transparent)]" />
        </div>
    );
}
