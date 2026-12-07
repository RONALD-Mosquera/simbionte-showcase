"use client"

import { Card } from "@/components/ui/card"
import { ResponsiveContainer, AreaChart, Area, XAxis, YAxis, Tooltip, CartesianGrid } from "recharts"

const WEEK_DAYS = ['Lun', 'Mar', 'Mie', 'Jue', 'Vie', 'Sab', 'Dom'] as const;
const DAILY_WEIGHTS = [0.10, 0.12, 0.11, 0.15, 0.16, 0.20, 0.16] as const;

interface SavingsGraphProps {
  totalSavings?: number | null;
  dataSource?: 'verified_live' | 'manual_baseline' | 'none';
}

export function SavingsGraph({ totalSavings = 0, dataSource }: SavingsGraphProps) {
  const isRestricted = totalSavings === null;
  const safeSavings = typeof totalSavings === 'number' && Number.isFinite(totalSavings) ? totalSavings : 0;
  const hasNoSavings = isRestricted || dataSource === 'none' || safeSavings <= 0;

  const datos = WEEK_DAYS.map((nombre, idx) => ({
    nombre,
    ahorro: hasNoSavings ? 0 : Math.round(safeSavings * DAILY_WEIGHTS[idx]),
  }));

  return (
    <div className="space-y-4">
       <div className="flex items-center justify-between px-1">
         <h3 className="text-xs font-bold text-zinc-500 uppercase tracking-widest">Histórico de Ahorro Semanal</h3>
         <div className="text-right">
            <span className="text-[10px] text-zinc-500 font-bold uppercase block">Total</span>
            <span className={`text-lg font-black ${hasNoSavings ? 'text-zinc-400' : 'text-emerald-400'}`}>
              {isRestricted
                ? '—'
                : safeSavings.toLocaleString('es-ES', { style: 'currency', currency: 'EUR', maximumFractionDigits: 0 })}
            </span>
         </div>
       </div>

       <Card className="p-4 md:p-6 h-[180px] md:h-[240px] w-full bg-zinc-950/40 border border-white/5 backdrop-blur-md relative overflow-hidden group min-w-0">
        {/* Subtle background glow */}
        <div className="absolute -left-10 -bottom-10 w-32 h-32 bg-violet-500/5 rounded-full blur-3xl pointer-events-none group-hover:bg-violet-500/10 transition-all duration-700" />

        {hasNoSavings && (
          <div className="absolute inset-0 z-10 flex items-center justify-center px-4 pointer-events-none">
            <p className="text-xs text-zinc-400 bg-zinc-950/80 border border-white/10 rounded-full px-3.5 py-1.5 text-center backdrop-blur-sm">
              {isRestricted
                ? 'Métrica financiera restringida por rol'
                : 'Sin ahorros calculados aún — carga tu histórico o conecta tu TPV/banco'}
            </p>
          </div>
        )}

        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={datos} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
            <defs>
              <linearGradient id="colorAhorro" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor="#8b5cf6" stopOpacity={0.4}/>
                <stop offset="95%" stopColor="#8b5cf6" stopOpacity={0}/>
              </linearGradient>
            </defs>
            <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#ffffff05" />
            <XAxis 
                dataKey="nombre" 
                tick={{fontSize: 10, fill: '#52525b', fontWeight: 600}} 
                axisLine={false}
                tickLine={false}
                dy={10}
            />
            <YAxis 
              tick={{fontSize: 10, fill: '#52525b'}} 
              axisLine={false}
              tickLine={false}
            />
            <Tooltip 
                cursor={{ stroke: '#8b5cf6', strokeWidth: 1, strokeDasharray: '4 4' }}
                contentStyle={{ 
                  backgroundColor: 'rgba(9, 9, 11, 0.9)', 
                  borderColor: 'rgba(255, 255, 255, 0.1)', 
                  borderRadius: '12px', 
                  fontSize: '11px',
                  boxShadow: '0 10px 15px -3px rgba(0, 0, 0, 0.5)',
                  backdropFilter: 'blur(8px)'
                }}
                itemStyle={{ color: '#fff', fontWeight: 'bold' }}
                labelStyle={{ color: '#71717a', marginBottom: '4px' }}
                formatter={(value: number | undefined) => [value ? `${value}€` : '0€', 'Ahorro']}
            />
            <Area 
                type="monotone" 
                dataKey="ahorro" 
                stroke="#a78bfa" 
                strokeWidth={3}
                fillOpacity={1} 
                fill="url(#colorAhorro)" 
                animationDuration={1500}
            />
          </AreaChart>
        </ResponsiveContainer>
      </Card>
    </div>
  )
}
