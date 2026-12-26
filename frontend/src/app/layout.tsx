import type { Metadata } from "next";
import { Inter, JetBrains_Mono } from "next/font/google";
import "./globals.css";
import { Providers } from "@/components/providers";

const inter = Inter({ subsets: ["latin"], variable: "--font-inter" });
const mono = JetBrains_Mono({ subsets: ["latin"], variable: "--font-mono" });

export const metadata: Metadata = {
  title: "EdgeLedger — AI Trading Journal & Quantitative Analytics",
  description:
    "Precision multi-asset trading journal, execution reconstruction, historical replay, backtesting simulator, and AI performance analytics.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark" suppressHydrationWarning>
      <body className={`${inter.variable} ${mono.variable} font-sans min-h-screen bg-canvas text-foreground`}>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
