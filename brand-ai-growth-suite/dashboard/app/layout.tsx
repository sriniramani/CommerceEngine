import type { Metadata } from "next";
import type { ReactNode } from "react";
import { Nav } from "@/components/nav";
import "./globals.css";

export const metadata: Metadata = { title: "Growth suite", robots: { index: false } };

export default function Layout({ children }: { children: ReactNode }) {
  return <html lang="en"><body className="min-h-dvh font-sans"><Nav />{children}</body></html>;
}
