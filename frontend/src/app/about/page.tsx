import type { Metadata } from "next";
import { ContentPage } from "@/components/content/content-page";
import { about, repoUrl } from "@/lib/content/pages";

export const metadata: Metadata = { title: "About" };

export default function AboutPage() {
  return (
    <ContentPage content={about}>
      <a href={repoUrl} target="_blank" rel="noopener noreferrer" className="inline-block font-semibold text-primary hover:underline">
        View the project on GitHub
      </a>
    </ContentPage>
  );
}
