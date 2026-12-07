"use client"

import { Card } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { CreditCard, Plus } from "lucide-react"
import { motion } from "framer-motion"
import { useRouter } from "next/navigation"
import Image from "next/image"

export interface Integration {
  id: string | number;
  name: string;
  logo: string;
  type: 'BANK' | 'TPV';
  status_text: string;
  status: string;
  last_sync: string | null;
  [key: string]: unknown;
}

interface ActiveIntegrationsProps {
  integrations?: Integration[] | unknown[];
}

export function ActiveIntegrations({ integrations = [] }: ActiveIntegrationsProps) {
  const list = integrations as Integration[];
  const router = useRouter()

  if (list.length === 0) return null;
  
  return (
    <Card className="bg-zinc-900/50 border-zinc-800 p-6 backdrop-blur-xl">
      <div className="flex items-center justify-between mb-6">
        <div className="flex items-center gap-3">
          <div className="p-2 rounded-lg bg-violet-500/10 text-violet-400">
            <CreditCard className="w-5 h-5" />
          </div>
          <h3 className="text-lg font-bold text-white tracking-tight">Integraciones Activas</h3>
        </div>
        <Button 
          variant="ghost" 
          size="icon" 
          onClick={() => router.push('/connect-bank')}
          className="text-zinc-400 hover:text-white hover:bg-white/5 rounded-full"
        >
          <Plus className="w-5 h-5" />
        </Button>
      </div>
 
      <div className="space-y-3">
        {list.map((item, index) => (
          <motion.div
            key={`integration-${index}`}
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: index * 0.1 }}
            className="flex items-center justify-between p-4 rounded-xl bg-white/[0.02] border border-white/5 hover:border-white/10 hover:bg-white/[0.04] transition-all group"
          >
            <div className="flex items-center gap-4">
              <div className="w-10 h-10 rounded-lg bg-zinc-800 p-1.5 flex items-center justify-center overflow-hidden shrink-0 shadow-lg border border-white/5">
                <Image 
                  src={item.logo || `https://www.google.com/s2/favicons?domain=${item.name.toLowerCase().replace(/\s+/g, '')}.com&sz=128`} 
                  alt={item.name} 
                  width={40}
                  height={40}
                  className="w-full h-full object-contain"
                />
              </div>
              <div>
                <h4 className="text-sm font-semibold text-zinc-100">{item.name}</h4>
                <div className="flex items-center gap-1.5 mt-0.5">
                  <span className="flex h-1.5 w-1.5 rounded-full bg-green-500 shadow-[0_0_8px_rgba(34,197,94,0.6)]" />
                  <p className="text-[11px] text-green-500/90 font-medium">
                    {item.status_text}
                  </p>
                </div>
              </div>
            </div>
            
            <Button 
              variant="outline" 
              size="sm"
              onClick={() => router.push('/connect-bank')}
              className="bg-black/20 border-zinc-700 hover:border-primary/50 hover:shadow-[0_0_15px_rgba(204,255,0,0.15)] text-zinc-300 hover:text-white h-8 px-4 text-xs font-medium rounded-lg transition-all duration-300"
            >
              Gestionar
            </Button>
          </motion.div>
        ))}
      </div>
    </Card>
  )
}
