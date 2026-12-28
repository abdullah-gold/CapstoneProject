import type { AuthProvider, User } from "./types";

// DEMO ONLY. Any email works, nothing is stored, and the token is not signed.
// Live mode never uses this file.
const PREFIX = "demo.";

function nameFromEmail(email: string) {
  const local = email.split("@")[0] ?? "";
  const clean = local.replace(/[._-]+/g, " ").trim();
  return clean ? clean.replace(/\b\w/g, (c) => c.toUpperCase()) : "Trader";
}

function makeToken(user: User) {
  return PREFIX + Buffer.from(JSON.stringify(user)).toString("base64url");
}

export const demoAuth: AuthProvider = {
  async login(email) {
    const user = { name: nameFromEmail(email), email };
    return { status: "ok", data: { token: makeToken(user), user } };
  },
  async register(name, email) {
    const user = { name: name.trim() || nameFromEmail(email), email };
    return { status: "ok", data: { token: makeToken(user), user } };
  },
  async getUser(token) {
    if (!token.startsWith(PREFIX)) return null;
    try {
      const parsed = JSON.parse(Buffer.from(token.slice(PREFIX.length), "base64url").toString("utf8"));
      if (typeof parsed?.name === "string" && typeof parsed?.email === "string") {
        return { name: parsed.name, email: parsed.email };
      }
      return null;
    } catch {
      return null;
    }
  },
};
