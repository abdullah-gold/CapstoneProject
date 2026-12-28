import type { Metadata } from "next";
import { dataMode } from "@/lib/config";
import { getProvider } from "@/lib/data";
import { Container } from "@/components/ui/container";
import { PageHeader } from "@/components/ui/page-header";

export const metadata: Metadata = { title: "Status" };

export default async function StatusPage() {
  const overview = await getProvider().getOverview();
  const demo = dataMode === "demo";
  const rows = [
    { name: "Website", state: "Operational", ok: true },
    {
      name: demo ? "Market data (simulated)" : "Market data service",
      state: demo ? "Demo mode" : overview.status === "ok" ? "Operational" : "Unavailable",
      ok: demo || overview.status === "ok",
    },
  ];
  return (
    <Container className="py-10">
      <PageHeader title="Status" intro="Current state of CryptoVerse services." />
      <ul className="max-w-xl divide-y divide-border rounded-card bg-surface">
        {rows.map((r) => (
          <li key={r.name} className="flex items-center justify-between gap-4 px-5 py-4">
            <span className="font-semibold">{r.name}</span>
            <span className={r.ok ? "text-up" : "text-down"}>
              <span aria-hidden="true">{r.ok ? "✓ " : "! "}</span>
              {r.state}
            </span>
          </li>
        ))}
      </ul>
    </Container>
  );
}
