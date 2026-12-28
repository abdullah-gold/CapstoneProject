import { redirect } from "next/navigation";
import { getSession } from "@/lib/auth/session";

// Defense in depth: proxy.ts redirects early, this layout re-checks on the server.
// Each protected page must still call getSession() itself.
export default async function AppLayout({ children }: { children: React.ReactNode }) {
  if (!(await getSession())) redirect("/login");
  return <>{children}</>;
}
