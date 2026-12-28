import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { learnArticles } from "@/lib/content/learn";
import { CryptoLogoStrip } from "@/components/market/crypto-logo-strip";
import { buttonVariants } from "@/components/ui/button";
import { Container } from "@/components/ui/container";

type Props = { params: Promise<{ slug: string }> };

export function generateStaticParams() {
  return learnArticles.map((a) => ({ slug: a.slug }));
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { slug } = await params;
  const article = learnArticles.find((a) => a.slug === slug);
  return { title: article ? article.title : "Guide not found" };
}

export default async function ArticlePage({ params }: Props) {
  const { slug } = await params;
  const article = learnArticles.find((a) => a.slug === slug);
  if (!article) return notFound();

  return (
    <Container className="max-w-3xl py-10">
      <Link href="/learn" className="text-sm font-semibold text-primary hover:underline">
        ← All guides
      </Link>
      <article className="mt-4">
        <CryptoLogoStrip symbols={["BTC", "ETH", "USDT"]} className="mb-3" />
        <p className="text-xs tracking-wider text-muted uppercase">{article.minutes} min read</p>
        <h1 className="mt-2 text-[clamp(1.75rem,4vw,2.75rem)] leading-[1.1] font-medium tracking-tight">{article.title}</h1>
        <p className="mt-6 text-lg leading-relaxed">{article.body}</p>
      </article>
      <div className="mt-10">
        <Link href="/markets" className={buttonVariants({ variant: "inverse" })}>Explore markets</Link>
      </div>
    </Container>
  );
}
