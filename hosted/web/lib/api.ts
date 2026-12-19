import { SignJWT } from "jose";
import { cookies } from "next/headers";
import { API_URL, requireUser } from "./auth";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

/** A short-lived token the API trusts, signed with the shared secret. */
async function userToken(): Promise<string> {
  const user = await requireUser();
  const secret = new TextEncoder().encode(process.env.API_JWT_SECRET ?? "dev-secret-change-me");
  return new SignJWT({ name: user.name ?? null, gh: user.gh ?? null, purpose: "session" })
    .setProtectedHeader({ alg: "HS256" })
    .setSubject(user.email)
    .setExpirationTime("5m")
    .sign(secret);
}

/** Call the API as the signed-in user, in the org chosen in the org switcher. */
export async function api<T = unknown>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("authorization", `Bearer ${await userToken()}`);
  const org = cookies().get("prune_org")?.value;
  if (org) headers.set("x-org-id", org);
  if (init.body && !headers.has("content-type")) headers.set("content-type", "application/json");
  const res = await fetch(`${API_URL}${path}`, { ...init, headers, cache: "no-store" });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = ((await res.json()) as { detail?: string }).detail ?? detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, String(detail));
  }
  if (res.status === 204) return undefined as T;
  const type = res.headers.get("content-type") ?? "";
  return (type.includes("application/json") ? res.json() : res.text()) as Promise<T>;
}

/** Raw response (for PDF and HTML passthrough). */
export async function apiRaw(path: string): Promise<Response> {
  const headers = new Headers({ authorization: `Bearer ${await userToken()}` });
  const org = cookies().get("prune_org")?.value;
  if (org) headers.set("x-org-id", org);
  return fetch(`${API_URL}${path}`, { headers, cache: "no-store" });
}
