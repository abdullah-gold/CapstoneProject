import type { Metadata } from "next";
import { repoUrl } from "@/lib/content/pages";
import { Container } from "@/components/ui/container";
import { PageHeader } from "@/components/ui/page-header";

export const metadata: Metadata = { title: "Contact us" };

export default function ContactPage() {
  return (
    <Container className="py-10">
      <PageHeader title="Contact us" intro="This is a research project, so the best way to reach us is through the project page." />
      <p className="max-w-2xl text-muted">
        Open an issue or start a discussion on{" "}
        <a href={repoUrl} target="_blank" rel="noopener noreferrer" className="font-semibold text-primary hover:underline">
          GitHub
        </a>
        . Please do not post passwords, recovery phrases or personal financial details.
      </p>
    </Container>
  );
}
