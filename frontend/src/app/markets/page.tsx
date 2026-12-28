import type { Metadata } from "next";
import { getSession } from "@/lib/auth/session";
import { getProvider } from "@/lib/data";
import { MarketsTable } from "@/components/market/markets-table";
import { Container } from "@/components/ui/container";
import { DemoBadge } from "@/components/demo-badge";
import { PageHeader } from "@/components/ui/page-header";
import { ErrorState } from "@/components/ui/state";

export const metadata: Metadata = { title: "Markets" };

export default async function MarketsPage() {
  const result = await getProvider().getAssets();
  const signedIn = Boolean(await getSession());

  return (
    <Container className="py-10">
      <PageHeader title="Markets" badge={<DemoBadge />} />
      {result.status === "ok" ? (
        <MarketsTable assets={result.data.filter((a) => a.category === "crypto")} signedIn={signedIn} />
      ) : (
        <ErrorState message={result.message} />
      )}
    </Container>
  );
}
