import { Suspense } from "react";
import { SuspenseLoader } from "@/components/common/SuspenseLoader";
import { BottomNav } from "@/components/layout/BottomNav";
import { Header } from "@/components/layout/Header";
import { Footer } from "@/components/layout/Footer";
import { BetaFeedbackWidget } from "@/components/common/BetaFeedbackWidget";
import { AuthHydrator } from "@/components/auth/AuthHydrator";
import { LeadGateModal } from "@/components/common/LeadGateModal";
import { SimbionteChatSystem } from "@/components/chat";

export default function DashboardLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <>
      <AuthHydrator />
      <LeadGateModal />
      <div className="pb-20 min-h-screen">
        <Header />
        <main className="px-6 space-y-8 min-h-[80vh] flex flex-col">
          <Suspense fallback={<SuspenseLoader />}>
            <div className="flex-1">
              {children}
            </div>
          </Suspense>
          <Footer />
        </main>
        <BottomNav />
        <SimbionteChatSystem />
        <BetaFeedbackWidget />
      </div>
    </>
  );
}
