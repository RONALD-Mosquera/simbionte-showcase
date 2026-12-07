"use client"

import { useEffect, useState } from "react"
import { Card } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { ProModal } from "@/components/ui/pro-modal"
import { FileText, Trash2, Calendar, Plus, ArrowLeft, Search, Filter } from "lucide-react"
import Link from "next/link"
import Image from "next/image"
import { cn } from "@/lib/utils"

interface Invoice {
  id: number;
  supplier: string;
  total_amount: number | string;
  date: string;
  status: 'PENDING' | 'PROCESSING' | 'PROCESSED' | 'ERROR';
  image_file: string;
  created_at: string;
}

const MOCK_INVOICES: Invoice[] = [
  { id: 1, supplier: "Makro Distribución", total_amount: 345.50, date: "16 Mar 2026", status: "PROCESSED", image_file: "", created_at: "" },
  { id: 2, supplier: "Mercados Centrales", total_amount: 120.00, date: "15 Mar 2026", status: "PENDING", image_file: "", created_at: "" },
  { id: 3, supplier: "Distribuciones Bebidas SA", total_amount: 550.25, date: "14 Mar 2026", status: "ERROR", image_file: "", created_at: "" },
  { id: 4, supplier: "Carnes Premium SL", total_amount: 890.00, date: "13 Mar 2026", status: "PROCESSED", image_file: "", created_at: "" },
];

export default function InvoicesPage() {
  const [invoices, setInvoices] = useState<Invoice[]>([])
  const [searchTerm, setSearchTerm] = useState("")
  const [loading, setLoading] = useState(true)
  const [isProModalOpen, setIsProModalOpen] = useState(false)
  const isDeleting: number | string | null = null

  useEffect(() => {
    // Simulate loading for the wow effect
    const timer = setTimeout(() => {
        setInvoices(MOCK_INVOICES)
        setLoading(false)
    }, 800)
    return () => clearTimeout(timer)
  }, [])

  const handleDelete = (_id?: number | string) => {
    setIsProModalOpen(true)
  }

  const getStatusColor = (status: string) => {
    switch (status) {
      case 'PROCESSED': return 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20'
      case 'PROCESSING': return 'bg-blue-500/10 text-blue-400 border-blue-500/20'
      case 'ERROR': return 'bg-red-500/10 text-red-400 border-red-500/20'
      default: return 'bg-yellow-500/10 text-yellow-400 border-yellow-500/20'
    }
  }

  const formatCurrency = (amount: number | string) => {
    const num = Number(amount)
    return isNaN(num) ? '0.00 €' : `${num.toFixed(2)} €`
  }

  const normalizedSearch = searchTerm.trim().toLowerCase()
  const filteredInvoices = invoices.filter((invoice) => {
    if (!normalizedSearch) return true
    return (
      invoice.supplier.toLowerCase().includes(normalizedSearch) ||
      invoice.date.toLowerCase().includes(normalizedSearch) ||
      invoice.status.toLowerCase().includes(normalizedSearch)
    )
  })

  return (
    <div className="space-y-6 pb-20">
      {/* Header */}
      <div className="flex flex-col gap-4">
        <Link href="/demo" className="text-muted-foreground hover:text-white flex items-center text-sm w-fit transition-colors">
            <ArrowLeft className="w-4 h-4 mr-1" /> Volver al Dashboard
        </Link>
        <div className="flex justify-between items-end">
            <div>
                <h1 className="text-2xl font-bold tracking-tight">Historial de Facturas</h1>
                <p className="text-muted-foreground text-sm">Gestiona y revisa tus documentos procesados</p>
            </div>
            <Link href="/scanner">
                <Button className="bg-primary text-black font-bold hover:bg-[#bbe600] hover:shadow-[0_0_20px_rgba(204,255,0,0.3)] transition-all duration-300">
                    <Plus className="w-4 h-4 mr-2" /> Nueva Factura
                </Button>
            </Link>
        </div>
      </div>

      {/* Filters */}
      <div className="flex gap-2">
         <div className="relative flex-1">
             <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
             <input 
                type="text" 
                placeholder="Buscar por proveedor..." 
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                className="w-full bg-[#0a0a0a] border border-white/10 rounded-lg pl-9 pr-4 py-2 text-sm focus:outline-none focus:border-primary/50 transition-colors"
             />
         </div>
         <Button variant="outline" className="border-white/10 bg-[#0a0a0a]" onClick={() => setIsProModalOpen(true)}>
             <Filter className="w-4 h-4 mr-2" /> Filtros
         </Button>
      </div>

      {/* List */}
      <div className="space-y-4">
        {loading ? (
             // Skeletons
            [...Array(3)].map((_, i) => (
                <div key={i} className="h-24 bg-white/5 rounded-xl animate-pulse" />
            ))
        ) : filteredInvoices.length === 0 ? (
            <div className="text-center py-12 bg-white/5 rounded-xl border border-dashed border-white/10">
                <FileText className="w-12 h-12 mx-auto text-muted-foreground opacity-50 mb-4" />
                <h3 className="text-lg font-medium">
                  {invoices.length === 0 ? 'No hay facturas aún' : 'No hay facturas que coincidan con tu búsqueda'}
                </h3>
                <p className="text-sm text-muted-foreground mb-6">
                  {invoices.length === 0
                    ? 'Sube tu primera factura para empezar a analizar gastos.'
                    : 'Prueba con otro proveedor o limpia el filtro de búsqueda.'}
                </p>
                {invoices.length === 0 ? (
                  <Link href="/scanner">
                      <Button variant="secondary">Escanear Ahora</Button>
                  </Link>
                ) : (
                  <Button variant="secondary" onClick={() => setSearchTerm("")}>Limpiar búsqueda</Button>
                )}
            </div>
        ) : (
            filteredInvoices.map((invoice) => (
                <Card key={invoice.id} className="p-4 bg-[#0a0a0a] border-white/5 hover:border-primary/30 hover:shadow-[0_0_15px_rgba(204,255,0,0.05)] transition-all duration-300 group relative overflow-hidden">
                    <div className="flex justify-between items-start gap-4">
                        <div className="flex gap-4 items-start">
                            {/* Icon / Thumbnail Wrapper */}
                            <div className="w-12 h-12 rounded-lg bg-white/5 flex items-center justify-center flex-shrink-0 overflow-hidden border border-white/5">
                                {invoice.image_file ? (
                                    <Image src={invoice.image_file} alt="Miniatura" width={48} height={48} className="w-full h-full object-cover opacity-80" />
                                ) : (
                                    <FileText className="w-6 h-6 text-muted-foreground" />
                                )}
                            </div>
                            
                            {/* Content */}
                            <div>
                                <h3 className="font-semibold text-white/90 truncate">{invoice.supplier || 'Proveedor Desconocido'}</h3>
                                <div className="flex items-center gap-2 text-xs text-muted-foreground mt-1">
                                    <span className="flex items-center">
                                        <Calendar className="w-3 h-3 mr-1" />
                                        {invoice.date || 'Sin fecha'}
                                    </span>
                                    <span className="w-1 h-1 rounded-full bg-white/20" />
                                    <span className={cn("px-1.5 py-0.5 rounded text-[10px] font-medium border", getStatusColor(invoice.status))}>
                                        {invoice.status}
                                    </span>
                                </div>
                            </div>
                        </div>

                        {/* Right Side: Amount & Actions */}
                        <div className="flex flex-col items-end gap-2">
                            <span className="text-lg font-mono font-bold text-white">
                                {formatCurrency(invoice.total_amount)}
                            </span>
                            <Button 
                                variant="ghost" 
                                size="icon" 
                                className="h-8 w-8 text-muted-foreground hover:text-destructive hover:bg-destructive/10 transition-colors opacity-0 group-hover:opacity-100"
                                onClick={() => handleDelete(invoice.id)}
                                disabled={isDeleting === invoice.id}
                            >
                                {isDeleting === invoice.id ? (
                                    <span className="w-4 h-4 border-2 border-current border-t-transparent rounded-full animate-spin" />
                                ) : (
                                    <Trash2 className="w-4 h-4" />
                                )}
                            </Button>
                        </div>
                    </div>
                </Card>
            ))
        )}
      </div>
      <ProModal isOpen={isProModalOpen} onClose={() => setIsProModalOpen(false)} />
    </div>
  )
}
