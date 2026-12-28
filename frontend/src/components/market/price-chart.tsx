"use client";

import dynamic from "next/dynamic";

export const PriceChartPreview = dynamic(
  () => import("./price-chart-preview").then((m) => m.PriceChartPreview),
  { ssr: false, loading: () => <div className="h-64 w-full" aria-hidden="true" /> },
);
