import type { Metadata } from "next";
import { ContentPage } from "@/components/content/content-page";
import { research } from "@/lib/content/pages";

export const metadata: Metadata = { title: "Research and methodology" };

export default function ResearchPage() {
  return <ContentPage content={research} />;
}
