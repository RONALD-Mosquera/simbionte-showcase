"use client"

import { Card } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { CreditCard, Plus } from "lucide-react"
import { motion } from "framer-motion"
import { useRouter } from "next/navigation"
import Image from "next/image"

export interface Integration {
  id: string | number
  name: string
  logo?: string
  type?: "BANK" | "TPV"
  status_text?: string
  status: string
  last_sync?: string | null
  [key: string]: unknown
}

interface ActiveIntegrationsProps {
  integrations?: Integration[] | unknown[]
}

export function ActiveIntegrations({ integrations = [] }: ActiveIntegrationsProps) {
  const list = integrations as Integration[]
  const router = useRouter()

  if (list.length === 0) return null

  return (
    <Card className="bg-zinc-900/50 border-zinc-800 p-4 sm:p-6 backdrop-blur-xl">
      <div className="flex items-center justify-between mb-5 sm:mb-6 gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <div className="p-2 rounded-lg bg-violet-500/10 text-violet-400 shrink-0">
            <CreditCard className="w-5 h-5" />
          </div>
          <h3 className="text-base sm:text-lg font-bold text-white tracking-tight truncate">
            Integraciones Activas
          </h3>
        </div>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label="Conectar banco"
          onClick={() => router.push("/connect-bank")}
          className="text-zinc-400 hover:text-white hover:bg-white/5 rounded-full shrink-0"
        >
          <Plus className="w-5 h-5" />
        </Button>
      </div>

      <div className="space-y-3">
        {list.map((item, index) => {
          const isHealthy = item.status === "active" || item.status === "LINKED"
          const statusText =
            item.status_text ||
            (isHealthy ? "Conectado · Sincronizado" : "Error de sincronización")

          return (
            <motion.div
              key={item.id?.toString() || `integration-${index}`}
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: index * 0.1 }}
              className="flex flex-wrap items-center justify-between gap-3 p-3.5 sm:p-4 rounded-xl bg-white/[0.02] border border-white/5 hover:bg-white/[0.04] transition-all group"
            >
              <div className="flex items-center gap-3 sm:gap-4 min-w-0">
                <div className="w-10 h-10 rounded-lg bg-zinc-800 p-1.5 flex items-center justify-center overflow-hidden shrink-0 shadow-lg border border-white/5 relative">
                  <Image
                    src={
                      item.logo ||
                      `https://www.google.com/s2/favicons?domain=${item.name.toLowerCase().replace(/\s+/g, "")}.com&sz=128`
                    }
                    alt={item.name}
                    fill
                    unoptimized
                    className="object-contain p-1"
                  />
                </div>
                <div className="min-w-0">
                  <h4 className="text-sm font-semibold text-zinc-100 truncate">{item.name}</h4>
                  <div className="flex items-center gap-1.5 mt-0.5">
                    <span
                      className={`flex h-1.5 w-1.5 rounded-full shrink-0 ${
                        isHealthy
                          ? "bg-green-500 shadow-[0_0_8px_rgba(34,197,94,0.6)]"
                          : "bg-red-500 shadow-[0_0_8px_rgba(239,68,68,0.6)]"
                      }`}
                    />
                    <p
                      className={`text-[11px] font-medium truncate ${
                        isHealthy ? "text-green-500/90" : "text-red-400"
                      }`}
                    >
                      {statusText}
                    </p>
                  </div>
                </div>
              </div>

              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => router.push("/connect-bank")}
                className="bg-black/20 border-zinc-700 hover:border-zinc-500 text-zinc-300 hover:text-white h-8 px-4 text-xs font-medium rounded-lg shrink-0"
              >
                Gestionar
              </Button>
            </motion.div>
          )
        })}
      </div>
    </Card>
  )
}
