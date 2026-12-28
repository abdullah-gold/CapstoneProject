import type { Metadata } from "next";
import { ContentPage } from "@/components/content/content-page";
import { legal } from "@/lib/content/pages";

export const metadata: Metadata = { title: "Legal and privacy" };

export default function LegalPage() {
  return <ContentPage content={legal} />;
}
