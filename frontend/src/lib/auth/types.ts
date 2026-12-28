import type { Result } from "@/lib/data";

export type User = { name: string; email: string };
export type AuthSuccess = { token: string; user: User };

/** Demo and live implement this. UI and actions only know this interface. */
export interface AuthProvider {
  login(email: string, password: string): Promise<Result<AuthSuccess>>;
  register(name: string, email: string, password: string): Promise<Result<AuthSuccess>>;
  getUser(token: string): Promise<User | null>;
}
