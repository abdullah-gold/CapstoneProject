import type { Metadata } from "next";
import Link from "next/link";
import { getProvider } from "@/lib/data";
import { StoryList } from "@/components/market/story-list";
import { DemoBadge } from "@/components/demo-badge";
import { Container } from "@/components/ui/container";
import { PageHeader } from "@/components/ui/page-header";
import { ErrorState } from "@/components/ui/state";

export const metadata: Metadata = { title: "News" };

export default async function NewsPage() {
  const stories = await getProvider().getStories();
  return (
    <Container className="py-10">
      <PageHeader title="News and sentiment" intro="Top stories with a sentiment label for each." badge={<DemoBadge />} />
      <div className="max-w-3xl">
        {stories.status === "ok" ? <StoryList stories={stories.data} /> : <ErrorState message={stories.message} />}
        <p className="mt-6 text-sm text-muted">
          Sentiment is weighted by source credibility. See{" "}
          <Link href="/research" className="font-semibold text-primary hover:underline">how it works</Link>.
        </p>
      </div>
    </Container>
  );
}
