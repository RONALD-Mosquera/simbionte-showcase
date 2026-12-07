import type { Metadata, Viewport } from "next";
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

export const viewport: Viewport = {
  themeColor: "#0a0a0a",
  width: "device-width",
  initialScale: 1,
  maximumScale: 1,
  userScalable: false, // App-like feel
};

export const metadata: Metadata = {
  title: "Simbionte | CFO con IA",
  description: "SaaS Financiero para Restaurantes",
  manifest: "/manifest.json",
  appleWebApp: {
    capable: true,
    statusBarStyle: "black-translucent",
    title: "Simbionte",
  },
};

import { Suspense } from "react";
import { SuspenseLoader } from "@/components/common/SuspenseLoader";
import { BottomNav } from "@/components/layout/BottomNav";
import { Header } from "@/components/layout/Header";
import { Footer } from "@/components/layout/Footer";
import { BetaFeedbackWidget } from "@/components/common/BetaFeedbackWidget";
import { RouteGuard } from "@/components/layout/RouteGuard";
import { SimbionteChatSystem } from "@/components/chat/SimbionteChatSystem";
import { ToastProvider } from "@/components/providers/ToastProvider";
import { SessionProvider } from "@/components/providers/SessionProvider";

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="es" className="dark" suppressHydrationWarning>
      <body
        suppressHydrationWarning
        className={`${geistSans.variable} ${geistMono.variable} antialiased pb-20 bg-background text-foreground selection:bg-primary selection:text-white overflow-x-hidden w-full`}
      >
        <SessionProvider>
          <RouteGuard>
            <Header />
            {/* Contenedor principal usando CSS Grid para evitar colapsos de flexbox en móviles */}
            <main className="px-4 md:px-6 min-h-[80vh] w-full max-w-full overflow-x-hidden grid grid-cols-1 grid-rows-[1fr_auto]">
              <Suspense fallback={<SuspenseLoader />}>
                <div className="pb-8 min-h-0 min-w-0 w-full">
                  {children}
                </div>
              </Suspense>
              <Footer />
            </main>
            <BottomNav />
            <BetaFeedbackWidget />
          </RouteGuard>
          <SimbionteChatSystem />
          <ToastProvider />
        </SessionProvider>
      </body>
    </html>
  );
}
