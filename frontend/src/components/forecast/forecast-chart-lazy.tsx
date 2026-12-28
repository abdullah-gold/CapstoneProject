"use client";

import dynamic from "next/dynamic";

export const ForecastChart = dynamic(() => import("./forecast-chart").then((m) => m.ForecastChart), {
  ssr: false,
  loading: () => <div className="h-72 w-full" aria-hidden="true" />,
});
