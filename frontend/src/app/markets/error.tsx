"use client";

import { Button } from "@/components/ui/button";
import { Container } from "@/components/ui/container";

export default function MarketsError({ reset }: { error: Error; reset: () => void }) {
  return (
    <Container className="py-16">
      <h1 className="text-2xl font-semibold">Markets could not load</h1>
      <p className="mt-2 text-muted">Something went wrong. Please try again.</p>
      <Button className="mt-6" onClick={reset}>Try again</Button>
    </Container>
  );
}
