"use client"

import { DocumentScanner } from "@/features/scanner/components/DocumentScanner"
import { ArrowLeft, Sparkles } from "lucide-react"
import { useRouter } from "next/navigation"
import { Button } from "@/components/ui/button"
import { useChatStore } from "@/store/chatStore"
import { useAuthStore } from "@/stores/authStore"
import { resolveFeatureFlags } from "@/lib/featureFlags"

export default function ScannerPage() {
  const router = useRouter()
  const user = useAuthStore((state) => state.user)
  const flags = resolveFeatureFlags(user)
  const openWithPrompt = useChatStore((state) => state.openWithPrompt)
  
  return (
    <div className="container mx-auto p-4 md:p-6 pb-24 h-screen flex flex-col">
        <header className="mb-6">
            <Button 
              variant="ghost" 
              className="text-muted-foreground hover:text-white mb-2 pl-0 hover:bg-transparent"
              onClick={() => router.back()}
            >
              <ArrowLeft className="w-4 h-4 mr-2" />
              Volver
            </Button>
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <h1 className="text-2xl font-bold">Escáner IA</h1>
                <p className="text-sm text-muted-foreground">Digitaliza facturas y cierres de caja al instante</p>
              </div>
              {flags.cfoChat && (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() =>
                    openWithPrompt(
                      'Audita mis últimas facturas procesadas por OCR, subidas de precio de proveedores y posibles anomalías.',
                      { domain: 'invoices' }
                    )
                  }
                  className="border-violet-500/30 bg-violet-500/10 hover:bg-violet-500/20 text-violet-200 hover:text-white gap-1.5 self-start sm:self-auto"
                >
                  <Sparkles className="w-3.5 h-3.5 text-[#00FF66]" />
                  Consultar al CFO IA
                </Button>
              )}
            </div>
        </header>
        
        <div className="flex-1 flex items-center justify-center">
             <DocumentScanner onScanComplete={() => {}} />
        </div>
    </div>
  )
}
