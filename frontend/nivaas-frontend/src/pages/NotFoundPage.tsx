import { Link } from "react-router-dom";

import { PageLayout, PageTitle } from "@/components/PageLayout";

export default function NotFoundPage({ what = "page" }: { what?: "page" | "locality" }) {
    return (
        <PageLayout photo="avenue">
            <PageTitle title={what === "locality" ? "Locality not found" : "Page not found"}>
                {what === "locality"
                    ? "NIVAAS has no scored locality by that name."
                    : "This address does not match any page."}
            </PageTitle>
            <Link to="/explore" className="btn-secondary mt-8 inline-block">
                Browse localities
            </Link>
        </PageLayout>
    );
}
