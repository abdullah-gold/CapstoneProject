import type { Metadata } from "next";
import Link from "next/link";
import { plans } from "@/lib/content/pages";
import { buttonVariants } from "@/components/ui/button";
import { Container } from "@/components/ui/container";
import { PageHeader } from "@/components/ui/page-header";

export const metadata: Metadata = { title: "Pricing" };

export default function PricingPage() {
  return (
    <Container className="py-10">
      <PageHeader title="Pricing and fees" intro="This is a research demo. No payments are taken." />
      <div className="grid max-w-4xl gap-4 md:grid-cols-2">
        {plans.map((p) => (
          <section key={p.name} aria-labelledby={p.name.replace(/\W+/g, "-")} className="rounded-card bg-surface p-6">
            <h2 id={p.name.replace(/\W+/g, "-")} className="text-xl font-semibold">{p.name}</h2>
            <p className="mt-1 text-3xl font-bold">{p.price}</p>
            <p className="text-sm text-muted">{p.note}</p>
            <ul className="my-5 list-disc space-y-1.5 pl-5">
              {p.features.map((f) => (
                <li key={f}>{f}</li>
              ))}
            </ul>
            <Link href="/signup" className={buttonVariants({ variant: p.name === "Research" ? "primary" : "secondary" })}>
              {p.name === "Research" ? "Get started" : "Join the waitlist"}
            </Link>
          </section>
        ))}
      </div>
    </Container>
  );
}
