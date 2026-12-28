import type { Metadata } from "next";
import { faq } from "@/lib/content/pages";
import { Container } from "@/components/ui/container";
import { PageHeader } from "@/components/ui/page-header";

export const metadata: Metadata = { title: "Help center" };

export default function HelpPage() {
  return (
    <Container className="py-10">
      <PageHeader title="Help center" intro="Quick answers to common questions." />
      <div className="max-w-3xl divide-y divide-border rounded-card bg-surface">
        {faq.map((f) => (
          <details key={f.q} className="group px-5 py-4">
            <summary className="cursor-pointer font-semibold marker:text-muted focus-visible:outline-2 focus-visible:outline-primary">
              {f.q}
            </summary>
            <p className="mt-2 text-muted">{f.a}</p>
          </details>
        ))}
      </div>
    </Container>
  );
}
