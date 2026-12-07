"use client"

import { useState, useEffect } from "react"
import { useRouter } from "next/navigation"
import { Button } from "@/components/ui/button"
import { ArrowLeft, Building2, Loader2, Search, ShieldCheck, AlertCircle, RefreshCw, XCircle } from "lucide-react"
import { motion, AnimatePresence } from "framer-motion"
import { toast } from "sonner"

interface Bank {
  id: string;
  name: string;
  status?: 'LINKED' | 'EXPIRED' | 'ERROR' | 'DISCONNECTED' | null;
  last_sync?: string | null;
  connection_id?: number | null;
}

type Step = 'GRID' | 'SUCCESS';

export default function ConnectBankPage() {
  const router = useRouter()
  const [step, setStep] = useState<Step>('GRID')
  const [banks, setBanks] = useState<Bank[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [searchTerm, setSearchTerm] = useState("")
  const [isActionLoading, setIsActionLoading] = useState<string | null>(null)
  const handleBankSelect = (bank: Bank) => {
    if (bank.status === 'LINKED') return; // Do nothing if linked, let them use disconnect
    setStep('SUCCESS');
    setTimeout(() => {
      router.push('/scanner');
    }, 1200);
  }

  useEffect(() => {
    loadBanks()
  }, [])

  const loadBanks = async () => {
    try {
      const mockBanks: Bank[] = [
        { id: "1", name: "Banco Santander", status: 'LINKED', connection_id: 101 },
        { id: "2", name: "BBVA", status: null },
        { id: "3", name: "CaixaBank", status: 'EXPIRED', connection_id: 102 }
      ];
      setBanks(mockBanks)
    } catch {
      toast.error("Error al cargar entidades bancarias simuladas");
    } finally {
      setIsLoading(false)
    }
  }

  const handleDisconnect = async (e: React.MouseEvent, bank: Bank) => {
      e.stopPropagation();
      if (!bank.connection_id) return;
      
      setIsActionLoading(bank.id);
      try {
          await new Promise(r => setTimeout(r, 1000));
          await loadBanks();
      } catch {
          toast.error("Error al revocar conexión con la entidad bancaria");
      } finally {
          setIsActionLoading(null);
      }
  }



  const filteredBanks = banks.filter(b => b.name.toLowerCase().includes(searchTerm.toLowerCase()))

  // --- RENDERERS ---

  const getStatusUI = (bank: Bank) => {
      switch(bank.status) {
          case 'LINKED': 
              return (
                  <div className="absolute top-3 right-3 flex items-center gap-1.5 bg-green-500/20 text-green-500 px-2 py-1 rounded-full text-[10px] font-bold uppercase tracking-wider border border-green-500/30">
                      <ShieldCheck className="w-3 h-3" />
                      Vinculado
                  </div>
              );
          case 'EXPIRED':
              return (
                <div className="absolute top-3 right-3 flex items-center gap-1.5 bg-yellow-500/20 text-yellow-500 px-2 py-1 rounded-full text-[10px] font-bold uppercase tracking-wider border border-yellow-500/30">
                    <RefreshCw className="w-3 h-3" />
                    Caducado
                </div>
              );
          case 'ERROR':
              return (
                <div className="absolute top-3 right-3 flex items-center gap-1.5 bg-red-500/20 text-red-500 px-2 py-1 rounded-full text-[10px] font-bold uppercase tracking-wider border border-red-500/30">
                    <AlertCircle className="w-3 h-3" />
                    Error
                </div>
              );
          default:
              return null;
      }
  }



  if (step === 'SUCCESS') {
       return (
            <div className="min-h-screen bg-background p-6 flex flex-col items-center justify-center space-y-6 animate-in fade-in zoom-in duration-500">
                <div className="w-24 h-24 bg-green-500/20 rounded-full flex items-center justify-center">
                    <ShieldCheck className="w-12 h-12 text-green-500" />
                </div>
                <div className="text-center space-y-2">
                    <h2 className="text-2xl font-bold text-green-400">¡Conexión Exitosa!</h2>
                    <p className="text-muted-foreground max-w-xs mx-auto">
                        Tu cuenta bancaria ha sido vinculada correctamente.
                    </p>
                </div>
            </div>
       )
  }

  // DEFAULT: GRID
  return (
    <div className="min-h-screen bg-background p-6 flex flex-col max-w-4xl mx-auto">
      <header className="mb-8 flex items-center gap-4">
        <Button variant="ghost" size="icon" onClick={() => router.push('/demo')}>
            <ArrowLeft className="w-5 h-5" />
        </Button>
        <div>
            <h1 className="text-xl font-bold">Conexión Bancaria</h1>
            <p className="text-sm text-muted-foreground">Gestiona tus cuentas vinculadas para conciliación IA</p>
        </div>
      </header>
      
      <main className="flex-1">
            <div className="space-y-6">
                 <div className="relative">
                    <Search className="absolute left-3 top-3 h-4 w-4 text-muted-foreground" />
                    <input 
                        type="search" 
                        placeholder="Buscar tu banco..." 
                        value={searchTerm}
                        onChange={(e) => setSearchTerm(e.target.value)}
                        className="w-full bg-secondary/50 border-none rounded-xl px-4 py-3 pl-10 text-sm focus:outline-none focus:ring-2 focus:ring-primary/50 text-white"
                    />
                 </div>
                 
                 <h2 className="text-sm font-bold text-muted-foreground uppercase tracking-wider">Tus Bancos</h2>
                 
                 {isLoading ? (
                    <div className="flex justify-center p-12">
                        <Loader2 className="animate-spin" />
                    </div>
                 ) : (
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                        <AnimatePresence>
                            {filteredBanks.map((bank) => (
                                <motion.div
                                    key={bank.id}
                                    layout
                                    initial={{ opacity: 0, scale: 0.9 }}
                                    animate={{ opacity: 1, scale: 1 }}
                                    className="group relative flex flex-col items-center justify-center p-6 rounded-2xl border border-zinc-800 bg-zinc-900/50 hover:border-primary/50 hover:shadow-[0_0_20px_rgba(204,255,0,0.1)] transition-all duration-300"
                                >
                                    {getStatusUI(bank)}

                                    <div className="bg-zinc-950 border border-zinc-800 p-2 rounded-xl mb-3 w-16 h-16 flex items-center justify-center overflow-hidden">
                                        <Building2 className="w-8 h-8 text-[#ccff00]" aria-hidden="true" />
                                    </div>
                                    <span className="font-semibold text-zinc-200 mb-4">{bank.name}</span>

                                    {bank.status === 'LINKED' ? (
                                        <Button 
                                            variant="outline" 
                                            size="sm" 
                                            onClick={(e) => handleDisconnect(e, bank)}
                                            disabled={isActionLoading === bank.id}
                                            className="w-full bg-red-500/10 border-red-500/20 text-red-500 hover:bg-red-500 hover:text-white transition-colors"
                                        >
                                            {isActionLoading === bank.id ? (
                                                <Loader2 className="w-4 h-4 animate-spin" />
                                            ) : (
                                                <>
                                                    <XCircle className="w-4 h-4 mr-2" />
                                                    Desvincular
                                                </>
                                            )}
                                        </Button>
                                    ) : bank.status === 'EXPIRED' || bank.status === 'ERROR' ? (
                                        <Button 
                                            variant="outline" 
                                            size="sm" 
                                            onClick={() => handleBankSelect(bank)}
                                            className="w-full bg-blue-500/10 border-blue-500/20 text-blue-500 hover:bg-blue-500 hover:text-white transition-colors"
                                        >
                                            <RefreshCw className="w-4 h-4 mr-2" />
                                            Reconectar
                                        </Button>
                                    ) : (
                                        <Button 
                                            variant="outline" 
                                            size="sm" 
                                            onClick={() => handleBankSelect(bank)}
                                            className="w-full bg-white/5 border-white/10 text-white hover:bg-white hover:text-black transition-colors"
                                        >
                                            Conectar
                                        </Button>
                                    )}
                                </motion.div>
                            ))}
                        </AnimatePresence>
                    </div>
                 )}
            </div>
      </main>
    </div>
  )
}
