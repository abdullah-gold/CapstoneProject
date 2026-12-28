import { Container } from "@/components/ui/container";

export default function Loading() {
  return (
    <Container className="py-10" aria-busy="true">
      <div className="mb-6 h-12 w-72 animate-pulse rounded-xl bg-surface" />
      <div className="h-80 animate-pulse rounded-card bg-surface" />
    </Container>
  );
}
