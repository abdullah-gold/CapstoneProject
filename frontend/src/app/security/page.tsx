import type { Metadata } from "next";
import { ContentPage } from "@/components/content/content-page";
import { security } from "@/lib/content/pages";

export const metadata: Metadata = { title: "Security" };

export default function SecurityPage() {
  return <ContentPage content={security} />;
}
