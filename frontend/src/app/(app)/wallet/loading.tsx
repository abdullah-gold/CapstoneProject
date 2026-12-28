import { Container } from "@/components/ui/container";

export default function Loading() {
  return (
    <Container className="py-9" aria-busy="true">
      <div className="mb-5 h-10 w-40 animate-pulse rounded-xl bg-surface" />
      <div className="h-32 animate-pulse rounded-card bg-surface" />
      <div className="mt-4 h-64 animate-pulse rounded-card bg-surface" />
    </Container>
  );
}
