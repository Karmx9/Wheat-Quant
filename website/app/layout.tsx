import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "WHEAT-QUANT | Institutional Wheat Futures System",
  description:
    "Production-grade alternative-data quant trading system for WEAT ETF — NDVI satellite, drought, COT positioning, and Google Trends signals.",
  openGraph: {
    title: "WHEAT-QUANT",
    description: "Institutional wheat futures quantitative trading system",
    type: "website",
  },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
      </head>
      <body className="antialiased">{children}</body>
    </html>
  );
}
