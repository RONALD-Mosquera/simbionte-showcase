"use client"

import Image from "next/image"
import { Card } from "@/components/ui/card"

const PROVEEDORES_TPV = [
  { id: 'hiopos', nombre: 'Hiopos', logo: 'https://www.google.com/s2/favicons?domain=hiopos.com&sz=128' },
  { id: 'agora', nombre: 'Ágora POS', logo: 'https://www.google.com/s2/favicons?domain=agorapos.com&sz=128' },
  { id: 'revo', nombre: 'Revo', logo: 'https://www.google.com/s2/favicons?domain=revopos.io&sz=128' },
  { id: 'glop', nombre: 'Glop', logo: 'https://www.google.com/s2/favicons?domain=glop.es&sz=128' },
  { id: 'tipsi', nombre: 'Tipsi', logo: 'https://www.google.com/s2/favicons?domain=misstipsi.com&sz=128' },
  { id: 'square', nombre: 'Square', logo: 'https://www.google.com/s2/favicons?domain=squareup.com&sz=128' },
  { id: 'sumup', nombre: 'SumUp POS', logo: 'https://www.google.com/s2/favicons?domain=sumup.com&sz=128' },
  { id: 'foodeo', nombre: 'Foodeo', logo: 'https://www.google.com/s2/favicons?domain=foodeo.es&sz=128' },
  { id: 'ofibarman', nombre: 'Ofibarman', logo: 'https://www.google.com/s2/favicons?domain=ofibarman.es&sz=128' },
  { id: 'waiterio', nombre: 'Waiterio', logo: 'https://www.google.com/s2/favicons?domain=waiterio.com&sz=128' },
  { id: 'epos', nombre: 'Epos Now', logo: 'https://www.google.com/s2/favicons?domain=eposnow.com&sz=128' },
  { id: 'poster', nombre: 'Poster POS', logo: 'https://www.google.com/s2/favicons?domain=www.joinposter.com&sz=128' },
]

interface PropiedadesGridTpv {
  alSeleccionar: (idTpv: string) => void;
}

export function TpvGrid({ alSeleccionar }: PropiedadesGridTpv) {
  return (
    <div className="grid grid-cols-2 gap-4">
      {PROVEEDORES_TPV.map((tpv) => (
        <Card 
          key={tpv.id}
          className="p-6 flex flex-col items-center justify-center gap-3 cursor-pointer hover:bg-white/10 transition-colors border-white/5 bg-white/5"
          onClick={() => alSeleccionar(tpv.id)}
        >
          <div className="bg-white p-2 rounded-xl mb-1 w-16 h-16 flex items-center justify-center overflow-hidden shadow-lg">
            <Image src={tpv.logo} alt={tpv.nombre} width={64} height={64} unoptimized className="object-contain w-full h-full" />
          </div>
          <span className="text-sm font-medium text-zinc-200">{tpv.nombre}</span>
        </Card>
      ))}
    </div>
  )
}
