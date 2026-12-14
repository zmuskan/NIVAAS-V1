import { Link, NavLink } from "react-router-dom";

const NAV = [
    { to: "/find", label: "Find" },
    { to: "/explore", label: "Explore" },
    { to: "/compare", label: "Compare" },
];

export function SiteHeader() {
    return (
        <header className="sticky top-0 z-40 border-b border-line-dark bg-ink/90 backdrop-blur">
            <div className="mx-auto flex h-14 max-w-6xl items-center justify-between gap-6 px-5">
                <Link to="/" className="font-display text-lg tracking-[0.08em] text-text-primary">
                    NIVAAS
                </Link>
                <nav aria-label="Main" className="flex items-center gap-1 text-body-sm">
                    {NAV.map((item) => (
                        <NavLink
                            key={item.to}
                            to={item.to}
                            className={({ isActive }) =>
                                `rounded-sm px-3 py-1.5 transition-colors ${
                                    isActive
                                        ? "bg-ink-overlay text-text-primary"
                                        : "text-text-secondary hover:text-text-primary"
                                }`
                            }
                        >
                            {item.label}
                        </NavLink>
                    ))}
                </nav>
            </div>
        </header>
    );
}
