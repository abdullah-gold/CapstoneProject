import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { getSession } from "@/lib/auth/session";
import { AssistantChat } from "@/components/assistant/chat";
import { DemoBadge } from "@/components/demo-badge";
import { Container } from "@/components/ui/container";
import { PageHeader } from "@/components/ui/page-header";

export const metadata: Metadata = { title: "AI Assistant" };

export default async function AssistantPage() {
  const user = await getSession();
  if (!user) redirect("/login?next=/assistant");

  return (
    <Container className="py-9">
      <PageHeader title="Vision Agent" badge={<DemoBadge />} />
      <AssistantChat />
    </Container>
  );
}
