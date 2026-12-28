import { Container } from "@/components/ui/container";

export default function Loading() {
  return (
    <Container className="py-9" aria-busy="true">
      <div className="mb-5 h-10 w-32 animate-pulse rounded-xl bg-surface" />
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="h-40 animate-pulse rounded-card bg-surface" />
        <div className="h-40 animate-pulse rounded-card bg-surface" />
      </div>
    </Container>
  );
}
