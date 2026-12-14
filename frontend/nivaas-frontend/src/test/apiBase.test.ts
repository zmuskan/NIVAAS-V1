import { describe, expect, it } from "vitest";
import { apiBaseProblem } from "../../apiBaseCheck";

describe("apiBaseProblem (production build check of VITE_API_BASE_URL)", () => {
    it("accepts the public backend URL", () => {
        expect(apiBaseProblem("https://nivaas-backend.onrender.com")).toBeNull();
        expect(apiBaseProblem("https://nivaas-backend.onrender.com/")).toBeNull();
    });

    it("rejects a missing value, which would compile the localhost fallback", () => {
        expect(apiBaseProblem(undefined)).toMatch(/not set/);
        expect(apiBaseProblem("  ")).toMatch(/not set/);
    });

    it.each(["http://localhost:8000", "http://127.0.0.1:8000", "http://0.0.0.0:8000", "http://[::1]:8000",
        "http://api.localhost"])("rejects loopback %s", (url) => {
        expect(apiBaseProblem(url)).toMatch(/points at this machine/);
    });

    it("rejects values that are not http(s) URLs", () => {
        expect(apiBaseProblem("nivaas-backend.onrender.com")).toMatch(/not a valid URL/);
        expect(apiBaseProblem("ftp://example.com")).toMatch(/http\(s\)/);
    });
});
