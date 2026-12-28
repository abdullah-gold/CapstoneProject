import { Container } from "@/components/ui/container";

export default function Loading() {
  return (
    <Container className="py-9" aria-busy="true">
      <div className="mb-6 h-10 w-64 animate-pulse rounded-xl bg-surface" />
      <div className="grid gap-4 lg:grid-cols-[2fr_1fr]">
        <div className="h-44 animate-pulse rounded-card bg-surface" />
        <div className="h-44 animate-pulse rounded-card bg-surface" />
      </div>
      <div className="mt-4 h-72 animate-pulse rounded-card bg-surface" />
    </Container>
  );
}
