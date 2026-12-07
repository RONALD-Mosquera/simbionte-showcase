"use client"

import { Card } from "@/components/ui/card"
import { ResponsiveContainer, AreaChart, Area, XAxis, YAxis, Tooltip } from "recharts"

const datos = [
  { nombre: 'Lun', ahorro: 120 },
  { nombre: 'Mar', ahorro: 200 },
  { nombre: 'Mie', ahorro: 150 },
  { nombre: 'Jue', ahorro: 300 },
  { nombre: 'Vie', ahorro: 280 },
  { nombre: 'Sab', ahorro: 450 },
  { nombre: 'Dom', ahorro: 380 },
];

interface SavingsGraphProps {
  totalSavings?: number;
}

export function SavingsGraph({ totalSavings = 1880 }: SavingsGraphProps) {
  return (
    <div className="space-y-2">
       <h3 className="text-sm font-bold text-muted-foreground uppercase tracking-wider">Ahorros Generados</h3>
       <Card className="p-4 h-[200px] w-full bg-white/5 border-white/5">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={datos}>
            <defs>
              <linearGradient id="colorAhorro" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor="#8b5cf6" stopOpacity={0.3}/>
                <stop offset="95%" stopColor="#8b5cf6" stopOpacity={0}/>
              </linearGradient>
            </defs>
            <XAxis 
                dataKey="nombre" 
                tick={{fontSize: 10, fill: '#71717a'}} 
                axisLine={false}
                tickLine={false}
            />
            <YAxis hide />
            <Tooltip 
                contentStyle={{ backgroundColor: '#18181b', borderColor: '#27272a', borderRadius: '8px', fontSize: '12px' }}
                itemStyle={{ color: '#fff' }}
            />
            <Area 
                type="monotone" 
                dataKey="ahorro" 
                stroke="#8b5cf6" 
                strokeWidth={2}
                fillOpacity={1} 
                fill="url(#colorAhorro)" 
            />
          </AreaChart>
        </ResponsiveContainer>
      </Card>
      <div className="text-center">
         <p className="text-xs text-muted-foreground">Total ahorrado esta semana: <span className="text-primary font-bold">{totalSavings.toLocaleString('es-ES', { style: 'currency', currency: 'EUR', maximumFractionDigits: 0 })}</span></p>
      </div>
    </div>
  )
}
