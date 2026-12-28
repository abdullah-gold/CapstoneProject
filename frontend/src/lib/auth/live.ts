import { headers } from "next/headers";
import { apiBaseUrl } from "@/lib/config";
import type { Result } from "@/lib/data";
import type { AuthProvider, AuthSuccess, User } from "./types";

// Paths are a proposal for the FastAPI contract (backend phase B1). Change them here only.
const PATHS = { login: "/v1/auth/login", register: "/v1/auth/register", me: "/v1/auth/me" } as const;

type TokenResponse = { access_token: string; user: User };

// The backend limits sign-in attempts per visitor. It only sees this server, so the visitor's
// address is forwarded. Run the API with --proxy-headers and --forwarded-allow-ips for this server.
async function forwardedFor(): Promise<Record<string, string>> {
  const ip = (await headers()).get("x-forwarded-for")?.split(",")[0]?.trim();
  return ip ? { "X-Forwarded-For": ip } : {};
}

async function post(path: string, body: unknown, errors: Record<number, string>): Promise<Result<AuthSuccess>> {
  if (!apiBaseUrl) return { status: "error", message: "The sign-in service is not configured." };
  try {
    const res = await fetch(`${apiBaseUrl}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(await forwardedFor()) },
      body: JSON.stringify(body),
      cache: "no-store",
    });
    if (!res.ok) {
      return { status: "error", message: errors[res.status] ?? "Something went wrong. Please try again." };
    }
    const json = (await res.json()) as TokenResponse;
    return { status: "ok", data: { token: json.access_token, user: json.user } };
  } catch {
    return { status: "error", message: "Could not reach the sign-in service. Please try again." };
  }
}

export const liveAuth: AuthProvider = {
  login: (email, password) =>
    post(PATHS.login, { email, password }, { 401: "Email or password is incorrect.", 429: "Too many attempts. Please wait and try again." }),
  register: (name, email, password) =>
    post(PATHS.register, { name, email, password }, { 409: "An account with this email already exists.", 429: "Too many attempts. Please wait and try again." }),
  async getUser(token) {
    if (!apiBaseUrl) return null;
    try {
      const res = await fetch(`${apiBaseUrl}${PATHS.me}`, {
        headers: { Authorization: `Bearer ${token}` },
        cache: "no-store",
      });
      if (!res.ok) return null;
      const u = (await res.json()) as User;
      return { name: u.name, email: u.email };
    } catch {
      return null;
    }
  },
};
