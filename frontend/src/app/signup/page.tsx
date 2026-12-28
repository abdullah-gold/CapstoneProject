import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { AuthCard } from "@/components/auth/auth-card";
import { SignupForm } from "@/components/auth/signup-form";
import { first, safeNext } from "@/lib/auth/redirect";
import { getSession } from "@/lib/auth/session";

export const metadata: Metadata = { title: "Create account" };

type Props = { searchParams: Promise<{ next?: string | string[]; email?: string | string[] }> };

export default async function SignupPage({ searchParams }: Props) {
  const sp = await searchParams;
  const next = safeNext(first(sp.next));
  if (await getSession()) redirect(next);

  return (
    <AuthCard
      title="Create your account"
      intro="Start exploring forecasts and sentiment."
      footer={
        <>
          Already have an account?{" "}
          <Link href={`/login?next=${encodeURIComponent(next)}`} className="font-semibold text-primary hover:underline">
            Sign in
          </Link>
        </>
      }
    >
      <SignupForm next={next} email={first(sp.email)} />
    </AuthCard>
  );
}
