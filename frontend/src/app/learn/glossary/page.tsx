import type { Metadata } from "next";
import { glossary } from "@/lib/content/glossary";
import { Container } from "@/components/ui/container";
import { PageHeader } from "@/components/ui/page-header";

export const metadata: Metadata = { title: "Crypto glossary" };

export default function GlossaryPage() {
  return (
    <Container className="py-10">
      <PageHeader title="Crypto glossary" intro="Plain-language definitions of common terms." />
      <dl className="max-w-3xl divide-y divide-border">
        {glossary.map((g) => (
          <div key={g.term} className="py-4">
            <dt className="font-semibold">{g.term}</dt>
            <dd className="mt-1 text-muted">{g.definition}</dd>
          </div>
        ))}
      </dl>
    </Container>
  );
}
