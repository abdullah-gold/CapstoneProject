import { Container } from "@/components/ui/container";

export default function Loading() {
  return (
    <Container className="py-9" aria-busy="true">
      <div className="mb-5 h-10 w-48 animate-pulse rounded-xl bg-surface" />
      <div className="h-[520px] animate-pulse rounded-card bg-surface" />
    </Container>
  );
}
