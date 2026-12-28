import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { getSession, getSessionToken } from "@/lib/auth/session";
import { first } from "@/lib/search-params";
import { getLive, platforms, type Platform } from "@/lib/live";
import { cn } from "@/lib/utils";
import { AddStreamForm } from "@/components/live/add-stream-form";
import { StreamCard } from "@/components/live/stream-card";
import { DemoBadge } from "@/components/demo-badge";
import { Container } from "@/components/ui/container";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState } from "@/components/ui/state";

export const metadata: Metadata = { title: "Live" };

type Props = { searchParams: Promise<{ p?: string | string[] }> };

const pill =
  "rounded-full px-4 py-2 text-sm font-semibold whitespace-nowrap focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary";

export default async function LivePage({ searchParams }: Props) {
  const user = await getSession();
  if (!user) redirect("/login?next=/live");
  const token = (await getSessionToken()) ?? "";

  const streams = await getLive().getStreams(token);
  const wanted = first((await searchParams).p);
  const platform = platforms.find((p) => p === wanted) as Platform | undefined;
  const visible = streams.status === "ok" ? streams.data.filter((s) => !platform || s.platform === platform) : [];

  return (
    <Container className="py-9">
      <PageHeader
        title="Live"
        badge={<DemoBadge />}
        intro="Follow crypto streams in one place. Live status and viewer counts come from the platforms through the backend. Links you add here have an unknown status in demo mode."
      />

      <nav aria-label="Filter by platform" className="mb-4 flex gap-2 overflow-x-auto pb-1 [scrollbar-width:none]">
        {[undefined, ...platforms].map((p) => (
          <Link
            key={p ?? "all"}
            href={p ? `/live?p=${p}` : "/live"}
            aria-current={p === platform ? "page" : undefined}
            className={cn(pill, p === platform ? "bg-inverse text-inverse-foreground" : "bg-surface hover:bg-border")}
          >
            {p ?? "All"}
          </Link>
        ))}
      </nav>

      <div className="grid gap-4 lg:grid-cols-[2fr_1fr]">
        <div>
          {streams.status === "error" ? (
            <ErrorState message={streams.message} />
          ) : visible.length === 0 ? (
            <EmptyState message="No streams for this platform yet. Add a link on the right." />
          ) : (
            <div className="grid gap-4 sm:grid-cols-2">
              {visible.map((s) => (
                <StreamCard key={s.id} stream={s} />
              ))}
            </div>
          )}
        </div>
        <AddStreamForm />
      </div>
    </Container>
  );
}
