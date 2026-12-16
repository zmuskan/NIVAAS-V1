/**
 * Runtime checks for API responses. A response that does not match the
 * contract is rejected with a clear error instead of being rendered as if it
 * were valid (a missing number must never show up as a blank or a zero).
 *
 * Each validator is typed against the TypeScript type it checks (see api.ts),
 * so the compiler catches a validator that falls out of step with its type.
 * Object validators check the listed keys and keep any others unchanged: the
 * NivBot conversation state is echoed back to the server as received.
 */

export class ContractError extends Error {
    constructor(path: string, expected: string) {
        super(`${path || "response"}: expected ${expected}`);
        this.name = "ContractError";
    }
}

export type Validator<T> = (value: unknown, path?: string) => T;

export const str: Validator<string> = (v, path = "") => {
    if (typeof v !== "string") throw new ContractError(path, "a string");
    return v;
};

export const num: Validator<number> = (v, path = "") => {
    if (typeof v !== "number" || !Number.isFinite(v)) throw new ContractError(path, "a number");
    return v;
};

export const bool: Validator<boolean> = (v, path = "") => {
    if (typeof v !== "boolean") throw new ContractError(path, "a boolean");
    return v;
};

export const any: Validator<unknown> = (v) => v;

export function nullable<T>(inner: Validator<T>): Validator<T | null> {
    return (v, path = "") => (v === null ? null : inner(v, path));
}

/** A key the server may omit (older responses); undefined when absent. */
export function optional<T>(inner: Validator<T>): Validator<T | undefined> {
    return (v, path = "") => (v === undefined ? undefined : inner(v, path));
}

export function oneOf<const T extends string>(...values: T[]): Validator<T> {
    return (v, path = "") => {
        if (typeof v !== "string" || !(values as string[]).includes(v)) {
            throw new ContractError(path, `one of ${values.join(", ")}`);
        }
        return v as T;
    };
}

export function arr<T>(item: Validator<T>): Validator<T[]> {
    return (v, path = "") => {
        if (!Array.isArray(v)) throw new ContractError(path, "a list");
        return v.map((x, i) => item(x, `${path}[${i}]`));
    };
}

export function record<T>(item: Validator<T>): Validator<Record<string, T>> {
    return (v, path = "") => {
        if (typeof v !== "object" || v === null || Array.isArray(v)) throw new ContractError(path, "an object");
        return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, item(x, `${path}.${k}`)]));
    };
}

type Shape = Record<string, Validator<unknown>>;
type Parsed<S extends Shape> = { [K in keyof S]: ReturnType<S[K]> };

export function obj<S extends Shape>(shape: S): Validator<Parsed<S>> {
    return (v, path = "") => {
        if (typeof v !== "object" || v === null || Array.isArray(v)) throw new ContractError(path, "an object");
        const input = v as Record<string, unknown>;
        const out: Record<string, unknown> = { ...input };
        for (const [key, check] of Object.entries(shape)) {
            out[key] = check(input[key], path ? `${path}.${key}` : key);
        }
        return out as Parsed<S>;
    };
}
