import type { Metadata } from "next";
import Link from "next/link";
import { learnArticles } from "@/lib/content/learn";
import { Container } from "@/components/ui/container";
import { PageHeader } from "@/components/ui/page-header";

export const metadata: Metadata = { title: "Learn" };

export default function LearnPage() {
  return (
    <Container className="py-10">
      <PageHeader title="Learn" intro="Short guides for first-timers and experienced investors." />
      <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {learnArticles.map((a) => (
          <li key={a.slug}>
            <Link
              href={`/learn/${a.slug}`}
              style={{ background: a.gradient }}
              className="flex h-[210px] flex-col justify-end gap-1 rounded-3xl p-5 text-white transition-transform hover:-translate-y-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
            >
              <small className="text-[11px] font-semibold tracking-widest uppercase opacity-90">{a.minutes} min read</small>
              <b className="text-lg">{a.title}</b>
              <span className="text-[13px] leading-snug opacity-95">{a.blurb}</span>
            </Link>
          </li>
        ))}
        <li>
          <Link
            href="/learn/glossary"
            className="flex h-[210px] flex-col justify-end gap-1 rounded-3xl bg-surface p-5 transition-transform hover:-translate-y-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
          >
            <b className="text-lg">Crypto glossary</b>
            <span className="text-[13px] text-muted">Plain-language definitions of common terms.</span>
          </Link>
        </li>
      </ul>
    </Container>
  );
}
