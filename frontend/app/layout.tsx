/**
 * app/layout.tsx — Root Layout
 *
 * This wraps EVERY page in the app. It's where we:
 * 1. Load the Inter font from Google Fonts
 * 2. Set HTML metadata (title, description) for SEO
 * 3. Apply the font to the entire <body>
 *
 * In Next.js App Router, layout.tsx files are "persistent" —
 * they don't re-render when you navigate between pages.
 * Only the {children} part changes.
 */
import type { Metadata } from "next";
import { Inter } from "next/font/google";
import "./globals.css";

// Load Inter font with Latin subset
// Next.js downloads this at build time — no runtime Google Fonts request
const inter = Inter({ subsets: ["latin"] });

export const metadata: Metadata = {
  title: "DentalQuest — Adaptive Dental Learning",
  description:
    "An AI-powered adaptive learning platform for dental radiology education, featuring knowledge tracing and personalised quizzes.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body className={inter.className}>{children}</body>
    </html>
  );
}
