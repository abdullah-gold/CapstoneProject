import { Container } from "@/components/ui/container";

export default function Loading() {
  return (
    <Container className="py-10" aria-busy="true">
      <div className="mb-6 h-10 w-48 animate-pulse rounded-xl bg-surface" />
      <div className="space-y-3">
        {Array.from({ length: 8 }, (_, i) => (
          <div key={i} className="h-14 animate-pulse rounded-xl bg-surface" />
        ))}
      </div>
    </Container>
  );
}
