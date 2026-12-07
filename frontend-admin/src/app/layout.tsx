import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Simbionte Admin — Panel Operativo",
  description: "Consola interna de administración, alta Beta Fundadores y telemetría IA de Simbionte.",
  robots: {
    index: false,
    follow: false,
  },
};

import AuthGuard from "@/components/AuthGuard";
import { AdminToastHost } from "@/components/AdminToastHost";

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="es">
      <body
        className={`${geistSans.variable} ${geistMono.variable} antialiased`}
      >
        <AuthGuard>
          {children}
        </AuthGuard>
        <AdminToastHost />
      </body>
    </html>
  );
}
