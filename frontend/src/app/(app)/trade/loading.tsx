import { Container } from "@/components/ui/container";

export default function Loading() {
  return (
    <Container className="py-9" aria-busy="true">
      <div className="mb-5 h-10 w-40 animate-pulse rounded-xl bg-surface" />
      <div className="grid gap-4 lg:grid-cols-[1.5fr_1fr]">
        <div className="h-96 animate-pulse rounded-card bg-surface" />
        <div className="h-96 animate-pulse rounded-card bg-surface" />
      </div>
    </Container>
  );
}
